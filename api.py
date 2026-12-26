from __future__ import annotations

import csv
import hashlib
import io
import os
import re
import tempfile
import uuid
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from bim_core import (
    answer_question,
    build_ifc_geometry,
    coerce_ifc_property,
    export_ifc,
    extract_ifc_data,
    load_text_document,
    ollama_chat,
    parse_ifc,
    summarize_model,
    update_ifc_element,
)


MAX_UPLOAD_BYTES = 200 * 1024 * 1024
MODEL_SUFFIXES = {".ifc", ".ifczip", ".ifcxml"}
DOCUMENT_SUFFIXES = {".txt", ".md", ".csv", ".pdf"}
PROJECT_ROOT = Path(__file__).resolve().parent


@dataclass
class ModelRecord:
    id: str
    name: str
    source_hash: str
    data: dict[str, Any]
    model: Any
    geometry: dict[int, dict[str, Any]]
    geometry_error: str | None = None
    visible: bool = True


@dataclass
class Workspace:
    models: list[ModelRecord] = field(default_factory=list)
    documents: list[dict[str, str]] = field(default_factory=list)
    chat: list[dict[str, str]] = field(default_factory=list)


class ElementEdit(BaseModel):
    attributes: dict[str, str] = Field(default_factory=dict)
    properties: dict[str, dict[str, Any]] = Field(default_factory=dict)


class VisibilityUpdate(BaseModel):
    visible: bool


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    use_ollama: bool = False
    ollama_model: str = "llama3.2"


workspaces: dict[str, Workspace] = {}
ALLOWED_SESSION_ID = re.compile(r"^[a-zA-Z0-9_-]{1,80}$")

app = FastAPI(
    title="BIM-LLM Studio API",
    version="1.0.0",
    description="Lokale API für IFC-Modelle, Geometrie und BIM-Auswertung.",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _workspace(session_id: str | None) -> Workspace:
    normalized_id = session_id or "local"
    if not ALLOWED_SESSION_ID.fullmatch(normalized_id):
        raise HTTPException(status_code=400, detail="Ungültige Sitzungs-ID.")
    return workspaces.setdefault(normalized_id, Workspace())


def _model(workspace: Workspace, model_id: str) -> ModelRecord:
    for record in workspace.models:
        if record.id == model_id:
            return record
    raise HTTPException(status_code=404, detail="IFC-Modell nicht gefunden.")


def _aggregate(workspace: Workspace) -> dict[str, Any]:
    elements: list[dict[str, Any]] = []
    schemas: list[str] = []
    for model_index, record in enumerate(workspace.models):
        schema = str(record.data.get("schema", "IFC"))
        if schema not in schemas:
            schemas.append(schema)
        for element in record.data.get("elements", []):
            combined = dict(element)
            combined["_model_index"] = model_index
            combined["SourceModel"] = record.name
            elements.append(combined)
    filenames = [record.name for record in workspace.models]
    return {
        "schema": ", ".join(schemas) or "IFC",
        "elements": elements,
        "documents": workspace.documents,
        "filename": filenames[0] if len(filenames) == 1 else f"{len(filenames)} IFC-Modelle",
    }


def _public_element(element: dict[str, Any], record: ModelRecord) -> dict[str, Any]:
    result = {key: value for key, value in element.items() if not key.startswith("_")}
    result["modelId"] = record.id
    result["SourceModel"] = record.name
    result["elementId"] = int(element["_ifc_id"])
    result["key"] = f"{record.id}:{element['_ifc_id']}"
    entity = record.model.by_id(result["elementId"])
    result["editableAttributes"] = [
        name for name in ("Name", "Description", "ObjectType", "Tag")
        if name in entity.get_info()
    ]
    return result


def _model_summary(record: ModelRecord) -> dict[str, Any]:
    return {
        "id": record.id,
        "name": record.name,
        "schema": record.data.get("schema", "IFC"),
        "elementCount": len(record.data.get("elements", [])),
        "geometryCount": len(record.geometry),
        "geometryError": record.geometry_error,
        "visible": record.visible,
    }


def _parse_model(name: str, content: bytes) -> ModelRecord:
    suffix = Path(name).suffix.lower()
    if suffix not in MODEL_SUFFIXES:
        raise ValueError(f"{name}: Unterstützt werden .ifc, .ifczip und .ifcxml.")
    if len(content) > MAX_UPLOAD_BYTES:
        raise ValueError(f"{name}: Die Datei überschreitet das Limit von 200 MB.")

    temp_path = ""
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix, prefix="bim_ifc_") as temp_file:
            temp_file.write(content)
            temp_path = temp_file.name
        parsed_data = parse_ifc(temp_path)
        model = parsed_data.pop("_ifc_model")
        parsed_data["filename"] = name
        parsed_data["documents"] = []
        geometry_error = None
        try:
            geometry = build_ifc_geometry(model)
        except Exception as exc:
            geometry = {}
            geometry_error = str(exc)
        return ModelRecord(
            id=uuid.uuid4().hex,
            name=Path(name).name,
            source_hash=hashlib.sha256(content).hexdigest(),
            data=parsed_data,
            model=model,
            geometry=geometry,
            geometry_error=geometry_error,
        )
    finally:
        if temp_path:
            try:
                os.unlink(temp_path)
            except OSError:
                pass


