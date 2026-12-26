import os
import re
import json
import math
import urllib.request
import urllib.error
from collections import Counter

def _safe(v):
    if v is None:
        return ""
    if isinstance(v, (str, int, float, bool)):
        return str(v)
    try:
        return str(v)
    except Exception:
        return ""

def parse_ifc(path):
    """Parse IFC using IfcOpenShell. Returns normalized element records."""
    try:
        import ifcopenshell
    except ImportError as exc:
        raise RuntimeError("IfcOpenShell ist nicht installiert. Installiere requirements.txt oder nutze die Beispieldatei nach Installation.") from exc

    model = ifcopenshell.open(path)
    data = extract_ifc_data(model)
    data["_ifc_model"] = model
    return data

def extract_ifc_data(model):
    import ifcopenshell.util.element

    elements = []
    products = [
        obj for obj in model.by_type("IfcProduct")
        if obj.is_a("IfcElement") or getattr(obj, "Representation", None)
    ]
    for obj in products:
        psets = ifcopenshell.util.element.get_psets(obj)
        direct_psets = ifcopenshell.util.element.get_psets(obj, should_inherit=False)
        flat = {}
        for pset_name, props in psets.items():
            if isinstance(props, dict):
                for key, value in props.items():
                    if key != "id" and value not in (None, ""):
                        flat[f"{pset_name}.{key}"] = _safe(value)
        editable_psets = {}
        pset_ids = {}
        for pset_name, props in direct_psets.items():
            if not isinstance(props, dict):
                continue
            editable_psets[pset_name] = {
                key: value for key, value in props.items()
                if key != "id" and value is not None
            }
            if props.get("id") is not None:
                pset_ids[pset_name] = props["id"]
        try:
            storey_obj = ifcopenshell.util.element.get_container(obj)
            storey = getattr(storey_obj, "Name", "") if storey_obj else ""
        except Exception:
            storey = ""
        try:
            materials = ifcopenshell.util.element.get_materials(obj)
            material = ", ".join(sorted(set(_safe(getattr(m, "Name", "")) for m in materials if getattr(m, "Name", ""))))
        except Exception:
            material = ""
        predefined = getattr(obj, "PredefinedType", "")
        elements.append({
            "GlobalId": _safe(getattr(obj, "GlobalId", "")),
            "Name": _safe(getattr(obj, "Name", "")),
            "Description": _safe(getattr(obj, "Description", "")),
            "Type": obj.is_a(),
            "ObjectType": _safe(getattr(obj, "ObjectType", "")),
            "Tag": _safe(getattr(obj, "Tag", "")),
            "PredefinedType": _safe(predefined),
            "Storey": _safe(storey),
            "Material": material,
            "HasGeometry": bool(getattr(obj, "Representation", None)),
            "Properties": flat,
            "Psets": editable_psets,
            "_ifc_id": obj.id(),
            "_pset_ids": pset_ids
        })
    return {"schema": getattr(model, "schema", "IFC"), "elements": elements, "documents": []}

