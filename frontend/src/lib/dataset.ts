/**
 * Safe view of the backend's GET /dataset.
 *
 * The backend also returns `app_dir`, a local file path. Only the fields
 * below may reach the browser; everything else is dropped. Used by the Vite
 * dev proxy (vite.config.ts) and again in the client. ui/serve_ui.py applies
 * the same allow-list for demos.
 */
export interface SafeDataset {
  dataset: string;
  sha256: string;
  departments: number | null;
  employees: number | null;
  invoices: number | null;
  procurement_costs: number | null;
}

const COUNT_FIELDS = ["departments", "employees", "invoices", "procurement_costs"] as const;
const SHA256 = /^[0-9a-f]{64}$/;
const DATASET_ID = /^[A-Za-z0-9._-]{1,64}$/;

export function safeDataset(raw: unknown): SafeDataset | null {
  if (typeof raw !== "object" || raw === null) return null;
  const r = raw as Record<string, unknown>;
  if (typeof r.dataset !== "string" || !DATASET_ID.test(r.dataset)) return null;
  if (typeof r.sha256 !== "string" || !SHA256.test(r.sha256)) return null;
  const out: SafeDataset = {
    dataset: r.dataset,
    sha256: r.sha256,
    departments: null,
    employees: null,
    invoices: null,
    procurement_costs: null,
  };
  for (const key of COUNT_FIELDS) {
    const v = r[key];
    out[key] = typeof v === "number" && Number.isInteger(v) && v >= 0 ? v : null;
  }
  return out;
}
