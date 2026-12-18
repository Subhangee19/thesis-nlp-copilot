/** Describe what a tool returned, from the result's shape only (v0.6 bounded lists). */
export interface ResultSummary {
  /** Short text, e.g. "3 rows", "50 of 212 rows (truncated)", "Error: restricted_field". */
  text: string;
  rows: number | null;
  truncated: boolean;
  error: string | null;
}

function firstArray(obj: Record<string, unknown>): unknown[] | null {
  for (const v of Object.values(obj)) if (Array.isArray(v)) return v;
  return null;
}

const plural = (n: number) => `${n.toLocaleString("en-US")} ${n === 1 ? "row" : "rows"}`;

export function summarizeResult(result: unknown): ResultSummary {
  if (Array.isArray(result)) {
    return { text: result.length ? plural(result.length) : "No rows", rows: result.length, truncated: false, error: null };
  }
  if (result && typeof result === "object") {
    const obj = result as Record<string, unknown>;
    if (typeof obj.error === "string") {
      return { text: `Error: ${obj.error}`, rows: null, truncated: false, error: obj.error };
    }
    const truncated = obj.truncated === true;
    const arr = firstArray(obj);
    if (arr) {
      const total = typeof obj.count === "number" ? obj.count : null;
      if (truncated && total != null) {
        return { text: `${arr.length.toLocaleString("en-US")} of ${plural(total)} (truncated)`, rows: arr.length, truncated, error: null };
      }
      return { text: arr.length ? plural(arr.length) : "No rows", rows: arr.length, truncated, error: null };
    }
    return { text: "1 summary record", rows: 1, truncated: false, error: null };
  }
  return { text: "No data", rows: null, truncated: false, error: null };
}
