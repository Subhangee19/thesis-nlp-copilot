/**
 * Rehype plugin for answer tables: a column whose body cells are all numbers
 * (amounts, counts, percentages) gets the class "num" (right-aligned, tabular
 * figures); a row whose first cell starts with "Total" / "Gesamt" / "Sum" gets
 * "total-row"; single-token cells (IDs, dates) get "nowrap". Pure presentation: cell text is never changed.
 */
interface HNode {
  type: string;
  tagName?: string;
  value?: string;
  properties?: Record<string, unknown>;
  children?: HNode[];
}

const NUMERIC = /^[-+−]?\s?(?:EUR|€|\$)?\s?\d[\d.,\s\u00a0\u202f']*\s?(?:EUR|€|%|k|m)?$/i;
const TOTAL = /^(total|gesamt|summe|sum|grand total)\b/i;

const isEl = (n: HNode, tag?: string): boolean => n.type === "element" && (!tag || n.tagName === tag);
const kids = (n: HNode, tag: string): HNode[] => (n.children ?? []).filter((c) => isEl(c, tag));

export function textOf(n: HNode): string {
  if (n.type === "text") return n.value ?? "";
  return (n.children ?? []).map(textOf).join("");
}

function addClass(n: HNode, cls: string): void {
  n.properties ??= {};
  const cur = n.properties.className;
  const list = Array.isArray(cur) ? (cur as string[]) : typeof cur === "string" ? cur.split(" ") : [];
  if (!list.includes(cls)) n.properties.className = [...list, cls];
}

function cellsOf(row: HNode): HNode[] {
  return (row.children ?? []).filter((c) => isEl(c, "td") || isEl(c, "th"));
}

function enhanceTable(table: HNode): void {
  const head = kids(table, "thead").flatMap((t) => kids(t, "tr"));
  const body = kids(table, "tbody").flatMap((t) => kids(t, "tr"));
  if (body.length === 0) return;
  const width = Math.max(...[...head, ...body].map((r) => cellsOf(r).length));
  for (let col = 0; col < width; col++) {
    const values = body.map((r) => textOf(cellsOf(r)[col] ?? { type: "text" }).trim()).filter(Boolean);
    if (values.length === 0 || !values.every((v) => NUMERIC.test(v))) continue;
    for (const row of [...head, ...body]) {
      const cell = cellsOf(row)[col];
      if (cell) addClass(cell, "num");
    }
  }
  // Single-token cells (IDs, dates) do not break at hyphens.
  for (const row of body) {
    for (const cell of cellsOf(row)) {
      const t = textOf(cell).trim();
      if (t && t.length <= 24 && !/\s/.test(t)) addClass(cell, "nowrap");
    }
  }
  for (const row of body) {
    const first = cellsOf(row)[0];
    if (first && TOTAL.test(textOf(first).trim())) addClass(row, "total-row");
  }
}

function walk(n: HNode): void {
  if (isEl(n, "table")) enhanceTable(n);
  for (const c of n.children ?? []) walk(c);
}

export function rehypeFinanceTables() {
  return (tree: HNode) => walk(tree);
}
