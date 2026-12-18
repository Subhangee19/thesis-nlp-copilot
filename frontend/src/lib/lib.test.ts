import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { computeBadges } from "./badges";
import { safeDataset } from "./dataset";
import { EXAMPLES } from "./examples";
import { parseArguments } from "./api";
import { answered, declined } from "../test/fixtures";

const SHA = "f594f86ba607dd4481f7e3eb07a58975d0c843af8f2af865080db186eaa7ab05";

describe("safeDataset", () => {
  it("keeps only dataset, sha256 and counts; drops app_dir", () => {
    const out = safeDataset({
      dataset: "data-v2",
      sha256: SHA,
      departments: 9,
      employees: 150,
      invoices: 602,
      procurement_costs: 396,
      app_dir: "C:\\Users\\someone\\private\\Thesis",
    });
    expect(out).toEqual({
      dataset: "data-v2",
      sha256: SHA,
      departments: 9,
      employees: 150,
      invoices: 602,
      procurement_costs: 396,
    });
    expect(JSON.stringify(out)).not.toContain("Users");
  });

  it("rejects malformed values", () => {
    expect(safeDataset(null)).toBeNull();
    expect(safeDataset({ dataset: "data-v2", sha256: "nothex" })).toBeNull();
    expect(safeDataset({ dataset: "C:\\path", sha256: SHA })).toBeNull();
  });
});

describe("computeBadges (facts only)", () => {
  it("marks a checked answer without warnings", () => {
    expect(computeBadges(answered).map((b) => b.label)).toEqual(["grounding check passed ✓"]);
  });

  it("marks an answer without tool calls as 'No SAP data accessed'", () => {
    expect(computeBadges(declined).map((b) => b.label)).toContain("No SAP data accessed");
  });

  it("marks restricted fields and no-data results from tool errors", () => {
    const labels = computeBadges({
      ...answered,
      tool_calls: [
        { tool: "aggregate_invoices", arguments: "{}", result: { error: "restricted_field" } },
        { tool: "get_procurement_costs", arguments: "{}", result: { error: "no_data_for_year" } },
      ],
    }).map((b) => b.label);
    expect(labels).toEqual(expect.arrayContaining(["Restricted field", "No data for this period"]));
  });

  it("shows unsupported numbers instead of the passed badge", () => {
    const labels = computeBadges({ ...answered, grounding_warnings: ["12.4"], repair_used: true }).map((b) => b.label);
    expect(labels).toContain("Unsupported numbers: 12.4");
    expect(labels).toContain("Answer repaired once");
    expect(labels).not.toContain("grounding check passed ✓");
  });
});

describe("parseArguments", () => {
  it("parses JSON and keeps raw strings", () => {
    expect(parseArguments('{"status": "Overdue"}')).toEqual({ status: "Overdue" });
    expect(parseArguments("not json")).toBe("not json");
  });
});

describe("examples", () => {
  it("are verbatim benchmark questions", () => {
    // Vitest runs from frontend/; the benchmark is in the repository root.
    const bench = JSON.parse(readFileSync(resolve(process.cwd(), "../benchmark/benchmark.json"), "utf-8"));
    const items: { id: string; question: string }[] = Array.isArray(bench) ? bench : bench.items;
    const byId = new Map(items.map((i) => [i.id, i.question]));
    // Chosen items: all_correct in all 3 runs of v06_gpt54mini (German: german_08).
    expect(EXAMPLES.map((e) => e.id)).toEqual([
      "hr_lookup_01",
      "finance_invoices_01",
      "procurement_01",
      "aggregation_01",
      "german_08",
      "restricted_01",
    ]);
    for (const ex of EXAMPLES) expect(byId.get(ex.id)).toBe(ex.question);
  });
});
