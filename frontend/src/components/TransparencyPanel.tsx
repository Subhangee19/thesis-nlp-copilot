import type { ReactNode } from "react";
import { parseArguments, type QueryResponse } from "../lib/api";
import { summarizeResult } from "../lib/results";

const RESULT_LIMIT = 4000;

function pretty(value: unknown): string {
  return typeof value === "string" ? value : JSON.stringify(value, null, 2);
}

export function ms(v: number | null | undefined): string {
  if (v == null) return "—";
  return v === 0 ? "< 1 ms" : `${v.toLocaleString("en-US")} ms`;
}

type StepTone = "done" | "warn" | "muted";

const DOT: Record<StepTone, string> = {
  done: "bg-teal-700 text-white",
  warn: "bg-amber-500 text-slate-950",
  muted: "bg-slate-300 text-slate-800",
};

function Step({ n, title, tone = "done", last = false, children }: { n: number; title: string; tone?: StepTone; last?: boolean; children: ReactNode }) {
  return (
    <li className="relative flex gap-3 pb-4 last:pb-0">
      {!last && <span className="absolute top-7 bottom-0 left-3 w-px bg-slate-300" aria-hidden="true" />}
      <span className={`z-[1] flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs font-semibold ${DOT[tone]}`} aria-hidden="true">
        {n}
      </span>
      <div className="min-w-0 flex-1">
        <h3 className="text-sm font-semibold text-slate-900">
          <span className="sr-only">Step {n}: </span>
          {title}
        </h3>
        <div className="mt-1 text-sm text-slate-700">{children}</div>
      </div>
    </li>
  );
}

const DL = "grid grid-cols-[max-content_1fr] gap-x-4 gap-y-0.5";

export function TransparencyPanel({ response }: { response: QueryResponse }) {
  const calls = response.tool_calls ?? [];
  const llm = response.llm_calls ?? [];
  const g = response.grounding ?? {};
  const warnings = response.grounding_warnings ?? [];
  const summaries = calls.map((c) => summarizeResult(c.result));
  const groundTone: StepTone = warnings.length ? "warn" : g.checked ? "done" : "muted";
  const groundText = warnings.length
    ? `Warnings: unsupported numbers ${warnings.join(", ")}`
    : g.checked
      ? "Passed: every number in the answer was found in a tool result."
      : "Not checked.";

  return (
    <details className="mt-4 rounded-lg border border-slate-200 bg-slate-50">
      <summary className="cursor-pointer select-none rounded-lg px-3 py-2 text-sm font-medium text-slate-800 hover:bg-slate-100 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-700">
        How was this answered?
      </summary>
      <ol aria-label="Answer steps" className="border-t border-slate-200 px-3 py-4">
        <Step n={1} title="Question">
          <p className="italic">“{response.question}”</p>
        </Step>

        <Step n={2} title={`Tool${calls.length === 1 ? "" : "s"} called (${calls.length})`} tone={calls.length ? "done" : "muted"}>
          {calls.length === 0 ? (
            <p className="text-slate-600">No tool was called, so no SAP data was read.</p>
          ) : (
            <ul className="space-y-2">
              {calls.map((c, i) => (
                <li key={i} className="rounded-md border border-slate-200 bg-white p-2">
                  <div className="flex flex-wrap items-baseline justify-between gap-2">
                    <code className="font-mono font-semibold text-teal-900">{c.tool}</code>
                    <span className="text-xs text-slate-600">{ms(c.latency_ms)}</span>
                  </div>
                  <pre className="mt-1 overflow-x-auto whitespace-pre-wrap break-words font-mono text-xs text-slate-800">
                    {pretty(parseArguments(c.arguments))}
                  </pre>
                </li>
              ))}
            </ul>
          )}
        </Step>

        <Step n={3} title="Data returned" tone={calls.length === 0 ? "muted" : summaries.some((s) => s.error || s.truncated) ? "warn" : "done"}>
          {calls.length === 0 ? (
            <p className="text-slate-600">—</p>
          ) : (
            <ul className="space-y-2">
              {calls.map((c, i) => {
                const result = pretty(c.result);
                const cut = result.length > RESULT_LIMIT;
                return (
                  <li key={i}>
                    <p>
                      <code className="font-mono text-xs text-slate-600">{c.tool}</code>:{" "}
                      <span className="font-medium text-slate-900">{summaries[i].text}</span>
                    </p>
                    <details className="mt-1">
                      <summary className="cursor-pointer text-xs font-medium text-teal-800 focus-visible:outline-2 focus-visible:outline-teal-700">
                        Show data preview
                      </summary>
                      <pre className="mt-1 max-h-64 overflow-auto whitespace-pre-wrap break-words rounded-md border border-slate-200 bg-white p-2 font-mono text-xs text-slate-800">
                        {cut ? `${result.slice(0, RESULT_LIMIT)}\n… (${result.length.toLocaleString("en-US")} characters, truncated)` : result}
                      </pre>
                    </details>
                  </li>
                );
              })}
            </ul>
          )}
        </Step>

        <Step n={4} title="Grounding check" tone={groundTone}>
          <p className="font-medium text-slate-900">{groundText}</p>
          <dl className={`mt-1 ${DL}`}>
            <dt className="text-slate-600">Mode</dt>
            <dd>{g.mode ?? "—"}</dd>
            <dt className="text-slate-600">Repair used</dt>
            <dd>{response.repair_used ? "yes (one repair call)" : "no"}</dd>
          </dl>
          <p className="mt-1 text-xs text-slate-600">
            The check compares numbers in the answer with tool results. It is the app's own check, not a verification of truth.
          </p>
        </Step>

        <Step n={5} title="Answer" last>
          <dl className={DL}>
            <dt className="text-slate-600">Total latency</dt>
            <dd>{ms(response.latency_ms)}</dd>
            <dt className="text-slate-600">Model</dt>
            <dd className="font-mono break-all">{response.model}</dd>
            <dt className="text-slate-600">LLM calls</dt>
            <dd>{llm.length === 0 ? "—" : llm.map((c) => `${c.purpose} (${ms(c.latency_ms)})`).join(" → ")}</dd>
            <dt className="text-slate-600">Tokens</dt>
            <dd>{response.usage ? response.usage.total_tokens.toLocaleString("en-US") : "not reported"}</dd>
            <dt className="text-slate-600">App version</dt>
            <dd>{response.app_version ?? "—"}</dd>
          </dl>
        </Step>
      </ol>
    </details>
  );
}
