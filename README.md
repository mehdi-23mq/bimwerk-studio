# BIM-LLM Studio

Lokale Webanwendung zum Anzeigen, Untersuchen und Bearbeiten von IFC-Modellen. Das Frontend basiert auf React, TypeScript und Three.js; die IFC-Verarbeitung läuft über die Python-API und IfcOpenShell. Modelle und Dokumente werden lokal im Speicher der laufenden Anwendung verarbeitet.

## Funktionen

- Mehrere IFC-, IFCZIP- und IFCXML-Dateien gemeinsam laden, einzeln ein-/ausblenden oder entfernen
- IFC-Dateien können auch über „Dokument oder IFC hinzufügen“ als zusätzliche Modelle importiert werden; PDF/TXT/MD/CSV bleiben Projektdokumente
- Interaktive Three.js-Szene mit IFC-Flächenfarben und -Transparenz, Raster, Orbit, Pan, Zoom sowie passenden Standardansichten
- IFC-Räume werden transparent und Öffnungselemente nicht als massive Volumen dargestellt; Geometriefehler einzelner Modelle blockieren die übrigen nicht
- Bauteil-Explorer mit Suche und Filtern nach Typ und Geschoss
- IFC-Attribute und direkt zugeordnete Property Sets bearbeiten
- Geänderte Modelle einzeln als IFC oder gemeinsam als ZIP exportieren
- Modellübersicht, Material-/Geschossstatistik und CSV-Export
- BIM-Fragen anhand der extrahierten Modelldaten und hochgeladener PDF-/TXT-/MD-/CSV-Dokumente beantworten
- Optionales lokales Ollama-Modell

## Windows-Schnellstart

Voraussetzungen: Python 3.10 oder neuer mit einer von IfcOpenShell unterstützten Version sowie Node.js LTS.

1. Projektordner in PowerShell öffnen.
2. Python-Umgebung erstellen und Abhängigkeiten installieren (falls noch nicht vorhanden):

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

3. Website bauen und starten:

```powershell
.\start_website.ps1
```

Beim ersten Start installiert das Skript die Frontend-Abhängigkeiten, baut die React-Website und startet die lokale API. Öffne danach <http://127.0.0.1:8000>. Die API-Dokumentation ist unter <http://127.0.0.1:8000/docs> erreichbar. Mit `Ctrl+C` wird der Server beendet.

## Frontend-Entwicklung

Terminal 1 — Python-API:

```powershell
.\.venv\Scripts\Activate.ps1
python -m uvicorn api:app --reload --host 127.0.0.1 --port 8000
```

Terminal 2 — React/Vite:

```powershell
Set-Location frontend
npm install
npm run dev
```

Vite öffnet die Entwicklungsoberfläche unter <http://127.0.0.1:5173> und leitet `/api` an den lokalen Python-Server weiter.

## Projektstruktur

```text
BIM_LLM_Studio/
├── api.py
├── bim_core.py
├── start_website.ps1
├── requirements.txt
├── frontend/
│   ├── package.json
│   ├── index.html
│   └── src/
└── examples/
    └── demo_building.ifc
```

`app.py` bleibt als ältere Streamlit-Oberfläche erhalten; der empfohlene Einstieg ist `start_website.ps1`.

## Ollama (optional)

Ollama lokal installieren, ein Modell laden (zum Beispiel `ollama pull llama3.2`) und Ollama starten. In der Website links „Ollama verwenden“ aktivieren und den Modellnamen eintragen. Ohne Ollama nutzt die Anwendung weiterhin die lokale regelbasierte BIM-Auswertung.

## Fachliche Grenzen

Die Anwendung ist ein lokaler Prototyp zur Datenexploration. Sie ersetzt keine Kollisionsprüfung, Normenprüfung, Tragwerksplanung oder fachliche Freigabe. IFC-Modelle werden gemäß ihren Weltkoordinaten überlagert. Die Detailtreue hängt von der im IFC enthaltenen Geometrie und Exportqualität ab; Materialfarben stammen aus IFC-Daten und Fallbacks, externe Texturen werden nicht geladen. Änderungen betreffen Eigenschaften, nicht die 3D-Geometrie.
