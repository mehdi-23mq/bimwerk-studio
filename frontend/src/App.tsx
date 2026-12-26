import {
  BarChart3,
  Box,
  Boxes,
  Check,
  ChevronDown,
  CircleHelp,
  Download,
  FileSpreadsheet,
  FileText,
  Grid3X3,
  Layers3,
  LoaderCircle,
  MessageSquare,
  Plus,
  Rotate3D,
  Search,
  Send,
  Settings2,
  Upload,
  X,
} from "lucide-react";
import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ChangeEvent,
  type FormEvent,
} from "react";
import {
  askQuestion,
  clearChat,
  download,
  editElement,
  getChat,
  getDocuments,
  getElements,
  getModels,
  getSummary,
  loadDemo,
  setModelVisibility,
  removeModel,
  uploadDocuments,
  uploadModels,
} from "./api";
import IfcViewer from "./viewer/IfcViewer";
import type {
  BimElement,
  ChatMessage,
  DocumentInfo,
  ModelInfo,
  SummaryData,
} from "./types";

type TabId = "viewer" | "chat" | "elements" | "summary" | "documents";
type Notice = { kind: "success" | "error" | "info"; message: string };

const tabs: Array<{ id: TabId; label: string; icon: typeof Box }> = [
  { id: "viewer", label: "3D-Modell", icon: Box },
  { id: "chat", label: "BIM Chat", icon: MessageSquare },
  { id: "elements", label: "Bauteile", icon: Layers3 },
  { id: "summary", label: "Übersicht", icon: BarChart3 },
  { id: "documents", label: "Dokumente", icon: FileText },
];

const editableAttributes = [
  ["Name", "Name"],
  ["Description", "Beschreibung"],
  ["ObjectType", "Objekttyp"],
  ["Tag", "Kennzeichnung"],
] as const;

function geometryWarnings(models: ModelInfo[]): string[] {
  return models.flatMap((model) => {
    if (model.geometryError) {
      return [`${model.name}: 3D-Geometrie konnte nicht erzeugt werden: ${model.geometryError}`];
    }
    if (model.elementCount > 0 && model.geometryCount === 0) {
      return [`${model.name}: ${model.elementCount} IFC-Elemente erkannt, aber keine 3D-Geometrie verfügbar.`];
    }
    return [];
  });
}

function MetricCard({
  label,
  value,
  icon: Icon,
  accent,
}: {
  label: string;
  value: string | number;
  icon: typeof Box;
  accent: string;
}) {
  return (
    <div className="metric-card">
      <span className={`metric-icon ${accent}`}>
        <Icon size={17} />
      </span>
      <div>
        <span className="metric-label">{label}</span>
        <strong>{value}</strong>
      </div>
    </div>
  );
}

