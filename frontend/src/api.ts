import type {
  BimElement,
  ChatMessage,
  DocumentInfo,
  ModelGeometry,
  ModelInfo,
  SummaryData,
  UploadReport,
} from "./types";

const SESSION_STORAGE_KEY = "bim-llm-studio-session";

function getSessionId(): string {
  const existing = window.localStorage.getItem(SESSION_STORAGE_KEY);
  if (existing) return existing;
  const sessionId =
    typeof crypto.randomUUID === "function"
      ? crypto.randomUUID()
      : `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`;
  window.localStorage.setItem(SESSION_STORAGE_KEY, sessionId);
  return sessionId;
}

const sessionId = getSessionId();

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set("X-Session-ID", sessionId);
  if (init.body && !(init.body instanceof FormData)) {
    headers.set("Content-Type", "application/json");
  }

  const response = await fetch(path, { ...init, headers });
  if (!response.ok) {
    let message = `Serverfehler (${response.status})`;
    try {
      const body = (await response.json()) as { detail?: string };
      if (body.detail) message = body.detail;
    } catch {
      message = response.statusText || message;
    }
    throw new Error(message);
  }
  return (await response.json()) as T;
}

export async function download(path: string, filename: string): Promise<void> {
  const response = await fetch(path, { headers: { "X-Session-ID": sessionId } });
  if (!response.ok) {
    let message = `Download fehlgeschlagen (${response.status})`;
    try {
      const body = (await response.json()) as { detail?: string };
      if (body.detail) message = body.detail;
    } catch {
      message = response.statusText || message;
    }
    throw new Error(message);
  }
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.append(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
}

export async function getModels(): Promise<ModelInfo[]> {
  const result = await request<{ models: ModelInfo[] }>("/api/models");
  return result.models;
}

export async function getSummary(): Promise<SummaryData> {
  return request<SummaryData>("/api/summary");
}

export async function getElements(): Promise<BimElement[]> {
  const result = await request<{ items: BimElement[] }>("/api/elements?limit=10000");
  return result.items;
}

export async function getGeometry(modelId: string): Promise<ModelGeometry> {
  return request<ModelGeometry>(`/api/models/${encodeURIComponent(modelId)}/geometry`);
}

export async function uploadModels(files: File[], mode: "replace" | "append"): Promise<UploadReport> {
  const form = new FormData();
  form.set("mode", mode);
  files.forEach((file) => form.append("files", file));
  return request<UploadReport>("/api/models", { method: "POST", body: form });
}

export async function loadDemo(): Promise<UploadReport> {
  return request<UploadReport>("/api/models/demo", { method: "POST" });
}

export async function setModelVisibility(modelId: string, visible: boolean): Promise<ModelInfo> {
  return request<ModelInfo>(`/api/models/${encodeURIComponent(modelId)}/visibility`, {
    method: "PATCH",
    body: JSON.stringify({ visible }),
  });
}

export async function removeModel(modelId: string): Promise<ModelInfo[]> {
  const result = await request<{ models: ModelInfo[] }>(`/api/models/${encodeURIComponent(modelId)}`, {
    method: "DELETE",
  });
  return result.models;
}

export async function uploadDocuments(files: File[]): Promise<{
  documents: Array<{ name: string }>;
  added: Array<{ name: string }>;
  failures: Array<{ name: string; error: string }>;
}> {
  const form = new FormData();
  files.forEach((file) => form.append("files", file));
  return request("/api/documents", { method: "POST", body: form });
}

export async function getDocuments(): Promise<DocumentInfo[]> {
  const result = await request<{ documents: DocumentInfo[] }>("/api/documents");
  return result.documents;
}

export async function getChat(): Promise<ChatMessage[]> {
  const result = await request<{ messages: ChatMessage[] }>("/api/chat");
  return result.messages;
}

export async function askQuestion(
  question: string,
  useOllama: boolean,
  ollamaModel: string,
): Promise<ChatMessage[]> {
  const result = await request<{ messages: ChatMessage[] }>("/api/chat", {
    method: "POST",
    body: JSON.stringify({
      question,
      use_ollama: useOllama,
      ollama_model: ollamaModel,
    }),
  });
  return result.messages;
}

export async function clearChat(): Promise<void> {
  await request("/api/chat", { method: "DELETE" });
}

export async function editElement(
  element: BimElement,
  attributes: Record<string, string>,
  properties: Record<string, Record<string, string>>,
): Promise<BimElement> {
  return request<BimElement>(
    `/api/models/${encodeURIComponent(element.modelId)}/elements/${element.elementId}`,
    {
      method: "PATCH",
      body: JSON.stringify({ attributes, properties }),
    },
  );
}
