/** Typed client for the backend, always through the /api proxy (no CORS, no backend URL in the browser). */
import { safeDataset, type SafeDataset } from "./dataset";

export interface ToolCallTrace {
  tool: string;
  /** JSON-encoded arguments, as sent by the model. */
  arguments: string;
  result: unknown;
  latency_ms?: number | null;
}

export interface TokenUsage {
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
}

export interface LLMCall {
  call: number;
  purpose: string;
  latency_ms: number;
  usage?: TokenUsage | null;
  tool_calls: number;
  finish_reason?: string | null;
}

export interface Grounding {
  mode?: string;
  checked?: boolean;
  ungrounded_initial?: string[];
  ungrounded_final?: string[];
}

export interface QueryResponse {
  question: string;
  answer: string;
  tool_calls: ToolCallTrace[];
  model: string;
  latency_ms: number;
  usage?: TokenUsage | null;
  rounds?: number;
  llm_calls?: LLMCall[];
  grounding_warnings?: string[];
  repair_used?: boolean;
  grounding?: Grounding;
  app_version?: string | null;
}

export type QueryResult = { ok: true; data: QueryResponse } | { ok: false; error: string };

export const QUERY_TIMEOUT_MS = 180_000;

export const OFFLINE_MESSAGE =
  "The backend is not reachable. Start it on port 8001 (python serve.py --data data/sap_data_v2.json --port 8001) and try again.";

export async function fetchHealth(): Promise<boolean> {
  try {
    const r = await fetch("/api/health", { cache: "no-store" });
    if (!r.ok) return false;
    const body = (await r.json()) as { status?: string };
    return body.status === "ok";
  } catch {
    return false;
  }
}

export async function fetchDataset(): Promise<SafeDataset | null> {
  try {
    const r = await fetch("/api/dataset", { cache: "no-store" });
    return r.ok ? safeDataset(await r.json()) : null;
  } catch {
    return null;
  }
}

function errorDetail(status: number, body: unknown): string {
  if (status === 422) return "The question is empty or not valid.";
  const detail = (body as { detail?: unknown } | null)?.detail;
  if (typeof detail === "string" && detail.trim()) return detail;
  if (status === 502 || status === 503) return OFFLINE_MESSAGE;
  return `The request failed (HTTP ${status}).`;
}

export async function postQuery(question: string, timeoutMs = QUERY_TIMEOUT_MS): Promise<QueryResult> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const r = await fetch("/api/query", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question }),
      signal: controller.signal,
    });
    let body: unknown = null;
    try {
      body = await r.json();
    } catch {
      body = null;
    }
    if (!r.ok) return { ok: false, error: errorDetail(r.status, body) };
    return { ok: true, data: body as QueryResponse };
  } catch (e) {
    if ((e as Error).name === "AbortError") {
      return { ok: false, error: `No answer within ${Math.round(timeoutMs / 1000)} s. Please try again.` };
    }
    return { ok: false, error: OFFLINE_MESSAGE };
  } finally {
    clearTimeout(timer);
  }
}

/** Parse the JSON-encoded tool arguments; fall back to the raw string. */
export function parseArguments(raw: string): unknown {
  try {
    return JSON.parse(raw);
  } catch {
    return raw;
  }
}
