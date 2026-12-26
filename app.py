import streamlit as st
import pandas as pd
from pathlib import Path
import tempfile
import os
import hashlib
import io
import math
import uuid
import zipfile
import plotly.graph_objects as go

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

st.set_page_config(page_title="BIM-LLM Studio", page_icon="🏗️", layout="wide")

st.markdown("""
<style>
.block-container {padding-top: 1.5rem; max-width: 1500px;}
.hero {padding: 1.4rem 1.6rem; border-radius: 16px; background: linear-gradient(120deg,#102a43,#176b87); color: white; margin-bottom: 1rem;}
.hero h1 {margin:0; font-size:2rem;} .hero p {margin:.45rem 0 0 0; color:#d9edf7;}
.small-muted {color: #718096; font-size: .9rem;}
.metric-card {border:1px solid rgba(128,128,128,.25); border-radius:12px; padding:12px;}
</style>
""", unsafe_allow_html=True)

if "model_data" not in st.session_state:
    st.session_state.model_data = None
if "chat" not in st.session_state:
    st.session_state.chat = []
if "ifc_model" not in st.session_state:
    st.session_state.ifc_model = None
if "model_geometry" not in st.session_state:
    st.session_state.model_geometry = {}
if "ifc_models" not in st.session_state:
    st.session_state.ifc_models = []
    old_model = st.session_state.get("ifc_model")
    old_data = st.session_state.get("model_data")
    if old_model is not None and old_data:
        st.session_state.ifc_models.append({
            "uid": uuid.uuid4().hex,
            "name": old_data.get("filename", "IFC-Modell"),
            "data": old_data,
            "model": old_model,
            "geometry": st.session_state.model_geometry,
            "geometry_error": st.session_state.get("geometry_error"),
            "visible": True,
        })
if "extra_documents" not in st.session_state:
    st.session_state.extra_documents = (st.session_state.get("model_data") or {}).get("documents", [])

st.markdown("""
<div class="hero">
  <h1>🏗️ BIM-LLM Studio</h1>
  <p>IFC-Modelle verstehen · Bauteile analysieren · Fragen mit KI-Unterstützung beantworten</p>
</div>
""", unsafe_allow_html=True)

def combine_ifc_models(models, documents):
    elements = []
    schemas = []
    for model_index, entry in enumerate(models):
        schema = entry["data"].get("schema", "IFC")
        if schema not in schemas:
            schemas.append(schema)
        for element in entry["data"]["elements"]:
            combined_element = dict(element)
            combined_element["_model_index"] = model_index
            combined_element["SourceModel"] = entry["name"]
            elements.append(combined_element)
    filenames = [entry["name"] for entry in models]
    return {
        "schema": ", ".join(schemas) or "IFC",
        "elements": elements,
        "documents": documents,
        "filename": filenames[0] if len(filenames) == 1 else f"{len(filenames)} IFC-Modelle",
    }

def visible_model_meshes(models):
    meshes = []
    for model_index, entry in enumerate(models):
        if not entry.get("visible", True):
            continue
        elements_by_id = {element["_ifc_id"]: element for element in entry["data"]["elements"]}
        for element_id, mesh in entry["geometry"].items():
            element = elements_by_id.get(element_id)
            if element is None:
                continue
            label = (
                f"{entry['name']} · {element.get('Name') or 'Ohne Namen'} · "
                f"{element.get('Type')} · {element.get('GlobalId')}"
            )
            meshes.append({
                "key": (model_index, element_id),
                "element": element,
                "mesh": mesh,
                "label": label,
            })
    return meshes

def _grid_spacing(span):
    target = max(span / 14, 0.1)
    magnitude = 10 ** math.floor(math.log10(target))
    for multiplier in (1, 2, 5, 10):
        spacing = multiplier * magnitude
        if spacing >= target:
            return spacing
    return 10 * magnitude

