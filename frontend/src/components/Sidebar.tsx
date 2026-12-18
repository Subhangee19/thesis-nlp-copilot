import type { SafeDataset } from "../lib/dataset";
import { EXAMPLES } from "../lib/examples";
import { StatusCard, type HealthState } from "./StatusCard";
import { Wordmark } from "./Wordmark";

interface Props {
  health: HealthState;
  model: string | null;
  dataset: SafeDataset | null;
  onPick: (question: string) => void;
  disabled: boolean;
}

export function Sidebar({ health, model, dataset, onPick, disabled }: Props) {
  return (
    <aside
      aria-label="Status and examples"
      className="flex flex-col gap-4 border-b border-slate-200 bg-slate-100/70 px-4 py-4 lg:h-screen lg:overflow-y-auto lg:border-r lg:border-b-0"
    >
      <Wordmark />
      <StatusCard health={health} model={model} dataset={dataset} />
      <nav aria-labelledby="examples-heading">
        <h2 id="examples-heading" className="text-xs font-semibold uppercase tracking-wide text-slate-600">
          Example questions
        </h2>
        <ul className="mt-2 space-y-2">
          {EXAMPLES.map((ex) => (
            <li key={ex.id}>
              <h3 className="mb-0.5 text-[11px] font-semibold uppercase tracking-wide text-teal-800">{ex.label}</h3>
              <button
                type="button"
                disabled={disabled}
                onClick={() => onPick(ex.question)}
                aria-label={`${ex.label}: ${ex.question}`}
                className="w-full rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-left text-[13px] leading-snug text-slate-800 shadow-sm transition hover:border-teal-600 hover:bg-teal-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-700 disabled:cursor-not-allowed disabled:opacity-60 disabled:hover:border-slate-200 disabled:hover:bg-white"
              >
                {ex.question}
              </button>
            </li>
          ))}
        </ul>
      </nav>
    </aside>
  );
}
