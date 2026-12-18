import type { SafeDataset } from "../lib/dataset";
import { NAME_DISCLAIMER } from "../lib/brand";

export type HealthState = "checking" | "online" | "offline";

interface Props {
  health: HealthState;
  model: string | null;
  dataset: SafeDataset | null;
}

const HEALTH_TEXT: Record<HealthState, string> = {
  checking: "Checking backend…",
  online: "Backend online",
  offline: "Backend offline",
};

const HEALTH_DOT: Record<HealthState, string> = {
  checking: "bg-slate-400",
  online: "bg-emerald-600",
  offline: "bg-red-600",
};

export function StatusCard({ health, model, dataset }: Props) {
  return (
    <section aria-label="System status" className="rounded-xl border border-slate-200 bg-white px-4 py-3 shadow-sm">
      <p className="flex items-center gap-2 text-sm" role="status" aria-live="polite">
        <span className={`h-2.5 w-2.5 rounded-full ${HEALTH_DOT[health]}`} aria-hidden="true" />
        <span className="font-medium text-slate-900">{HEALTH_TEXT[health]}</span>
      </p>
      <dl className="mt-2 grid grid-cols-[max-content_minmax(0,1fr)] items-baseline gap-x-3 gap-y-1 text-sm">
        <dt className="text-xs font-medium uppercase tracking-wide text-slate-500">Model</dt>
          <dd className="truncate font-mono text-[13px] text-slate-900" title="Last model name reported by the provider">
            {model ?? "—"}
          </dd>
        <dt className="text-xs font-medium uppercase tracking-wide text-slate-500">Dataset</dt>
          {dataset ? (
            <dd className="truncate font-mono text-[13px] text-slate-900" title={`sha256 ${dataset.sha256}`}>
              {dataset.dataset} · {dataset.sha256.slice(0, 12)}…
            </dd>
          ) : (
            <dd className="font-mono text-[13px] text-slate-900">—</dd>
          )}
      </dl>
      <p
        title={NAME_DISCLAIMER}
        className="mt-2.5 inline-block cursor-help rounded-full border border-amber-300 bg-amber-50 px-2.5 py-0.5 text-[11px] font-semibold whitespace-nowrap text-amber-900"
      >
        Synthetic demo data – no real company data
      </p>
    </section>
  );
}