def build_viewer_figure(meshes, selected_key, show_grid, camera_revision):
    x, y, z, hover_text = [], [], [], []
    i, j, k, face_colors = [], [], [], []
    for item in meshes:
        mesh = item["mesh"]
        vertices = mesh["vertices"]
        offset = len(x)
        for vertex_index in range(0, len(vertices), 3):
            x.append(vertices[vertex_index])
            y.append(vertices[vertex_index + 1])
            z.append(vertices[vertex_index + 2])
            hover_text.append(item["label"])
        faces = mesh["faces"]
        for face_index in range(0, len(faces), 3):
            i.append(offset + faces[face_index])
            j.append(offset + faces[face_index + 1])
            k.append(offset + faces[face_index + 2])
            if item["key"] == selected_key:
                face_colors.append("rgba(255, 176, 0, 1)")
            else:
                colors = mesh.get("face_colors", [])
                color_index = face_index // 3
                face_colors.append(colors[color_index] if color_index < len(colors) else "#c5c9cc")
    if not x:
        return None

    center_x = (min(x) + max(x)) / 2
    center_y = (min(y) + max(y)) / 2
    center_z = (min(z) + max(z)) / 2
    figure = go.Figure(data=[go.Mesh3d(
        x=[value - center_x for value in x],
        y=[value - center_y for value in y],
        z=[value - center_z for value in z],
        i=i,
        j=j,
        k=k,
        facecolor=face_colors,
        text=hover_text,
        hovertemplate="%{text}<extra></extra>",
        flatshading=True,
        lighting={"ambient": 0.55, "diffuse": 0.8, "specular": 0.15, "roughness": 0.7},
    )])
    if show_grid:
        minimum_x, maximum_x = min(x), max(x)
        minimum_y, maximum_y = min(y), max(y)
        span = max(maximum_x - minimum_x, maximum_y - minimum_y, 0.1)
        spacing = _grid_spacing(span)
        floor_z = min(z) - max((max(z) - min(z)) * 0.02, spacing * 0.02)
        grid_x, grid_y, grid_z = [], [], []
        position = math.floor(minimum_x / spacing) * spacing
        while position <= maximum_x + spacing:
            grid_x.extend([position - center_x, position - center_x, None])
            grid_y.extend([minimum_y - center_y, maximum_y - center_y, None])
            grid_z.extend([floor_z - center_z, floor_z - center_z, None])
            position += spacing
        position = math.floor(minimum_y / spacing) * spacing
        while position <= maximum_y + spacing:
            grid_x.extend([minimum_x - center_x, maximum_x - center_x, None])
            grid_y.extend([position - center_y, position - center_y, None])
            grid_z.extend([floor_z - center_z, floor_z - center_z, None])
            position += spacing
        figure.add_trace(go.Scatter3d(
            x=grid_x,
            y=grid_y,
            z=grid_z,
            mode="lines",
            line={"color": "rgba(120, 130, 140, 0.35)", "width": 2},
            hoverinfo="skip",
            showlegend=False,
        ))
    figure.update_layout(
        height=700,
        margin={"l": 0, "r": 0, "t": 10, "b": 0},
        scene={
            "xaxis": {"visible": False},
            "yaxis": {"visible": False},
            "zaxis": {"visible": False},
            "aspectmode": "data",
            "bgcolor": "rgba(0,0,0,0)",
            "uirevision": camera_revision,
        },
        uirevision="ifc-viewer-layout",
        showlegend=False,
    )
    return figure