def build_ifc_geometry(model):
    """Create world-coordinate meshes keyed by IFC entity id."""
    import ifcopenshell.geom
    import ifcopenshell.util.element

    def color_for_material_name(name):
        material = name.lower()
        materials = (
            (("concrete", "beton", "mortar", "mörtel"), "#c4c3bd"),
            (("steel", "stahl", "metal", "metall", "aluminium"), "#98a5b1"),
            (("wood", "holz", "timber"), "#a97849"),
            (("glass", "glas"), "#79c5e8"),
            (("brick", "masonry", "ziegel", "mauerwerk"), "#a85c4d"),
            (("insulation", "dämm", "daemm"), "#e4cf7a"),
        )
        for words, color in materials:
            if any(word in material for word in words):
                return color
        return None

    def fallback_color(element):
        colors = {
            "IfcWall": "#d6d0c4",
            "IfcSlab": "#c0c4c6",
            "IfcColumn": "#aeb7bd",
            "IfcBeam": "#b8ada0",
            "IfcDoor": "#9b6b45",
            "IfcWindow": "#79c5e8",
            "IfcSpace": "rgba(120, 170, 205, 0.180)",
        }
        return colors.get(element.is_a(), "#c5c9cc")

    def rgba_color(diffuse, transparency):
        channels = [float(diffuse.r()), float(diffuse.g()), float(diffuse.b())]
        channels = [
            max(0, min(255, round(channel * 255))) if math.isfinite(channel) else 190
            for channel in channels
        ]
        alpha = 1.0 - transparency if math.isfinite(transparency) and 0 <= transparency <= 1 else 1.0
        return f"rgba({channels[0]}, {channels[1]}, {channels[2]}, {alpha:.3f})"

    settings = ifcopenshell.geom.settings()
    settings.set(settings.USE_WORLD_COORDS, True)
    iterator = ifcopenshell.geom.iterator(settings, model, max(1, min(os.cpu_count() or 1, 4)))
    geometry = {}
    if not iterator.initialize():
        return geometry
    while True:
        shape = iterator.get()
        element_id = int(shape.id)
        element = model.by_id(element_id)
        if element.is_a("IfcOpeningElement"):
            if not iterator.next():
                break
            continue
        vertices = list(shape.geometry.verts)
        faces = list(shape.geometry.faces)
        if vertices and faces:
            material_names = [
                str(getattr(material, "Name", "") or "")
                for material in ifcopenshell.util.element.get_materials(element)
            ]
            semantic_color = next(
                (color for name in material_names if (color := color_for_material_name(name))),
                None,
            )
            default_color = semantic_color or fallback_color(element)
            styled_materials = []
            for material in shape.geometry.materials:
                name = str(material.name)
                diffuse = material.diffuse
                if diffuse is None:
                    styled_materials.append(default_color)
                    continue
                is_default = name.lower() == "defaultmaterial"
                rgb = (float(diffuse.r()), float(diffuse.g()), float(diffuse.b()))
                is_neutral = max(rgb) - min(rgb) < 0.03
                if semantic_color and (is_default or is_neutral):
                    color = semantic_color
                else:
                    transparency = float(material.transparency or 0.0)
                    if element.is_a("IfcSpace"):
                        transparency = max(transparency, 0.82)
                    color = rgba_color(diffuse, transparency)
                styled_materials.append(color)
            material_ids = list(shape.geometry.material_ids or [])
            face_colors = [
                styled_materials[material_ids[index]] if index < len(material_ids) and 0 <= material_ids[index] < len(styled_materials) else default_color
                for index in range(len(faces) // 3)
            ]
            geometry[element_id] = {
                "vertices": vertices,
                "faces": faces,
                "face_colors": face_colors,
            }
        if not iterator.next():
            break
    return geometry

def coerce_ifc_property(value, original):
    """Convert an edited property value without changing its basic IFC value type."""
    text = str(value)
    if isinstance(original, bool):
        normalized = text.strip().lower()
        if normalized in ("true", "1", "ja", "yes"):
            return True
        if normalized in ("false", "0", "nein", "no"):
            return False
        raise ValueError("Boolesche Werte bitte als Ja/Nein oder True/False eingeben.")
    if isinstance(original, int):
        try:
            return int(text)
        except ValueError as exc:
            raise ValueError(f"„{text}“ ist keine gültige Ganzzahl.") from exc
    if isinstance(original, float):
        try:
            return float(text.replace(",", "."))
        except ValueError as exc:
            raise ValueError(f"„{text}“ ist keine gültige Zahl.") from exc
    return text

def update_ifc_element(model, element_id, attributes, property_updates):
    import ifcopenshell.util.element
    from ifcopenshell.api.pset import edit_pset

    element = model.by_id(int(element_id))
    if not element.is_a("IfcProduct"):
        raise ValueError("Das ausgewählte IFC-Objekt ist kein Produkt.")

    allowed_attributes = {"Name", "Description", "ObjectType", "Tag"}
    info = element.get_info()
    for name, value in attributes.items():
        if name not in allowed_attributes or name not in info:
            raise ValueError(f"Das Attribut {name} kann für dieses Objekt nicht bearbeitet werden.")
        setattr(element, name, value or None)

    direct_psets = ifcopenshell.util.element.get_psets(element, should_inherit=False)
    for pset_name, properties in property_updates.items():
        pset_info = direct_psets.get(pset_name)
        if not pset_info or pset_info.get("id") is None:
            raise ValueError(f"Das Property Set „{pset_name}“ ist dem Bauteil nicht direkt zugeordnet.")
        edit_pset(model, pset=model.by_id(pset_info["id"]), properties=properties)

def export_ifc(model):
    """Serialize the edited model as an IFC-SPF (.ifc) file."""
    return model.to_string().encode("utf-8")

def load_text_document(name, content):
    suffix = name.lower().rsplit(".", 1)[-1] if "." in name else ""
    if suffix == "pdf":
        try:
            from pypdf import PdfReader
            import io
            reader = PdfReader(io.BytesIO(content))
            return "\n".join(page.extract_text() or "" for page in reader.pages)
        except ImportError:
            raise RuntimeError("Für PDF-Dateien bitte pypdf installieren.")
    return content.decode("utf-8", errors="ignore")

def summarize_model(data):
    elements = data.get("elements", [])
    if not elements:
        return "Keine Bauteile vorhanden."
    types = Counter(e.get("Type", "Unbekannt") for e in elements)
    storeys = sorted(set(e.get("Storey") for e in elements if e.get("Storey")))
    lines = [f"**IFC-Schema:** {data.get('schema','unbekannt')}", f"**Erkannte Elemente:** {len(elements)}"]
    lines.append("**Häufigste Bauteiltypen:**")
    lines.extend([f"- {k}: {v}" for k,v in types.most_common(8)])
    lines.append("**Geschosse:** " + (", ".join(storeys) if storeys else "Keine Geschosszuordnung erkannt"))
    materials = Counter(e.get("Material") for e in elements if e.get("Material"))
    if materials:
        lines.append("**Materialien:** " + ", ".join(f"{k} ({v})" for k,v in materials.most_common(8)))
    return "\n".join(lines)

def _filter_elements(question, elements):
    q = question.lower()
    type_map = {
        "stütz": "IfcColumn", "säule": "IfcColumn", "column": "IfcColumn",
        "wand": "IfcWall", "wände": "IfcWall", "wall": "IfcWall",
        "decke": "IfcSlab", "platten": "IfcSlab", "slab": "IfcSlab",
        "träger": "IfcBeam", "balken": "IfcBeam", "beam": "IfcBeam",
        "tür": "IfcDoor", "door": "IfcDoor", "fenster": "IfcWindow", "window": "IfcWindow",
        "treppe": "IfcStair", "stair": "IfcStair"
    }
    wanted = next((v for k,v in type_map.items() if k in q), None)
    if wanted:
        return [e for e in elements if e.get("Type") == wanted or e.get("Type","").startswith(wanted)]
    return elements

def answer_question(question, data):
    elements = data.get("elements", [])
    q = question.lower()
    if any(w in q for w in ["wie viele", "anzahl", "count", "how many"]):
        filtered = _filter_elements(question, elements)
        if filtered is not elements and filtered:
            return f"Im IFC-Modell wurden **{len(filtered)}** passende Elemente vom Typ **{filtered[0].get('Type')}** gefunden."
        if filtered is not elements and not filtered:
            return "Im Modell wurden keine passenden Elemente für diesen Bauteiltyp gefunden."
        counts = Counter(e.get("Type","Unbekannt") for e in elements)
        return "Im Modell wurden **{}** Elemente erkannt.\n\n".format(len(elements)) + "\n".join(f"- {k}: {v}" for k,v in counts.most_common(15))
    if any(w in q for w in ["material", "beton", "stahl", "holz"]):
        mats = Counter(e.get("Material") for e in elements if e.get("Material"))
        if not mats: return "Im IFC-Modell wurden keine Materialzuordnungen über die ausgelesenen IFC-Materialbeziehungen gefunden."
        return "Erkannte Materialzuordnungen:\n\n" + "\n".join(f"- {m}: {n} Bauteile" for m,n in mats.most_common(20))
    if any(w in q for w in ["geschoss", "storey", "etage"]):
        by_storey = Counter(e.get("Storey") or "Nicht zugeordnet" for e in elements)
        return "Elemente nach Geschoss:\n\n" + "\n".join(f"- {s}: {n}" for s,n in by_storey.most_common())
    if any(w in q for w in ["zusammenfass", "overview", "überblick", "modell"]):
        return summarize_model(data)
    if any(w in q for w in ["zeige", "liste", "welche", "finde", "suche"]):
        filtered = _filter_elements(question, elements)
        if len(filtered) > 30: filtered = filtered[:30]
        if not filtered: return "Ich habe keine passenden Bauteile gefunden."
        rows = [f"- **{e.get('Name') or 'Ohne Namen'}** ({e.get('Type')}) · Geschoss: {e.get('Storey') or 'nicht zugeordnet'} · Material: {e.get('Material') or 'nicht angegeben'}" for e in filtered]
        return "Passende Bauteile:\n\n" + "\n".join(rows)
    # Search element names and document text for a useful grounded response.
    terms = [t for t in re.findall(r"\w+", q) if len(t) > 3]
    matches = []
    for e in elements:
        hay = " ".join([e.get("Name",""), e.get("Type",""), e.get("Storey",""), e.get("Material",""), json.dumps(e.get("Properties",{}), ensure_ascii=False)]).lower()
        score = sum(1 for t in terms if t in hay)
        if score: matches.append((score,e))
    matches.sort(key=lambda x:x[0], reverse=True)
    if matches:
        out = []
        for _,e in matches[:8]:
            out.append(f"- {e.get('Name') or 'Ohne Namen'} ({e.get('Type')}); Geschoss: {e.get('Storey') or 'nicht zugeordnet'}; Material: {e.get('Material') or 'nicht angegeben'}")
        return "Ich habe diese passenden Modellobjekte gefunden:\n\n" + "\n".join(out)
    docs = data.get("documents", [])
    doc_hits = []
    for d in docs:
        text = d.get("text","")
        for term in terms:
            pos = text.lower().find(term)
            if pos >= 0:
                doc_hits.append(f"**{d['name']}**: …{text[max(0,pos-180):pos+420]}…")
                break
    if doc_hits:
        return "Ich habe passende Textstellen in deinen Dokumenten gefunden:\n\n" + "\n\n".join(doc_hits[:5])
    return ("Ich kann diese Frage mit den aktuell ausgelesenen Daten noch nicht sicher beantworten. "
            "Versuche eine Frage zu Anzahl, Bauteiltypen, Materialien, Geschossen oder Bauteilnamen. "
            "Die Antworten beruhen nur auf den geladenen Daten.")

def ollama_chat(question, grounded_context, model="llama3.2"):
    prompt = (
        "Du bist ein BIM-Datenassistent. Beantworte die Frage ausschließlich anhand des bereitgestellten "
        "Kontexts. Erfinde keine Eigenschaften. Wenn Informationen fehlen, sage das ausdrücklich.\n\n"
        f"Kontext aus dem IFC-Modell und den Dokumenten:\n{grounded_context}\n\n"
        f"Frage: {question}"
    )
    payload = json.dumps({"model": model, "prompt": prompt, "stream": False}).encode("utf-8")
    req = urllib.request.Request("http://localhost:11434/api/generate", data=payload, headers={"Content-Type":"application/json"})
    try:
        with urllib.request.urlopen(req, timeout=90) as response:
            result = json.loads(response.read().decode("utf-8"))
            return result.get("response", "").strip()
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
        return None
