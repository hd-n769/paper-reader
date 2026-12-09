import type { Block, ChatMsg, Paper, PaperDetail, Quote, Settings } from "./types";

async function j<T>(url: string, init?: RequestInit): Promise<T> {
  const r = await fetch(url, init);
  if (!r.ok) {
    let message = r.statusText;
    try {
      const data = await r.json();
      message = data.detail || message;
    } catch {
      /* ignore */
    }
    throw new Error(message || `HTTP ${r.status}`);
  }
  return r.json() as Promise<T>;
}

export const api = {
  papers: () => j<{ papers: Paper[] }>("/api/papers"),

  paper: (id: string) => j<PaperDetail>(`/api/papers/${encodeURIComponent(id)}`),

  settings: () => j<Settings>("/api/settings"),

  saveSettings: (patch: Partial<Settings> & { api_key?: string; clear_key?: boolean }) =>
    j<Settings>("/api/settings", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(patch),
    }),

  testSettings: () => j<{ ok: boolean }>("/api/settings/test", { method: "POST" }),

  translate: (paperId: string, blocks: Block[]) =>
    j<{ translations: Record<string, string> }>("/api/translate", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ paper_id: paperId, blocks: blocks.map(({ id, kind, text }) => ({ id, kind, text })) }),
    }),

  ingest: (target: string) =>
    j<{ paper_id: string }>("/api/ingest", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ target }),
    }),

  upload: async (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return j<{ paper_id: string }>("/api/upload", { method: "POST", body: fd });
  },

  status: (paperId: string, status: string, read_at?: string) =>
    j<{ status: string }>(`/api/papers/${encodeURIComponent(paperId)}/status`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ status, read_at }),
    }),

  reparse: (paperId: string, engine = "pymupdf") =>
    j<{ parse: any }>(`/api/papers/${encodeURIComponent(paperId)}/reparse?engine=${engine}`, { method: "POST" }),

  locate: (target: string, query: string) =>
    j<{ text: string | null }>("/api/locate", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ target, query }),
    }),
};

export async function streamChat(
  paperId: string,
  messages: ChatMsg[],
  quotes: Quote[],
  handlers: { onDelta: (text: string) => void; onError: (message: string) => void; signal?: AbortSignal },
  mode?: "chat" | "quiz",
  context?: "paper" | "quote",
): Promise<void> {
  const r = await fetch("/api/chat", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({
      paper_id: paperId,
      messages,
      quotes,
      scope: quotes.length ? "quotes" : "paper",
      mode: mode || "chat",
      context: context || "paper",
    }),
    signal: handlers.signal,
  });
  if (!r.ok || !r.body) {
    let message = "请求失败";
    try {
      message = (await r.json()).detail || message;
    } catch {
      /* ignore */
    }
    handlers.onError(message);
    return;
  }
  const reader = r.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let sawDone = false;
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const parts = buffer.split("\n\n");
    buffer = parts.pop() || "";
    for (const part of parts) {
      const line = part.split("\n").find((l) => l.startsWith("data:"));
      if (!line) continue;
      const payload = line.slice(5).trim();
      if (!payload) continue;
      try {
        const obj = JSON.parse(payload);
        if (obj.delta) handlers.onDelta(obj.delta);
        if (obj.error) handlers.onError(obj.error);
        if (obj.done) sawDone = true;
      } catch {
        /* ignore malformed keepalive */
      }
    }
  }
  // 流断了但没收到 done（连接被掐断/网关超时）：标记为失败，让「重试」可用
  if (!sawDone) handlers.onError("连接中断，回答可能不完整。");
}

export function assetUrl(paperId: string, src?: string): string {
  if (!src) return "";
  if (/^(https?:|data:|blob:)/.test(src)) return src;
  const clean = src.replace(/^\.\//, "");
  return `/api/papers/${encodeURIComponent(paperId)}/assets/${clean}`;
}
