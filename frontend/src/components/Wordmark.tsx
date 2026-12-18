import { NAME_DISCLAIMER, PRODUCT_NAME } from "../lib/brand";

/** Text wordmark with an inline SVG icon (no external assets). */
export function Wordmark() {
  return (
    <div className="flex items-start gap-3">
      <svg viewBox="0 0 32 32" className="mt-0.5 h-9 w-9 shrink-0" aria-hidden="true" focusable="false">
        <rect width="32" height="32" rx="8" fill="#0f766e" />
        <rect x="8" y="17" width="4" height="7" rx="1" fill="#ffffff" />
        <rect x="14" y="12" width="4" height="12" rx="1" fill="#ffffff" />
        <rect x="20" y="8" width="4" height="16" rx="1" fill="#99f6e4" />
      </svg>
      <div>
        <h1 className="text-lg leading-tight font-semibold tracking-tight text-slate-950">{PRODUCT_NAME}</h1>
        <p className="text-xs text-slate-600">
          Voltara Renewables{" "}
          <span
            title={NAME_DISCLAIMER}
            tabIndex={0}
            aria-describedby="name-disclaimer"
            className="cursor-help underline decoration-dotted underline-offset-4 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-700"
          >
            (fictitious company)
          </span>
          <span id="name-disclaimer" hidden>
            {NAME_DISCLAIMER}
          </span>
        </p>
      </div>
    </div>
  );
}