function ElementDetails({
  element,
  onSave,
  onExport,
  saving,
}: {
  element: BimElement;
  onSave: (attributes: Record<string, string>, properties: Record<string, Record<string, string>>) => void;
  onExport: () => void;
  saving: boolean;
}) {
  const [attributes, setAttributes] = useState<Record<string, string>>({});
  const [properties, setProperties] = useState<Record<string, string>>({});

  useEffect(() => {
    const nextAttributes: Record<string, string> = {};
    editableAttributes.forEach(([key]) => {
      if (element.editableAttributes.includes(key)) {
        nextAttributes[key] = element[key] ?? "";
      }
    });
    const nextProperties: Record<string, string> = {};
    Object.entries(element.Psets ?? {}).forEach(([setName, values]) => {
      Object.entries(values).forEach(([propertyName, value]) => {
        nextProperties[`${setName}::${propertyName}`] = String(value);
      });
    });
    setAttributes(nextAttributes);
    setProperties(nextProperties);
  }, [element.key, element.Name, element.Description, element.ObjectType, element.Tag, element.Psets]);

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const propertyUpdates: Record<string, Record<string, string>> = {};
    Object.entries(properties).forEach(([compoundKey, value]) => {
      const separator = compoundKey.indexOf("::");
      const setName = compoundKey.slice(0, separator);
      const propertyName = compoundKey.slice(separator + 2);
      const oldValue = element.Psets?.[setName]?.[propertyName];
      if (oldValue !== undefined && String(oldValue) !== value) {
        propertyUpdates[setName] ??= {};
        propertyUpdates[setName][propertyName] = value;
      }
    });
    onSave(attributes, propertyUpdates);
  }

  return (
    <section className="details-card">
      <div className="section-heading compact-heading">
        <div>
          <span className="eyebrow">BAUTEILDETAILS</span>
          <h3>{element.Name || "Ohne Namen"}</h3>
        </div>
        <button className="icon-button" type="button" onClick={onExport} title="IFC exportieren">
          <Download size={16} />
        </button>
      </div>
      <div className="element-meta">
        <span>{element.Type}</span>
        <span>{element.SourceModel}</span>
      </div>
      <div className="element-facts">
        <div><span>Geschoss</span><strong>{element.Storey || "Nicht zugeordnet"}</strong></div>
        <div><span>Material</span><strong>{element.Material || "Nicht angegeben"}</strong></div>
        <div><span>GlobalId</span><strong className="global-id">{element.GlobalId || "—"}</strong></div>
      </div>
      <form className="edit-form" onSubmit={save}>
        <div className="subsection-heading">
          <h4>Attribute & Property Sets</h4>
          <span>änderbar</span>
        </div>
        {editableAttributes.filter(([key]) => element.editableAttributes.includes(key)).map(([key, label]) => (
          <label className="field-label" key={key}>
            {label}
            <input
              value={attributes[key] ?? ""}
              onChange={(event) => setAttributes((current) => ({ ...current, [key]: event.target.value }))}
            />
          </label>
        ))}
        {Object.entries(element.Psets ?? {}).map(([setName, values]) => (
          <div className="pset-block" key={setName}>
            <div className="pset-title">{setName}</div>
            {Object.entries(values).map(([propertyName]) => {
              const compoundKey = `${setName}::${propertyName}`;
              return (
                <label className="field-label" key={compoundKey}>
                  {propertyName}
                  <input
                    value={properties[compoundKey] ?? ""}
                    onChange={(event) => setProperties((current) => ({ ...current, [compoundKey]: event.target.value }))}
                  />
                </label>
              );
            })}
          </div>
        ))}
        <button className="button button-primary button-full" type="submit" disabled={saving}>
          {saving ? <LoaderCircle className="spin" size={16} /> : <Check size={16} />}
          Änderungen im IFC speichern
        </button>
      </form>
    </section>
  );
}

function Distribution({
  title,
  rows,
  color,
}: {
  title: string;
  rows: Record<string, number>;
  color: string;
}) {
  const items = Object.entries(rows).slice(0, 8);
  const maximum = Math.max(1, ...items.map(([, count]) => count));
  return (
    <section className="distribution-card">
      <div className="subsection-heading">
        <h3>{title}</h3>
        <span>{Object.keys(rows).length} Einträge</span>
      </div>
      {items.length ? items.map(([label, count]) => (
        <div className="distribution-row" key={label}>
          <div className="distribution-label"><span>{label}</span><strong>{count}</strong></div>
          <div className="bar-track"><span style={{ width: `${Math.max(3, (count / maximum) * 100)}%`, background: color }} /></div>
        </div>
      )) : <p className="muted">Noch keine Daten vorhanden.</p>}
    </section>
  );
}