def _download_name(name: str, suffix: str) -> str:
    stem = re.sub(r"[^a-zA-Z0-9._-]+", "_", Path(name).stem).strip("._") or "modell"
    return f"{stem}_bearbeitet{suffix}"


def _geometry_response(record: ModelRecord) -> dict[str, Any]:
    vertices: list[float] = []
    indices: list[int] = []
    face_colors: list[str] = []
    face_element_ids: list[int] = []
    element_labels: dict[int, dict[str, str]] = {}
    elements_by_id = {
        int(element["_ifc_id"]): element
        for element in record.data.get("elements", [])
    }

    for raw_element_id, mesh in record.geometry.items():
        element_id = int(raw_element_id)
        element = elements_by_id.get(element_id)
        if element is None:
            continue
        vertex_offset = len(vertices) // 3
        vertices.extend(float(value) for value in mesh["vertices"])
        faces = mesh["faces"]
        colors = mesh.get("face_colors", [])
        face_count = len(faces) // 3
        for face_index in range(face_count):
            indices.extend(
                vertex_offset + int(faces[face_index * 3 + corner])
                for corner in range(3)
            )
            face_colors.append(
                colors[face_index] if face_index < len(colors) else "#c5c9cc"
            )
            face_element_ids.append(element_id)
        element_labels[element_id] = {
            "name": str(element.get("Name") or "Ohne Namen"),
            "type": str(element.get("Type") or ""),
            "globalId": str(element.get("GlobalId") or ""),
        }

    return {
        "modelId": record.id,
        "name": record.name,
        "vertices": vertices,
        "indices": indices,
        "faceColors": face_colors,
        "faceElementIds": face_element_ids,
        "elements": element_labels,
    }


def _element_key(model_id: str, element_id: int) -> str:
    return f"{model_id}:{element_id}"


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/models")
def list_models(
    x_session_id: str = Header(default="local", alias="X-Session-ID"),
) -> dict[str, Any]:
    workspace = _workspace(x_session_id)
    return {"models": [_model_summary(record) for record in workspace.models]}


@app.post("/api/models")
def upload_models(
    files: list[UploadFile] = File(...),
    mode: str = Form(default="replace"),
    x_session_id: str = Header(default="local", alias="X-Session-ID"),
) -> dict[str, Any]:
    if mode not in {"replace", "append"}:
        raise HTTPException(status_code=400, detail="Importmodus muss replace oder append sein.")
    if not files:
        raise HTTPException(status_code=400, detail="Bitte mindestens eine IFC-Datei auswählen.")

    workspace = _workspace(x_session_id)
    existing_hashes = (
        {record.source_hash for record in workspace.models}
        if mode == "append"
        else set()
    )
    loaded: list[ModelRecord] = []
    failures: list[dict[str, str]] = []
    duplicates: list[str] = []

    for upload in files:
        try:
            content = upload.file.read(MAX_UPLOAD_BYTES + 1)
            if len(content) > MAX_UPLOAD_BYTES:
                raise ValueError("Die Datei überschreitet das Limit von 200 MB.")
            source_hash = hashlib.sha256(content).hexdigest()
            if source_hash in existing_hashes:
                duplicates.append(upload.filename or "unbenannt")
                continue
            existing_hashes.add(source_hash)
            loaded.append(_parse_model(upload.filename or "modell.ifc", content))
        except Exception as exc:
            failures.append({"name": upload.filename or "unbenannt", "error": str(exc)})
        finally:
            upload.file.close()

    if loaded:
        workspace.models = workspace.models + loaded if mode == "append" else loaded
        if mode == "replace":
            workspace.documents = []
        workspace.chat = []
    elif mode == "replace" and not failures:
        workspace.models = []
        workspace.documents = []
        workspace.chat = []

    return {
        "models": [_model_summary(record) for record in workspace.models],
        "added": [_model_summary(record) for record in loaded],
        "failures": failures,
        "duplicates": duplicates,
    }