def export_models_archive(models):
    archive_buffer = io.BytesIO()
    used_names = set()
    with zipfile.ZipFile(archive_buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for index, entry in enumerate(models, start=1):
            stem = Path(entry["name"]).stem or f"modell_{index}"
            filename = f"{stem}_bearbeitet.ifc"
            if filename in used_names:
                filename = f"{stem}_{index}_bearbeitet.ifc"
            used_names.add(filename)
            archive.writestr(filename, export_ifc(entry["model"]))
    return archive_buffer.getvalue()

with st.sidebar:
    st.header("⚙️ Einstellungen")
    st.subheader("LLM-Verbindung")
    use_ollama = st.toggle("Lokales Ollama verwenden", value=False)
    model_name = st.text_input("Ollama-Modell", value="llama3.2")
    st.caption("Ollama muss lokal laufen. Ohne Ollama funktioniert die regelbasierte BIM-Fragehilfe.")
    st.divider()
    st.subheader("Daten laden")
    ifc_files = st.file_uploader("IFC-Modelle hochladen", type=["ifc", "ifczip", "ifcxml"], accept_multiple_files=True)
    import_mode = st.radio(
        "Importmodus",
        ["Vorhandene Modelle ersetzen", "Zu vorhandenen Modellen hinzufügen"],
        help="Mehrere ausgewählte IFC-Dateien werden gemeinsam in einer 3D-Szene angezeigt.",
    )
    docs = st.file_uploader("Zusätzliche Dokumente (TXT / MD / CSV / PDF)", type=["txt","md","csv","pdf"], accept_multiple_files=True)
    load_button = st.button("IFC-Dateien einlesen", type="primary", use_container_width=True)

if load_button:
    if not ifc_files:
        st.warning("Bitte wähle mindestens eine IFC-Datei aus.")
    else:
        loaded_models = []
        failed_files = []
        skipped_duplicates = []
        existing_hashes = {
            entry["source_hash"]
            for entry in st.session_state.ifc_models
            if entry.get("source_hash")
        } if import_mode == "Zu vorhandenen Modellen hinzufügen" else set()
        for uploaded_file in ifc_files:
            tmp_path = None
            try:
                with st.spinner(f"{uploaded_file.name} wird eingelesen …"):
                    uploaded_bytes = uploaded_file.getvalue()
                    source_hash = hashlib.sha256(uploaded_bytes).hexdigest()
                    if source_hash in existing_hashes:
                        skipped_duplicates.append(uploaded_file.name)
                        continue
                    existing_hashes.add(source_hash)
                    suffix = Path(uploaded_file.name).suffix or ".ifc"
                    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
                        tmp.write(uploaded_bytes)
                        tmp_path = tmp.name
                    model_data = parse_ifc(tmp_path)
                    model = model_data.pop("_ifc_model")
                    model_data["filename"] = uploaded_file.name
                    model_data["documents"] = []
                    geometry_error = None
                    try:
                        geometry = build_ifc_geometry(model)
                    except Exception as error:
                        geometry = {}
                        geometry_error = str(error)
                    loaded_models.append({
                        "uid": uuid.uuid4().hex,
                        "name": uploaded_file.name,
                        "source_hash": source_hash,
                        "data": model_data,
                        "model": model,
                        "geometry": geometry,
                        "geometry_error": geometry_error,
                        "visible": True,
                    })
            except Exception as error:
                failed_files.append((uploaded_file.name, str(error)))
            finally:
                if tmp_path:
                    try:
                        os.unlink(tmp_path)
                    except OSError:
                        pass

        added_documents = []
        for doc in docs or []:
            try:
                added_documents.append({"name": doc.name, "text": load_text_document(doc.name, doc.getvalue())})
            except Exception as error:
                st.warning(f"{doc.name} konnte nicht gelesen werden: {error}")

        if loaded_models:
            if import_mode == "Zu vorhandenen Modellen hinzufügen":
                st.session_state.ifc_models = st.session_state.ifc_models + loaded_models
                st.session_state.extra_documents.extend(added_documents)
            else:
                st.session_state.ifc_models = loaded_models
                st.session_state.extra_documents = added_documents
            st.session_state.model_data = combine_ifc_models(
                st.session_state.ifc_models,
                st.session_state.extra_documents,
            )
            st.session_state.chat = []
            total_elements = sum(len(entry["data"]["elements"]) for entry in loaded_models)
            st.success(f"{len(loaded_models)} IFC-Datei(en) eingelesen: {total_elements} Bauteile.")
            for entry in loaded_models:
                if entry["geometry_error"]:
                    st.warning(f"{entry['name']}: 3D-Geometrie konnte nicht erstellt werden: {entry['geometry_error']}")
        if skipped_duplicates:
            st.info(f"Bereits geladene IFC-Dateien übersprungen: {', '.join(skipped_duplicates)}")
        for filename, error in failed_files:
            st.error(f"{filename} konnte nicht verarbeitet werden: {error}")
            st.info("Unterstützt werden IFC2X3, IFC4 und IFC4X3, sofern die Datei gültig und von IfcOpenShell lesbar ist.")

if not st.session_state.ifc_models:
    st.info("👈 Wähle links eine oder mehrere IFC-Dateien aus und klicke auf **IFC-Dateien einlesen**. Du kannst die Oberfläche auch mit der Beispieldatei testen.")
    demo_path = Path(__file__).parent / "examples" / "demo_building.ifc"
    if st.button("Beispiel-IFC laden"):
        try:
            model_data = parse_ifc(str(demo_path))
            model = model_data.pop("_ifc_model")
            model_data["filename"] = "demo_building.ifc"
            st.session_state.ifc_models = [{
                "uid": uuid.uuid4().hex,
                "name": "demo_building.ifc",
                "data": model_data,
                "model": model,
                "geometry": build_ifc_geometry(model),
                "geometry_error": None,
                "visible": True,
            }]
            st.session_state.extra_documents = []
            st.session_state.model_data = combine_ifc_models(st.session_state.ifc_models, [])
            st.rerun()
        except Exception as e:
            st.error(str(e))
    st.stop()

models = st.session_state.ifc_models
data = combine_ifc_models(models, st.session_state.extra_documents)
st.session_state.model_data = data
elements = data["elements"]
df = pd.DataFrame(elements)
if df.empty:
    df = pd.DataFrame(columns=["GlobalId","Name","Type","ObjectType","PredefinedType","Storey","Material","HasGeometry"])
export_df = df.drop(columns=[column for column in ("Psets", "Properties", "_ifc_id", "_pset_ids", "_model_index") if column in df.columns])

st.caption(f"📁 Aktives Modell: **{data.get('filename','IFC-Modell')}**")
m1,m2,m3,m4 = st.columns(4)
m1.metric("Bauteile", len(elements))
m2.metric("Geschosse", len(set(x.get("Storey") for x in elements if x.get("Storey"))))
m3.metric("Bauteiltypen", len(set(x.get("Type") for x in elements if x.get("Type"))))
m4.metric("Dokumente", len(data.get("documents", [])))

tabs = st.tabs(["🧊 3D-Modell", "💬 BIM Chat", "🧱 Bauteile", "📊 Modellübersicht", "📚 Dokumente & Hilfe"])

with tabs[0]:
    st.subheader("IFC-Modelle in einer 3D-Szene")
    st.caption(
        f"Schemas: **{data.get('schema', 'unbekannt')}** · "
        "Die Überlagerung verwendet IFC-Weltkoordinaten; für deckungsgleiche Modelle müssen diese zusammenpassen."
    )
    visibility_columns = st.columns(3)
    for index, entry in enumerate(models):
        visible = visibility_columns[index % len(visibility_columns)].checkbox(
            f"{entry['name']} ({len(entry['data']['elements'])} Bauteile)",
            value=entry.get("visible", True),
            key=f"show_ifc_model_{entry['uid']}",
        )
        entry["visible"] = visible
        if entry.get("geometry_error"):
            st.warning(f"{entry['name']}: {entry['geometry_error']}")

    visible_mesh_list = visible_model_meshes(models)
    if not visible_mesh_list:
        st.info("Für dieses Modell ist keine darstellbare 3D-Geometrie vorhanden.")
    else:
        labels = {item["key"]: item["label"] for item in visible_mesh_list}
        selected_id = st.selectbox(
            "Bauteil im Modell hervorheben",
            options=[None] + list(labels),
            format_func=lambda value: "Alle Bauteile" if value is None else labels[value],
            key="viewer_selected_element_multi",
        )
        show_grid = st.checkbox("Bodenraster anzeigen", value=True, key="show_ifc_floor_grid")
        camera_revision = ":".join(entry["uid"] for entry in models)
        figure = build_viewer_figure(visible_mesh_list, selected_id, show_grid, camera_revision)
        if figure is not None:
            st.plotly_chart(
                figure,
                use_container_width=True,
                config={"scrollZoom": True, "displayModeBar": True},
                key="ifc_viewer_plot",
            )
            st.caption(
                f"{len(visible_mesh_list)} Bauteile mit Geometrie aus "
                f"{sum(1 for entry in models if entry.get('visible', True))} sichtbaren IFC-Datei(en) · "
                "Mausrad zum Zoomen · Ziehen zum Drehen"
            )
        else:
            st.info("IfcOpenShell hat in dieser IFC-Datei keine darstellbaren Bauteilgeometrien gefunden.")
    if len(models) > 1:
        st.download_button(
            "⬇️ Alle geladenen IFC-Modelle als ZIP herunterladen",
            data=export_models_archive(models),
            file_name="ifc_modelle_bearbeitet.zip",
            mime="application/zip",
            use_container_width=True,
        )

with tabs[1]:
    left, right = st.columns([1.7,1])
    with left:
        st.subheader("Frage dein BIM-Modell")
        st.caption("Beispiele: „Wie viele Stützen gibt es?“, „Welche Materialien kommen vor?“, „Zeige mir alle Wände im Erdgeschoss.“")
        for msg in st.session_state.chat:
            with st.chat_message(msg["role"]):
                st.markdown(msg["content"])
        question = st.chat_input("Stelle eine Frage zu deinem IFC-Modell …")
        if question:
            st.session_state.chat.append({"role":"user","content":question})
            context_answer = answer_question(question, data)
            if use_ollama:
                with st.spinner(f"Frage wird an Ollama ({model_name}) gesendet …"):
                    response = ollama_chat(question, context_answer, model_name)
                if response:
                    answer = response
                else:
                    answer = context_answer + "\n\n⚠️ Ollama war nicht erreichbar. Die lokale BIM-Auswertung wurde stattdessen verwendet."
            else:
                answer = context_answer
            st.session_state.chat.append({"role":"assistant","content":answer})
            st.rerun()
    with right:
        st.subheader("Modell-Schnellinfo")
        st.markdown(summarize_model(data))
        st.download_button("⬇️ Bauteilliste als CSV", export_df.to_csv(index=False).encode("utf-8-sig"), "bim_bauteile.csv", "text/csv", use_container_width=True)

with tabs[2]:
    st.subheader("Bauteil-Explorer")
    if not df.empty:
        c1,c2 = st.columns(2)
        types = sorted([x for x in df["Type"].dropna().unique() if str(x).strip()])
        storeys = sorted([x for x in df["Storey"].dropna().unique() if str(x).strip()])
        selected_type = c1.selectbox("Bauteiltyp", ["Alle"] + types)
        selected_storey = c2.selectbox("Geschoss", ["Alle"] + storeys)
        view = df.copy()
        if selected_type != "Alle": view = view[view["Type"] == selected_type]
        if selected_storey != "Alle": view = view[view["Storey"] == selected_storey]
        visible_columns = [column for column in ("SourceModel","GlobalId","Name","Type","ObjectType","PredefinedType","Storey","Material","HasGeometry") if column in view.columns]
        st.dataframe(view[visible_columns], use_container_width=True, hide_index=True)
        if len(view):
            chosen = st.selectbox(
                "Bauteil für Details auswählen",
                view.index.tolist(),
                format_func=lambda i: (
                    f"{view.loc[i].get('SourceModel', '')} · "
                    f"{view.loc[i].get('Name', 'Ohne Name')} · {view.loc[i].get('Type', '')}"
                ),
            )
            item = elements[int(chosen)]
            st.markdown("#### Eigenschaften bearbeiten")
            model_index = item["_model_index"]
            model_entry = st.session_state.ifc_models[model_index]
            ifc_model = model_entry["model"]
            entity = ifc_model.by_id(item["_ifc_id"])
            supported_attributes = [name for name in ("Name", "Description", "ObjectType", "Tag") if name in entity.get_info()]
            attribute_labels = {"Name": "Name", "Description": "Beschreibung", "ObjectType": "Objekttyp", "Tag": "Kennzeichnung"}
            property_rows = []
            original_values = {}
            for pset_name, properties in item.get("Psets", {}).items():
                for property_name, value in properties.items():
                    if isinstance(value, (str, int, float, bool)):
                        key = (pset_name, property_name)
                        original_values[key] = value
                        property_rows.append({
                            "Property Set": pset_name,
                            "Eigenschaft": property_name,
                            "Wert": str(value),
                        })
            with st.form(f"edit_ifc_element_{model_entry['uid']}_{item['_ifc_id']}"):
                attribute_values = {}
                cols = st.columns(min(2, max(1, len(supported_attributes))))
                for index, name in enumerate(supported_attributes):
                    attribute_values[name] = cols[index % len(cols)].text_input(
                        attribute_labels[name],
                        value=item.get(name, ""),
                    )
                edited_properties = st.data_editor(
                    pd.DataFrame(property_rows, columns=["Property Set", "Eigenschaft", "Wert"]),
                    column_config={"Wert": st.column_config.TextColumn("Wert")},
                    disabled=["Property Set", "Eigenschaft"],
                    hide_index=True,
                    use_container_width=True,
                    key=f"edit_ifc_psets_{model_entry['uid']}_{item['_ifc_id']}",
                )
                save_changes = st.form_submit_button("Änderungen am IFC speichern", type="primary")
            if save_changes:
                property_updates = {}
                try:
                    for _, row in edited_properties.iterrows():
                        key = (row["Property Set"], row["Eigenschaft"])
                        old_value = original_values[key]
                        new_value = coerce_ifc_property(row["Wert"], old_value)
                        if new_value != old_value:
                            property_updates.setdefault(key[0], {})[key[1]] = new_value
                    update_ifc_element(ifc_model, item["_ifc_id"], attribute_values, property_updates)
                    model_entry["data"] = extract_ifc_data(ifc_model)
                    model_entry["data"]["filename"] = model_entry["name"]
                    st.session_state.ifc_models[model_index] = model_entry
                    st.session_state.model_data = combine_ifc_models(
                        st.session_state.ifc_models,
                        st.session_state.extra_documents,
                    )
                    st.success("Änderungen wurden im IFC-Modell übernommen.")
                    st.rerun()
                except (ValueError, TypeError) as e:
                    st.error(f"Änderung konnte nicht übernommen werden: {e}")
                except Exception as e:
                    st.error(f"IFC-Änderung fehlgeschlagen: {e}")
            st.json({key: value for key, value in item.items() if not key.startswith("_")})
            st.download_button(
                "⬇️ Bearbeitetes Modell als IFC herunterladen",
                data=export_ifc(ifc_model),
                file_name=f"{Path(model_entry['name']).stem}_bearbeitet.ifc",
                mime="application/x-step",
                use_container_width=True,
            )
    else:
        st.warning("Keine Bauteile im Modell gefunden.")

with tabs[3]:
    st.subheader("Modellübersicht")
    if not df.empty and "Type" in df:
        counts = df["Type"].fillna("Unbekannt").value_counts().rename_axis("Bauteiltyp").reset_index(name="Anzahl")
        st.bar_chart(counts.set_index("Bauteiltyp"))
        st.dataframe(counts, use_container_width=True, hide_index=True)
        mats = [x.get("Material") for x in elements if x.get("Material")]
        if mats:
            st.write("**Erkannte Materialien**")
            st.write(pd.Series(mats).value_counts().to_dict())
    st.markdown("**Automatische Zusammenfassung**")
    st.markdown(summarize_model(data))

with tabs[4]:
    st.subheader("Zusätzliche Dokumente")
    if data.get("documents"):
        for doc in data["documents"]:
            with st.expander(doc["name"]):
                st.text(doc["text"][:5000] or "Kein lesbarer Text gefunden.")
    else:
        st.info("Noch keine Dokumente hochgeladen. Du kannst PDFs, TXT, MD oder CSV zusammen mit dem IFC-Modell laden.")
    st.markdown("""
    **Was diese erste Version kann**
    - Mehrere IFC2X3-, IFC4- und IFC4X3-Dateien gemeinsam in einer interaktiven 3D-Szene anzeigen.
    - Modelle einzeln ein- und ausblenden sowie Materialfarben, Licht und ein Bodenraster darstellen.
    - Attribute und direkt zugeordnete einfache Property-Set-Werte bearbeiten und das IFC exportieren.
    - IFC-Elemente und ausgewählte Eigenschaften auslesen.
    - Bauteile nach Typ und Geschoss filtern.
    - Fragen anhand der extrahierten Modellinformationen beantworten.
    - Optional ein lokales Ollama-LLM für natürlich formulierte Antworten verwenden.

    **Grenzen**
    - Dies ist ein Prototyp zur Datenexploration, keine BIM-Prüfsoftware.
    - IFC-Modelle werden anhand ihrer Koordinaten überlagert; automatische Ausrichtung oder Geometrieverschiebung ist nicht enthalten.
    - IFC-Materialfarben werden dargestellt, externe Texturen jedoch nicht geladen.
    - Die Bearbeitung verändert Eigenschaften, nicht die 3D-Geometrie.
    - Antworten hängen von den im IFC-Modell vorhandenen Eigenschaften ab.
    - Keine statische Bemessung, Normenprüfung oder Freigabe für Bauentscheidungen.
    """)