export default function App() {
  const [models, setModels] = useState<ModelInfo[]>([]);
  const [elements, setElements] = useState<BimElement[]>([]);
  const [summary, setSummary] = useState<SummaryData | null>(null);
  const [documents, setDocuments] = useState<DocumentInfo[]>([]);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [selectedKey, setSelectedKey] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<TabId>("viewer");
  const [notice, setNotice] = useState<Notice | null>(null);
  const [busy, setBusy] = useState(false);
  const [savingElement, setSavingElement] = useState(false);
  const [importMode, setImportMode] = useState<"replace" | "append">("replace");
  const [showGrid, setShowGrid] = useState(true);
  const [useOllama, setUseOllama] = useState(false);
  const [ollamaModel, setOllamaModel] = useState("llama3.2");
  const [question, setQuestion] = useState("");
  const [search, setSearch] = useState("");
  const [typeFilter, setTypeFilter] = useState("Alle");
  const [storeyFilter, setStoreyFilter] = useState("Alle");
  const chatEndRef = useRef<HTMLDivElement>(null);
  const modelFileInputRef = useRef<HTMLInputElement>(null);

  const refreshWorkspace = useCallback(async () => {
    const [nextModels, nextSummary, nextElements, nextDocuments, nextMessages] = await Promise.all([
      getModels(),
      getSummary(),
      getElements(),
      getDocuments(),
      getChat(),
    ]);
    setModels(nextModels);
    setSummary(nextSummary);
    setElements(nextElements);
    setDocuments(nextDocuments);
    setMessages(nextMessages);
    setSelectedKey((current) => current && nextElements.some((element) => element.key === current) ? current : null);
  }, []);

  useEffect(() => {
    refreshWorkspace().catch((error: unknown) => {
      setNotice({ kind: "error", message: error instanceof Error ? error.message : "API nicht erreichbar." });
    });
  }, [refreshWorkspace]);

  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }, [messages]);

  const selectedElement = useMemo(
    () => elements.find((element) => element.key === selectedKey) ?? null,
    [elements, selectedKey],
  );
  const modelRevision = models.map((model) => model.id).join(":");
  const availableTypes = useMemo(
    () => [...new Set(elements.map((element) => element.Type).filter(Boolean))].sort(),
    [elements],
  );
  const availableStoreys = useMemo(
    () => [...new Set(elements.map((element) => element.Storey).filter(Boolean))].sort(),
    [elements],
  );
  const filteredElements = useMemo(() => {
    const needle = search.trim().toLocaleLowerCase("de");
    return elements.filter((element) => (
      (typeFilter === "Alle" || element.Type === typeFilter)
      && (storeyFilter === "Alle" || element.Storey === storeyFilter)
      && (!needle || [
        element.Name,
        element.Type,
        element.GlobalId,
        element.SourceModel,
        element.Storey,
        element.Material,
      ].join(" ").toLocaleLowerCase("de").includes(needle))
    ));
  }, [elements, search, storeyFilter, typeFilter]);

  function reportError(error: unknown) {
    setNotice({
      kind: "error",
      message: error instanceof Error ? error.message : "Die Aktion ist fehlgeschlagen.",
    });
  }

  async function handleModelFiles(event: ChangeEvent<HTMLInputElement>) {
    const files = Array.from(event.currentTarget.files ?? []);
    event.currentTarget.value = "";
    if (!files.length) return;
    setBusy(true);
    setNotice(null);
    try {
      const report = await uploadModels(files, importMode);
      await refreshWorkspace();
      const geometryIssues = geometryWarnings(report.added);
      const details = [
        report.added.length ? `${report.added.length} IFC-Datei(en) eingelesen.` : "",
        report.duplicates.length ? `Duplikate übersprungen: ${report.duplicates.join(", ")}.` : "",
        ...geometryIssues,
        ...report.failures.map((failure) => `${failure.name}: ${failure.error}`),
      ].filter(Boolean);
      setNotice({
        kind: report.failures.length || geometryIssues.length ? "info" : "success",
        message: details.join(" ") || "Es wurden keine neuen Modelle geladen.",
      });
    } catch (error) {
      reportError(error);
    } finally {
      setBusy(false);
    }
  }

  async function handleDocuments(event: ChangeEvent<HTMLInputElement>) {
    const files = Array.from(event.currentTarget.files ?? []);
    event.currentTarget.value = "";
    if (!files.length) return;
    const modelFiles = files.filter((file) => /\.(ifc|ifczip|ifcxml)$/i.test(file.name));
    const documentFiles = files.filter((file) => !modelFiles.includes(file));
    const details: string[] = [];
    const failures: string[] = [];
    setBusy(true);
    setNotice(null);
    try {
      if (modelFiles.length) {
        try {
          const report = await uploadModels(modelFiles, "append");
          if (report.added.length) details.push(`${report.added.length} IFC-Modell(e) hinzugefügt.`);
          if (report.duplicates.length) details.push(`Duplikate übersprungen: ${report.duplicates.join(", ")}.`);
          failures.push(...geometryWarnings(report.added));
          failures.push(...report.failures.map((failure) => `${failure.name}: ${failure.error}`));
        } catch (error) {
          failures.push(error instanceof Error ? error.message : "IFC-Import fehlgeschlagen.");
        }
      }
      if (documentFiles.length) {
        try {
          const result = await uploadDocuments(documentFiles);
          if (result.added.length) details.push(`${result.added.length} Dokument(e) hinzugefügt.`);
          failures.push(...result.failures.map((failure) => `${failure.name}: ${failure.error}`));
        } catch (error) {
          failures.push(error instanceof Error ? error.message : "Dokument-Upload fehlgeschlagen.");
        }
      }
      try {
        await refreshWorkspace();
      } catch (error) {
        failures.push(error instanceof Error ? error.message : "Arbeitsbereich konnte nicht aktualisiert werden.");
      }
      setNotice({
        kind: failures.length ? "info" : "success",
        message: [...details, ...failures].join(" ") || "Keine neuen Dokumente oder Modelle hinzugefügt.",
      });
    } finally {
      setBusy(false);
    }
  }

  async function handleDemo() {
    setBusy(true);
    setNotice(null);
    try {
      const report = await loadDemo();
      await refreshWorkspace();
      const warnings = geometryWarnings(report.added);
      setNotice({
        kind: warnings.length ? "info" : "success",
        message: warnings.join(" ") || "Beispielmodell wurde geladen.",
      });
    } catch (error) {
      reportError(error);
    } finally {
      setBusy(false);
    }
  }

  async function toggleModel(model: ModelInfo) {
    const visible = !model.visible;
    setModels((current) => current.map((item) => item.id === model.id ? { ...item, visible } : item));
    try {
      await setModelVisibility(model.id, visible);
    } catch (error) {
      setModels((current) => current.map((item) => item.id === model.id ? { ...item, visible: model.visible } : item));
      reportError(error);
    }
  }

  async function handleRemoveModel(model: ModelInfo) {
    try {
      const nextModels = await removeModel(model.id);
      await refreshWorkspace();
      setModels(nextModels);
      setNotice({ kind: "success", message: `${model.name} wurde aus der Szene entfernt.` });
    } catch (error) {
      reportError(error);
    }
  }

  async function handleSaveElement(
    attributes: Record<string, string>,
    properties: Record<string, Record<string, string>>,
  ) {
    if (!selectedElement) return;
    setSavingElement(true);
    try {
      await editElement(selectedElement, attributes, properties);
      await refreshWorkspace();
      setNotice({ kind: "success", message: "Änderungen wurden im IFC-Modell übernommen." });
    } catch (error) {
      reportError(error);
    } finally {
      setSavingElement(false);
    }
  }

  async function handleQuestion(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const currentQuestion = question.trim();
    if (!currentQuestion) return;
    setBusy(true);
    setQuestion("");
    try {
      setMessages(await askQuestion(currentQuestion, useOllama, ollamaModel));
    } catch (error) {
      reportError(error);
    } finally {
      setBusy(false);
    }
  }

  async function handleClearChat() {
    try {
      await clearChat();
      setMessages([]);
    } catch (error) {
      reportError(error);
    }
  }

  async function handleExport(path: string, filename: string) {
    try {
      await download(path, filename);
    } catch (error) {
      reportError(error);
    }
  }

  function exportSelectedModel() {
    const modelId = selectedElement?.modelId ?? models[0]?.id;
    if (!modelId) return;
    const model = models.find((item) => item.id === modelId);
    void handleExport(
      `/api/models/${encodeURIComponent(modelId)}/export`,
      `${(model?.name ?? "modell").replace(/\.[^.]+$/, "")}_bearbeitet.ifc`,
    );
  }

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand-lockup">
          <div className="brand-mark"><Boxes size={23} /></div>
          <div><strong>BIM-LLM</strong><span>STUDIO · LOCAL</span></div>
        </div>

        <div className="workspace-label"><span>ARBEITSBEREICH</span><CircleHelp size={15} /></div>
        <div className="workspace-card">
          <div className="workspace-icon"><Layers3 size={17} /></div>
          <div className="workspace-copy"><strong>{summary?.filename ?? "IFC-Projekt"}</strong><span>{models.length} Modelle · lokal</span></div>
          <ChevronDown size={15} className="muted-icon" />
        </div>

        <div className="sidebar-section">
          <div className="sidebar-heading"><span>MODELLE LADEN</span><Upload size={14} /></div>
          <label className={`dropzone ${busy ? "dropzone-disabled" : ""}`}>
            <input
              ref={modelFileInputRef}
              type="file"
              accept=".ifc,.ifczip,.ifcxml"
              multiple
              disabled={busy}
              onChange={handleModelFiles}
            />
            {busy ? <LoaderCircle className="spin" size={21} /> : <Upload size={20} />}
            <strong>IFC-Dateien auswählen</strong>
            <span>IFC · IFCZIP · IFCXML · max. 200 MB</span>
          </label>
          <label className="select-label">
            Importmodus
            <select value={importMode} onChange={(event) => setImportMode(event.target.value as "replace" | "append")}>
              <option value="replace">Vorhandene ersetzen</option>
              <option value="append">Zu Modellen hinzufügen</option>
            </select>
          </label>
          {!models.length && (
            <button className="button button-secondary button-full demo-button" type="button" onClick={handleDemo} disabled={busy}>
              <Box size={16} /> Beispiel-IFC laden
            </button>
          )}
        </div>

        {models.length > 0 && (
          <div className="sidebar-section model-section">
            <div className="sidebar-heading"><span>MODELLE ({models.length})</span><button className="subtle-icon" type="button" title="Modell hinzufügen" onClick={() => modelFileInputRef.current?.click()}><Plus size={15} /></button></div>
            <div className="model-list">
              {models.map((model, index) => (
                <div className="model-row" key={model.id}>
                  <input
                    type="checkbox"
                    aria-label={`${model.name} sichtbar`}
                    checked={model.visible}
                    onChange={() => void toggleModel(model)}
                  />
                  <span className={`model-dot dot-${index % 5}`} />
                  <span className="model-name" title={model.name}>{model.name}</span>
                  <span className="model-count">{model.elementCount}</span>
                  <button
                    className="remove-model"
                    type="button"
                    title={`${model.name} entfernen`}
                    aria-label={`${model.name} entfernen`}
                    onClick={(event) => {
                      event.preventDefault();
                      event.stopPropagation();
                      void handleRemoveModel(model);
                    }}
                  >
                    <X size={12} />
                  </button>
                </div>
              ))}
            </div>
          </div>
        )}

        <div className="sidebar-section">
          <div className="sidebar-heading"><span>DOKUMENTE</span><FileText size={14} /></div>
          <label className="compact-upload">
            <input type="file" accept=".txt,.md,.csv,.pdf,.ifc,.ifczip,.ifcxml" multiple disabled={busy} onChange={handleDocuments} />
            <Plus size={15} /><span>Dokument oder IFC hinzufügen</span>
          </label>
          {documents.length > 0 && <span className="sidebar-hint">{documents.length} Dokument(e) geladen</span>}
        </div>

        <div className="sidebar-spacer" />
        <div className="local-ai-card">
          <div className="local-ai-title"><span className="status-light" /><strong>Lokale KI</strong><span className="optional-tag">OPTIONAL</span></div>
          <label className="toggle-row">
            <span>Ollama verwenden</span>
            <input type="checkbox" checked={useOllama} onChange={(event) => setUseOllama(event.target.checked)} />
          </label>
          {useOllama && <input className="ollama-input" value={ollamaModel} onChange={(event) => setOllamaModel(event.target.value)} aria-label="Ollama-Modell" />}
          <p>Ohne Ollama beantwortet die lokale BIM-Auswertung deine Fragen.</p>
        </div>
        <div className="sidebar-footer"><span>IFC2X3 · IFC4 · IFC4X3</span><span>v1.0</span></div>
      </aside>

      <main className="main-panel">
        <header className="topbar">
          <div className="topbar-context"><span className="breadcrumb">WORKSPACE</span><span className="breadcrumb-separator">/</span><strong>{summary?.filename ?? "BIM-LLM Studio"}</strong></div>
          <div className="topbar-actions">
            {models.length > 1 && (
              <button className="button button-quiet" type="button" onClick={() => void handleExport("/api/models/export.zip", "ifc_modelle_bearbeitet.zip")}>
                <Download size={15} /> IFC-ZIP
              </button>
            )}
            {models.length > 0 && (
              <button className="button button-quiet" type="button" onClick={() => void handleExport("/api/export/elements.csv", "bim_bauteile.csv")}>
                <FileSpreadsheet size={15} /> CSV
              </button>
            )}
            <div className="local-badge"><span className="status-light" /> LOKALE SITZUNG</div>
          </div>
        </header>

        <div className="page-content">
          <div className="page-heading">
            <div>
              <span className="eyebrow">BUILDING INFORMATION MODELING</span>
              <h1>Modell-Arbeitsplatz</h1>
              <p>IFC verstehen, Bauteile prüfen und Änderungen direkt am Modell vornehmen.</p>
            </div>
            <div className="schema-badge"><span className="schema-dot" />{summary?.schema ?? "IFC"}<span className="schema-separator" />{models.length || 0} MODELLE</div>
          </div>

          {notice && (
            <div className={`notice notice-${notice.kind}`} role="status">
              <span>{notice.message}</span>
              <button type="button" className="subtle-icon" onClick={() => setNotice(null)} aria-label="Meldung schließen"><X size={15} /></button>
            </div>
          )}

          <div className="metrics-grid">
            <MetricCard label="Bauteile" value={summary?.elementCount ?? 0} icon={Box} accent="metric-blue" />
            <MetricCard label="Geschosse" value={summary?.storeyCount ?? 0} icon={Layers3} accent="metric-violet" />
            <MetricCard label="Bauteiltypen" value={summary?.typeCount ?? 0} icon={Settings2} accent="metric-amber" />
            <MetricCard label="Dokumente" value={summary?.documentCount ?? 0} icon={FileText} accent="metric-green" />
          </div>

          <div className="tabs-bar" role="tablist" aria-label="Arbeitsbereiche">
            {tabs.map(({ id, label, icon: Icon }) => (
              <button
                className={`tab-button ${activeTab === id ? "tab-active" : ""}`}
                key={id}
                type="button"
                role="tab"
                aria-selected={activeTab === id}
                onClick={() => setActiveTab(id)}
              >
                <Icon size={16} /><span>{label}</span>
                {id === "elements" && elements.length > 0 && <span className="tab-count">{elements.length}</span>}
              </button>
            ))}
          </div>

          {!models.length ? (
            <section className="empty-workspace">
              <div className="empty-icon"><Box size={28} /></div>
              <span className="eyebrow">STARTEN</span>
              <h2>Dein BIM-Arbeitsplatz ist bereit.</h2>
              <p>Lade IFC-Dateien über die Seitenleiste oder starte mit dem enthaltenen Beispielmodell.</p>
              <button className="button button-primary" type="button" onClick={handleDemo} disabled={busy}>
                {busy ? <LoaderCircle className="spin" size={16} /> : <Box size={16} />} Beispiel-IFC laden
              </button>
            </section>
          ) : (
            <div className="tab-content">
              {activeTab === "viewer" && (
                <div className="viewer-layout">
                  <section className="viewer-card">
                    <div className="panel-heading">
                      <div><span className="eyebrow">MODELLANSICHT</span><h2>Koordinierte 3D-Szene</h2></div>
                      <div className="viewer-header-actions">
                        <label className="grid-toggle"><input type="checkbox" checked={showGrid} onChange={(event) => setShowGrid(event.target.checked)} /><Grid3X3 size={15} />Raster</label>
                        <button className="button button-quiet" type="button" onClick={exportSelectedModel}><Download size={15} />IFC exportieren</button>
                      </div>
                    </div>
                    <div className="viewer-canvas">
                      <IfcViewer
                        models={models}
                        selectedKey={selectedKey}
                        showGrid={showGrid}
                        revision={modelRevision}
                        onSelect={setSelectedKey}
                      />
                      <div className="viewer-caption"><span><span className="status-light" />{models.filter((model) => model.visible).length} sichtbare Modelle</span><span>Mausrad: Zoom · Ziehen: Orbit · Rechtsziehen: Pan</span></div>
                    </div>
                  </section>
                  <aside className="viewer-details">
                    {selectedElement ? (
                      <ElementDetails element={selectedElement} onSave={handleSaveElement} onExport={exportSelectedModel} saving={savingElement} />
                    ) : (
                      <section className="details-card selection-hint">
                        <div className="hint-icon"><Rotate3D size={19} /></div>
                        <span className="eyebrow">MODELLNAVIGATION</span>
                        <h3>Bauteil auswählen</h3>
                        <p>Klicke ein Bauteil im Modell an oder öffne den Bauteil-Explorer, um Attribute und Property Sets zu prüfen.</p>
                        <button className="text-link" type="button" onClick={() => setActiveTab("elements")}>Zum Bauteil-Explorer <ChevronDown size={14} /></button>
                      </section>
                    )}
                    {summary && <section className="details-card quick-summary"><span className="eyebrow">MODELLPROFIL</span><pre>{summary.summary}</pre></section>}
                  </aside>
                </div>
              )}

              {activeTab === "chat" && (
                <section className="chat-panel">
                  <div className="panel-heading">
                    <div><span className="eyebrow">MODELLASSISTENT</span><h2>Fragen zu deinem BIM</h2></div>
                    <button className="button button-quiet" type="button" onClick={() => void handleClearChat()} disabled={!messages.length}>Chat leeren</button>
                  </div>
                  <div className="chat-messages">
                    {!messages.length && (
                      <div className="chat-welcome">
                        <div className="hint-icon"><MessageSquare size={19} /></div>
                        <h3>Frag dein Modell.</h3>
                        <p>Die Antworten beruhen auf den tatsächlich ausgelesenen IFC-Daten.</p>
                        <div className="suggestion-list">
                          {["Wie viele Bauteile gibt es?", "Welche Materialien kommen vor?", "Fasse das Modell zusammen."].map((item) => (
                            <button key={item} type="button" onClick={() => setQuestion(item)}>{item}<ChevronDown size={14} /></button>
                          ))}
                        </div>
                      </div>
                    )}
                    {messages.map((message, index) => (
                      <div className={`chat-message message-${message.role}`} key={`${message.role}-${index}`}>
                        <span className="message-avatar">{message.role === "assistant" ? <Boxes size={15} /> : "DU"}</span>
                        <div><span className="message-role">{message.role === "assistant" ? "BIM-ASSISTENT" : "DU"}</span><p>{message.content}</p></div>
                      </div>
                    ))}
                    {busy && <div className="chat-loading"><LoaderCircle className="spin" size={16} /> Modell wird ausgewertet …</div>}
                    <div ref={chatEndRef} />
                  </div>
                  <form className="chat-composer" onSubmit={handleQuestion}>
                    <input value={question} onChange={(event) => setQuestion(event.target.value)} placeholder="Stelle eine Frage zu deinem Modell …" disabled={busy} />
                    <button className="button button-primary" type="submit" disabled={!question.trim() || busy}><Send size={16} />Senden</button>
                  </form>
                  <p className="chat-disclaimer">Lokale regelbasierte Auswertung{useOllama ? ` · Ollama (${ollamaModel}) aktiviert` : ""}</p>
                </section>
              )}

              {activeTab === "elements" && (
                <section className="explorer-card">
                  <div className="panel-heading">
                    <div><span className="eyebrow">IFC-DATEN</span><h2>Bauteil-Explorer</h2></div>
                    <div className="explorer-count">{filteredElements.length} / {elements.length} Bauteile</div>
                  </div>
                  <div className="filter-bar">
                    <label className="search-field"><Search size={16} /><input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Name, GlobalId, Material suchen" /></label>
                    <label className="filter-select"><span>Typ</span><select value={typeFilter} onChange={(event) => setTypeFilter(event.target.value)}><option>Alle</option>{availableTypes.map((type) => <option key={type}>{type}</option>)}</select></label>
                    <label className="filter-select"><span>Geschoss</span><select value={storeyFilter} onChange={(event) => setStoreyFilter(event.target.value)}><option>Alle</option>{availableStoreys.map((storey) => <option key={storey}>{storey}</option>)}</select></label>
                  </div>
                  <div className="table-wrap">
                    <table>
                      <thead><tr><th>Bauteil</th><th>Typ</th><th>Geschoss</th><th>Material</th><th>Modell</th><th /></tr></thead>
                      <tbody>
                        {filteredElements.map((element) => (
                          <tr className={selectedKey === element.key ? "row-selected" : ""} key={element.key} onClick={() => setSelectedKey(element.key)}>
                            <td><strong>{element.Name || "Ohne Namen"}</strong><small>{element.GlobalId || "Keine GlobalId"}</small></td>
                            <td><span className="type-pill">{element.Type}</span></td>
                            <td>{element.Storey || "—"}</td>
                            <td>{element.Material || "—"}</td>
                            <td className="source-cell">{element.SourceModel}</td>
                            <td><ChevronDown className="row-arrow" size={15} /></td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                    {!filteredElements.length && <div className="table-empty">Keine Bauteile entsprechen dem Filter.</div>}
                  </div>
                  {selectedElement && <div className="explorer-details"><ElementDetails element={selectedElement} onSave={handleSaveElement} onExport={exportSelectedModel} saving={savingElement} /></div>}
                </section>
              )}

              {activeTab === "summary" && summary && (
                <div className="summary-layout">
                  <section className="summary-text-card">
                    <span className="eyebrow">AUTOMATISCHE MODELLZUSAMMENFASSUNG</span>
                    <h2>{summary.filename}</h2>
                    <pre>{summary.summary}</pre>
                    <div className="summary-actions">
                      <button className="button button-secondary" type="button" onClick={() => void handleExport("/api/export/elements.csv", "bim_bauteile.csv")}><FileSpreadsheet size={15} />Bauteilliste als CSV</button>
                      {models.length > 1 && <button className="button button-secondary" type="button" onClick={() => void handleExport("/api/models/export.zip", "ifc_modelle_bearbeitet.zip")}><Download size={15} />Modelle als ZIP</button>}
                    </div>
                  </section>
                  <div className="distribution-grid">
                    <Distribution title="Bauteiltypen" rows={summary.typeCounts} color="#70a9e8" />
                    <Distribution title="Geschosse" rows={summary.storeyCounts} color="#a78bfa" />
                    <Distribution title="Materialien" rows={summary.materialCounts} color="#69c6a3" />
                  </div>
                </div>
              )}

              {activeTab === "documents" && (
                <section className="documents-panel">
                  <div className="panel-heading"><div><span className="eyebrow">REFERENZEN</span><h2>Dokumente & Projekthinweise</h2></div></div>
                  {!documents.length ? (
                    <div className="document-empty"><FileText size={26} /><h3>Noch keine Dokumente geladen</h3><p>Füge PDF-, TXT-, Markdown- oder CSV-Dateien als Dokumente hinzu. IFC-Dateien werden als zusätzliche 3D-Modelle importiert.</p></div>
                  ) : documents.map((document) => (
                    <article className="document-card" key={document.name}>
                      <div className="document-icon"><FileText size={18} /></div>
                      <div><strong>{document.name}</strong><pre>{document.preview || "Kein lesbarer Text gefunden."}</pre></div>
                    </article>
                  ))}
                  <div className="limitations-card">
                    <div className="subsection-heading"><h3>Hinweise zum Modell</h3><CircleHelp size={16} /></div>
                    <p>Die Modelle werden anhand ihrer IFC-Weltkoordinaten überlagert. Materialdarstellung nutzt IFC-Oberflächenfarben und semantische Fallbacks; externe Texturen werden nicht geladen.</p>
                    <p>Eigenschaften und direkt zugeordnete Property Sets lassen sich bearbeiten. Die 3D-Geometrie selbst wird nicht verändert. Ergebnisse ersetzen keine fachliche Prüfung.</p>
                  </div>
                </section>
              )}
            </div>
          )}

          <footer className="page-footer"><span>BIM-LLM STUDIO</span><span>Lokale IFC-Auswertung · Keine Datei wird an einen Cloud-Dienst übertragen</span></footer>
        </div>
      </main>
    </div>
  );
}