@app.post("/api/models/demo")
def load_demo(
    x_session_id: str = Header(default="local", alias="X-Session-ID"),
) -> dict[str, Any]:
    demo_path = PROJECT_ROOT / "examples" / "demo_building.ifc"
    if not demo_path.is_file():
        raise HTTPException(status_code=404, detail="Die Beispiel-IFC-Datei fehlt.")
    try:
        record = _parse_model(demo_path.name, demo_path.read_bytes())
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Beispiel-IFC konnte nicht geladen werden: {exc}") from exc
    workspace = _workspace(x_session_id)
    workspace.models = [record]
    workspace.documents = []
    workspace.chat = []
    return {"models": [_model_summary(record)], "added": [_model_summary(record)], "failures": [], "duplicates": []}


@app.patch("/api/models/{model_id}/visibility")
def set_model_visibility(
    model_id: str,
    body: VisibilityUpdate,
    x_session_id: str = Header(default="local", alias="X-Session-ID"),
) -> dict[str, Any]:
    record = _model(_workspace(x_session_id), model_id)
    record.visible = body.visible
    return _model_summary(record)


@app.delete("/api/models/{model_id}")
def remove_model(
    model_id: str,
    x_session_id: str = Header(default="local", alias="X-Session-ID"),
) -> dict[str, Any]:
    workspace = _workspace(x_session_id)
    record = _model(workspace, model_id)
    workspace.models = [item for item in workspace.models if item.id != record.id]
    if not workspace.models:
        workspace.chat = []
    return {"models": [_model_summary(item) for item in workspace.models]}


@app.get("/api/models/{model_id}/geometry")
def model_geometry(
    model_id: str,
    x_session_id: str = Header(default="local", alias="X-Session-ID"),
) -> dict[str, Any]:
    record = _model(_workspace(x_session_id), model_id)
    return _geometry_response(record)


@app.get("/api/summary")
def summary(
    x_session_id: str = Header(default="local", alias="X-Session-ID"),
) -> dict[str, Any]:
    workspace = _workspace(x_session_id)
    data = _aggregate(workspace)
    elements = data["elements"]
    types = Counter(str(element.get("Type") or "Unbekannt") for element in elements)
    storeys = Counter(str(element.get("Storey") or "Nicht zugeordnet") for element in elements)
    materials = Counter(
        material
        for element in elements
        for material in str(element.get("Material") or "").split(", ")
        if material
    )
    return {
        "schema": data["schema"],
        "filename": data["filename"],
        "modelCount": len(workspace.models),
        "elementCount": len(elements),
        "storeyCount": len({element.get("Storey") for element in elements if element.get("Storey")}),
        "typeCount": len(types),
        "documentCount": len(workspace.documents),
        "typeCounts": dict(types.most_common()),
        "storeyCounts": dict(storeys.most_common()),
        "materialCounts": dict(materials.most_common()),
        "summary": summarize_model(data),
    }


