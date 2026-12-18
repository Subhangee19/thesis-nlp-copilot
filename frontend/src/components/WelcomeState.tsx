import { exampleById, TILES } from "../lib/examples";

interface Props {
  onPick: (question: string) => void;
  disabled: boolean;
}

const ICONS: Record<string, string> = {
  Invoices: "M7 3h7l5 5v13H7z M14 3v5h5 M10 12h6 M10 16h6",
  Employees: "M9 11a3 3 0 1 0 0-6 3 3 0 0 0 0 6z M3 20c0-3.3 2.7-6 6-6s6 2.7 6 6 M17 11a2.5 2.5 0 1 0 0-5 M21 20c0-2.6-1.7-4.8-4-5.6",
  Procurement: "M4 20V10 M10 20V4 M16 20v-7 M22 20H2",
  "Data protection built in": "M12 3l8 3v6c0 4.4-3.4 8.3-8 9-4.6-.7-8-4.6-8-9V6z M9 12l2 2 4-4",
};

export function WelcomeState({ onPick, disabled }: Props) {
  return (
    <section aria-labelledby="welcome-heading" className="mx-auto w-full max-w-3xl py-6 lg:py-10">
      <h2 id="welcome-heading" className="text-2xl font-semibold tracking-tight text-slate-950 lg:text-3xl">
        Ask your SAP finance data in plain language
      </h2>
      <p className="mt-2 max-w-2xl text-base text-slate-600">
        Type a question in English or German: the assistant looks up invoices, employees and procurement costs in SAP-like
        demo data and shows exactly which data it used.
      </p>
      <ul className="mt-6 grid gap-3 sm:grid-cols-2">
        {TILES.map((t) => {
          const ex = exampleById(t.exampleId);
          return (
            <li key={t.title}>
              <button
                type="button"
                disabled={disabled}
                onClick={() => onPick(ex.question)}
                className="group flex h-full w-full flex-col rounded-xl border border-slate-200 bg-white p-4 text-left shadow-sm transition hover:border-teal-600 hover:shadow-md focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-700 disabled:cursor-not-allowed disabled:opacity-60 disabled:hover:border-slate-200 disabled:hover:shadow-sm"
              >
                <span className="flex items-center gap-2.5">
                  <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-teal-50 text-teal-700" aria-hidden="true">
                    <svg viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                      <path d={ICONS[t.title]} />
                    </svg>
                  </span>
                  <span className="font-semibold text-slate-950">{t.title}</span>
                </span>
                <span className="mt-2 text-sm text-slate-600">{t.description}</span>
                <span className="mt-3 text-sm font-medium text-teal-800">
                  <span className="sr-only">Ask: </span>“{ex.question}”
                </span>
              </button>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
