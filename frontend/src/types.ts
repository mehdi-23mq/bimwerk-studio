export interface ModelInfo {
  id: string;
  name: string;
  schema: string;
  elementCount: number;
  geometryCount: number;
  geometryError: string | null;
  visible: boolean;
}

export interface BimElement {
  key: string;
  modelId: string;
  elementId: number;
  editableAttributes: string[];
  SourceModel: string;
  GlobalId: string;
  Name: string;
  Type: string;
  Description: string;
  ObjectType: string;
  Tag: string;
  PredefinedType: string;
  Storey: string;
  Material: string;
  HasGeometry: boolean;
  Properties: Record<string, string>;
  Psets: Record<string, Record<string, string | number | boolean>>;
}

export interface GeometryElementLabel {
  name: string;
  type: string;
  globalId: string;
}

export interface ModelGeometry {
  modelId: string;
  name: string;
  vertices: number[];
  indices: number[];
  faceColors: string[];
  faceElementIds: number[];
  elements: Record<string, GeometryElementLabel>;
}

export interface SummaryData {
  schema: string;
  filename: string;
  modelCount: number;
  elementCount: number;
  storeyCount: number;
  typeCount: number;
  documentCount: number;
  typeCounts: Record<string, number>;
  storeyCounts: Record<string, number>;
  materialCounts: Record<string, number>;
  summary: string;
}

export interface DocumentInfo {
  name: string;
  preview: string;
}

export interface ChatMessage {
  role: "user" | "assistant";
  content: string;
}

export interface UploadReport {
  models: ModelInfo[];
  added: ModelInfo[];
  failures: Array<{ name: string; error: string }>;
  duplicates: string[];
}