@app.get("/api/elements")
def list_elements(
    type_filter: str | None = None,
    storey: str | None = None,
    search: str | None = None,
    limit: int = 5000,
    offset: int = 0,
    x_session_id: str = Header(default="local", alias="X-Session-ID"),
) -> dict[str, Any]:
    if limit < 1 or limit > 10000 or offset < 0:
        raise HTTPException(status_code=400, detail="Ungültige Seitengröße.")
    workspace = _workspace(x_session_id)
    all_items = [
        _public_element(element, record)
        for record in workspace.models
        for element in record.data.get("elements", [])
    ]
    filtered = all_items
    if type_filter:
        filtered = [item for item in filtered if item.get("Type") == type_filter]
    if storey:
        filtered = [item for item in filtered if item.get("Storey") == storey]
    if search:
        needle = search.casefold()
        filtered = [
            item for item in filtered
            if needle in " ".join(
                str(item.get(field) or "")
                for field in ("SourceModel", "GlobalId", "Name", "Type", "Storey", "Material")
            ).casefold()
        ]
    return {
        "total": len(filtered),
        "offset": offset,
        "limit": limit,
        "items": filtered[offset:offset + limit],
    }


@app.patch("/api/models/{model_id}/elements/{element_id}")
def edit_element(
    model_id: str,
    element_id: int,
    body: ElementEdit,
    x_session_id: str = Header(default="local", alias="X-Session-ID"),
) -> dict[str, Any]:
    record = _model(_workspace(x_session_id), model_id)
    element = next(
        (
            item for item in record.data.get("elements", [])
            if int(item.get("_ifc_id", -1)) == element_id
        ),
        None,
    )
    if element is None:
        raise HTTPException(status_code=404, detail="Bauteil nicht gefunden.")

    converted_updates: dict[str, dict[str, Any]] = {}
    try:
        for pset_name, properties in body.properties.items():
            current_pset = element.get("Psets", {}).get(pset_name)
            if not isinstance(current_pset, dict):
                raise ValueError(f"Property Set „{pset_name}“ wurde nicht gefunden.")
            for property_name, value in properties.items():
                if property_name not in current_pset:
                    raise ValueError(f"Eigenschaft „{property_name}“ wurde nicht gefunden.")
                converted = coerce_ifc_property(value, current_pset[property_name])
                if converted != current_pset[property_name]:
                    converted_updates.setdefault(pset_name, {})[property_name] = converted
        update_ifc_element(record.model, element_id, body.attributes, converted_updates)
        filename = record.name
        record.data = extract_ifc_data(record.model)
        record.data["filename"] = filename
        updated = next(
            item for item in record.data["elements"]
            if int(item["_ifc_id"]) == element_id
        )
        return _public_element(updated, record)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/models/{model_id}/export")
def export_model(
    model_id: str,
    x_session_id: str = Header(default="local", alias="X-Session-ID"),
) -> Response:
    record = _model(_workspace(x_session_id), model_id)
    filename = _download_name(record.name, ".ifc")
    return Response(
        content=export_ifc(record.model),
        media_type="application/x-step",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/api/models/export.zip")
def export_models_zip(
    x_session_id: str = Header(default="local", alias="X-Session-ID"),
) -> Response:
    workspace = _workspace(x_session_id)
    if not workspace.models:
        raise HTTPException(status_code=404, detail="Keine IFC-Modelle geladen.")
    buffer = io.BytesIO()
    used_names: set[str] = set()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for index, record in enumerate(workspace.models, start=1):
            filename = _download_name(record.name, ".ifc")
            if filename in used_names:
                filename = _download_name(f"{Path(record.name).stem}_{index}", ".ifc")
            used_names.add(filename)
            archive.writestr(filename, export_ifc(record.model))
    return Response(
        content=buffer.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="ifc_modelle_bearbeitet.zip"'},
    )


@app.get("/api/export/elements.csv")
def export_elements_csv(
    x_session_id: str = Header(default="local", alias="X-Session-ID"),
) -> Response:
    workspace = _workspace(x_session_id)
    fields = [
        "SourceModel", "GlobalId", "Name", "Type", "ObjectType",
        "PredefinedType", "Storey", "Material", "HasGeometry",
    ]
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=fields, extrasaction="ignore")
    writer.writeheader()
    for record in workspace.models:
        for element in record.data.get("elements", []):
            row = dict(element)
            row["SourceModel"] = record.name
            writer.writerow(row)
    content = "\ufeff" + buffer.getvalue()
    return Response(
        content=content.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="bim_bauteile.csv"'},
    )


