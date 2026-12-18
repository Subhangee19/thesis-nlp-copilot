import type { QueryResponse } from "../lib/api";
import { computeBadges, type BadgeTone } from "../lib/badges";
import { Markdown } from "./Markdown";
import { TransparencyPanel } from "./TransparencyPanel";

export type Message =
  | { id: number; role: "user"; text: string }
  | { id: number; role: "assistant"; response: QueryResponse }
  | { id: number; role: "error"; text: string; question: string };

const TONE: Record<BadgeTone, string> = {
  ok: "border-emerald-300 bg-emerald-50 text-emerald-900",
  info: "border-slate-300 bg-slate-100 text-slate-800",
  warn: "border-amber-400 bg-amber-50 text-amber-950",
};

interface Props {
  message: Message;
  onRetry?: (question: string) => void;
}

function AssistantAvatar() {
  return (
    <span className="mt-1 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-teal-700" aria-hidden="true">
      <svg viewBox="0 0 32 32" className="h-5 w-5">
        <rect x="7" y="17" width="4" height="8" rx="1" fill="#ffffff" />
        <rect x="14" y="11" width="4" height="14" rx="1" fill="#ffffff" />
        <rect x="21" y="7" width="4" height="18" rx="1" fill="#99f6e4" />
      </svg>
    </span>
  );
}

export function ChatMessage({ message, onRetry }: Props) {
  if (message.role === "user") {
    return (
      <li className="flex justify-end">
        <div className="max-w-[75%] rounded-2xl rounded-br-md bg-teal-700 px-4 py-2.5 text-white shadow-sm">
          <span className="sr-only">You asked: </span>
          <p className="whitespace-pre-wrap">{message.text}</p>
        </div>
      </li>
    );
  }

  if (message.role === "error") {
    return (
      <li className="flex gap-3">
        <AssistantAvatar />
        <div role="alert" className="max-w-[85%] rounded-xl border border-red-300 bg-red-50 px-4 py-3 text-red-900">
          <p className="font-semibold">The question could not be answered.</p>
          <p className="mt-1 text-sm">{message.text}</p>
          {onRetry && (
            <button
              type="button"
              onClick={() => onRetry(message.question)}
              className="mt-2 rounded-md border border-red-400 bg-white px-3 py-1 text-sm font-medium text-red-900 hover:bg-red-100 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-red-800"
            >
              Retry
            </button>
          )}
        </div>
      </li>
    );
  }

  const r = message.response;
  const badges = computeBadges(r);
  const tools = r.tool_calls?.length ?? 0;
  return (
    <li className="flex gap-3">
      <AssistantAvatar />
      <article className="min-w-0 flex-1 rounded-xl border border-slate-200 bg-white px-5 py-4 text-slate-900 shadow-sm">
        <span className="sr-only">Assistant answer: </span>
        {badges.length > 0 && (
          <ul className="mb-3 flex flex-wrap gap-1.5" aria-label="Answer properties">
            {badges.map((b) => (
              <li key={b.label} title={b.title} className={`rounded-full border px-2 py-0.5 text-xs font-semibold ${TONE[b.tone]}`}>
                {b.label}
              </li>
            ))}
          </ul>
        )}
        <div className="leading-relaxed">
          <Markdown text={r.answer} />
        </div>
        <p className="mt-3 text-xs text-slate-600">
          {tools} {tools === 1 ? "tool" : "tools"} · {(r.latency_ms / 1000).toFixed(1)} s · {r.model}
        </p>
        <TransparencyPanel response={r} />
      </article>
    </li>
  );
}