@app.post("/api/documents")
def upload_documents(
    files: list[UploadFile] = File(...),
    x_session_id: str = Header(default="local", alias="X-Session-ID"),
) -> dict[str, Any]:
    workspace = _workspace(x_session_id)
    added: list[dict[str, str]] = []
    failures: list[dict[str, str]] = []
    known_names = {document["name"] for document in workspace.documents}
    for upload in files:
        name = Path(upload.filename or "dokument.txt").name
        try:
            if Path(name).suffix.lower() not in DOCUMENT_SUFFIXES:
                raise ValueError("Unterstützt werden TXT, MD, CSV und PDF.")
            content = upload.file.read(MAX_UPLOAD_BYTES + 1)
            if len(content) > MAX_UPLOAD_BYTES:
                raise ValueError("Die Datei überschreitet das Limit von 200 MB.")
            if name in known_names:
                raise ValueError("Ein Dokument mit diesem Dateinamen ist bereits geladen.")
            document = {"name": name, "text": load_text_document(name, content)}
            workspace.documents.append(document)
            added.append({"name": name})
            known_names.add(name)
        except Exception as exc:
            failures.append({"name": name, "error": str(exc)})
        finally:
            upload.file.close()
    return {"documents": [{"name": item["name"]} for item in workspace.documents], "added": added, "failures": failures}


@app.get("/api/documents")
def list_documents(
    x_session_id: str = Header(default="local", alias="X-Session-ID"),
) -> dict[str, Any]:
    workspace = _workspace(x_session_id)
    return {
        "documents": [
            {"name": document["name"], "preview": document["text"][:5000]}
            for document in workspace.documents
        ]
    }


@app.get("/api/chat")
def get_chat(
    x_session_id: str = Header(default="local", alias="X-Session-ID"),
) -> dict[str, Any]:
    return {"messages": _workspace(x_session_id).chat}


@app.post("/api/chat")
def chat(
    body: ChatRequest,
    x_session_id: str = Header(default="local", alias="X-Session-ID"),
) -> dict[str, Any]:
    workspace = _workspace(x_session_id)
    if not workspace.models:
        raise HTTPException(status_code=400, detail="Lade zuerst mindestens ein IFC-Modell.")
    question = body.question.strip()
    if not question:
        raise HTTPException(status_code=400, detail="Bitte eine Frage eingeben.")
    context_answer = answer_question(question, _aggregate(workspace))
    answer = context_answer
    if body.use_ollama:
        ollama_answer = ollama_chat(question, context_answer, body.ollama_model)
        if ollama_answer:
            answer = ollama_answer
        else:
            answer += "\n\nOllama war nicht erreichbar. Die lokale BIM-Auswertung wurde stattdessen verwendet."
    workspace.chat.extend([
        {"role": "user", "content": question},
        {"role": "assistant", "content": answer},
    ])
    return {"answer": answer, "messages": workspace.chat}


@app.delete("/api/chat")
def clear_chat(
    x_session_id: str = Header(default="local", alias="X-Session-ID"),
) -> dict[str, list[Any]]:
    workspace = _workspace(x_session_id)
    workspace.chat = []
    return {"messages": []}


@app.delete("/api/workspace")
def clear_workspace(
    x_session_id: str = Header(default="local", alias="X-Session-ID"),
) -> dict[str, str]:
    normalized_id = x_session_id or "local"
    if not ALLOWED_SESSION_ID.fullmatch(normalized_id):
        raise HTTPException(status_code=400, detail="Ungültige Sitzungs-ID.")
    workspaces.pop(normalized_id, None)
    return {"status": "cleared"}


frontend_dist = PROJECT_ROOT / "frontend" / "dist"
if (frontend_dist / "index.html").is_file():
    app.mount("/assets", StaticFiles(directory=frontend_dist / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def frontend_files(path: str) -> FileResponse:
        if path.startswith("api/"):
            raise HTTPException(status_code=404, detail="API-Endpunkt nicht gefunden.")
        candidate = (frontend_dist / path).resolve()
        if candidate.is_file() and frontend_dist.resolve() in candidate.parents:
            return FileResponse(candidate)
        return FileResponse(frontend_dist / "index.html")
else:
    @app.get("/", include_in_schema=False)
    def frontend_not_built() -> dict[str, str]:
        return {
            "message": "React-Frontend noch nicht gebaut.",
            "developmentUrl": "http://127.0.0.1:5173",
            "health": "/api/health",
        }
