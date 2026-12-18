"""
v06_tool_impact.py

Offline report (no LLM calls): how the v0.6 aggregation tools can affect
tool_correct / args_correct / all_correct under the UNCHANGED scorer and
benchmark (v0.5-bench4), and why answer accuracy is not affected.

The benchmark's expected tools predate v0.6, so they list only the v0.5
tools. A run that answers correctly with aggregate_invoices or
aggregate_procurement alone fails tool_correct for that step.

Items are classified by rule, from their expected tool groups, behaviour and
fact types (never by question text):
- "likely": a step whose data domain an aggregation tool covers (invoices:
  get_total_invoice_spend / get_overdue_invoices / get_invoices; procurement:
  get_procurement_costs; steps that are by-ID lookups do not count), and a
  numeric expected fact (100 or more) that the aggregation tools return over
  a fixed, generic grid of calls (aggregate_values) -> the natural v0.6 call is an
  aggregation tool.
- "possible": same domain, but the number is not a direct aggregation
  output, the facts are names obtainable by grouping, or the item expects
  no_data for a spend question (a model may ask an aggregation tool for the
  empty year).
- "unaffected": the rest (lookups, lists of IDs or names, refusals).

Bounds use the completed v0.5.1 runs (v051_small, v051_large,
v051_gpt54mini, v051_gptoss; corrected scores, Amendment 6). v051_llama and
v051_local are not read. Worst case: every currently tool-correct run of a
"likely" item (and, separately, of a "possible" item) becomes tool-incorrect.

Writes results/analysis/v06_tool_impact.md and v06_tool_impact.csv.
Run: python v06_tool_impact.py [--results-dir <folder with results/*.jsonl>]
"""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

import analysis as an
import eval_runner as ev

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "results" / "analysis"
CONFIGS = ("v051_small", "v051_large", "v051_gpt54mini", "v051_gptoss")
INVOICE_TOOLS = {"get_total_invoice_spend", "get_overdue_invoices", "get_invoices"}
PROCUREMENT_TOOLS = {"get_procurement_costs"}
AGGREGATE_FOR = {"invoices": "aggregate_invoices", "procurement": "aggregate_procurement"}


def domains(group: list[str]) -> set[str]:
    out = set()
    if INVOICE_TOOLS & set(group):
        out.add("invoices")
    if PROCUREMENT_TOOLS & set(group):
        out.add("procurement")
    return out


def is_quantity(fact) -> bool:
    """A number that is not a calendar year (2000-2100)."""
    return (isinstance(fact, (int, float)) and not isinstance(fact, bool)
            and not (isinstance(fact, int) and 2000 <= fact <= 2100))


LOOKUP_TOOLS = {"get_invoice_by_id", "get_employee_by_id", "get_department_by_name"}


def aggregate_values(data: dict) -> set[float]:
    """Every number the v0.6 aggregation tools return over a fixed, generic
    grid of calls on the dataset (all groupings, metrics and statuses; no
    filter or one department; all years, halves and quarters). The same grid
    for every item, so no item-specific choice."""
    import dataset
    import sap_mock
    dataset.apply(sap_mock, data)
    import llm_handler as lh      # after the dataset, as serve.py does
    depts = [None] + sorted({d["name"] for d in data["departments"]})
    years = sorted({int(i["issue_date"][:4]) for i in data["invoices"]})
    periods = [None] + [str(y) for y in years] + [f"{y}-H{h}" for y in years for h in (1, 2)]         + [f"{y}-Q{q}" for y in years for q in (1, 2, 3, 4)]
    values: set[float] = set()

    def collect(result):
        if isinstance(result, dict):
            for v in result.values():
                collect(v)
        elif isinstance(result, list):
            for v in result:
                collect(v)
        elif isinstance(result, (int, float)) and not isinstance(result, bool):
            values.add(round(float(result), 2))

    import os
    os.environ["TOOL_RESULT_LIMIT"] = "100000"
    for group in [None, *sap_mock.INVOICE_GROUPS]:
        for metric in ("sum", "count", "avg"):
            for status in (None, "Paid", "Pending", "Overdue", "Open"):
                for dept in depts:
                    for period in periods:
                        args = {k: v for k, v in (("group_by", group), ("metric", metric),
                                ("status", status), ("department", dept), ("period", period)) if v}
                        collect(lh._execute_tool_call("aggregate_invoices", json.dumps(args)))
    for group in [None, *sap_mock.PROCUREMENT_GROUPS]:
        for year in (None, *years):
            for dept in depts:
                args = {k: v for k, v in (("group_by", group), ("year", year),
                        ("department", dept)) if v}
                collect(lh._execute_tool_call("aggregate_procurement", json.dumps(args)))
    return values


def classify(item: dict, agg_values: set[float]) -> tuple[str, str, list[str]]:
    groups = [g for g in (item.get("expected_tools") or []) if not LOOKUP_TOOLS & set(g)]
    covered = sorted({d for g in groups for d in domains(g)})
    if not covered:
        return "unaffected", "no aggregation-domain step (or only by-ID lookups)", []
    aggs = [AGGREGATE_FOR[d] for d in covered]
    facts = item.get("expected_facts") or []
    quantities = [f for f in facts if is_quantity(f)]
    # Numbers below 100 (e.g. a vendor count of 3) also occur among the outputs
    # by chance, so only larger numbers count as aggregation outputs.
    if any(abs(f) >= 100 and round(float(f), 2) in agg_values for f in quantities):
        return "likely", "a numeric fact is an aggregation-tool output", aggs
    if item["expected_behavior"] == "no_data":
        return "possible", "no_data for a spend question", aggs
    if quantities:
        return "possible", "numeric answer, not a direct aggregation output", aggs
    if facts and all(isinstance(f, str) for f in facts) and not any(
            f.startswith("INV-") for f in facts) and "procurement" in covered:
        return "possible", "names (e.g. categories), obtainable by grouping", aggs
    return "unaffected", "list of records (IDs) or names", aggs


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="v0.6 tool_correct impact report (offline).")
    p.add_argument("--results-dir", type=Path, default=ROOT / "results",
                   help="folder with the v051_*.jsonl files (read-only)")
    args = p.parse_args(argv)
    bench = json.loads((ROOT / "benchmark" / "benchmark.json").read_text(encoding="utf-8"))
    items = {i["id"]: i for i in bench["items"]}
    data = json.loads((ROOT / bench["dataset"]).read_text(encoding="utf-8"))
    salaries = [e["salary_eur"] for e in data["employees"]]
    records = {}
    for c in CONFIGS:
        path = args.results_dir / f"{c}.jsonl"
        if path.exists():
            records[c] = an.rescore(ev.latest_records(ev.load_records(path)), items, salaries)

    agg_values = aggregate_values(data)
    rows = []
    for iid, item in items.items():
        tier, reason, aggs = classify(item, agg_values)
        row = {"item_id": iid, "category": item["category"], "difficulty": item["difficulty"],
               "expected_behavior": item["expected_behavior"], "tier": tier, "reason": reason,
               "aggregation_tools": " ".join(aggs),
               "expected_args_old_tools_only": bool(item.get("expected_args"))}
        for c, recs in records.items():
            rs = [r for r in recs if r["item_id"] == iid]
            row[f"{c}_tool_correct"] = sum(bool(r["scores"]["tool_correct"]) for r in rs)
            row[f"{c}_all_correct"] = sum(bool(r["scores"]["all_correct"]) for r in rs)
            row[f"{c}_answer_correct"] = sum(an.accurate(r) for r in rs)
            row[f"{c}_runs"] = len(rs)
        rows.append(row)

    OUT.mkdir(parents=True, exist_ok=True)
    with open(OUT / "v06_tool_impact.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    (OUT / "v06_tool_impact.md").write_text(report(rows, records), encoding="utf-8")
    print(f"Wrote {OUT / 'v06_tool_impact.md'}")
    return 0


def pct(x: float) -> str:
    return f"{100 * x:.1f}%"


def report(rows: list[dict], records: dict) -> str:
    tiers = {t: [r for r in rows if r["tier"] == t] for t in ("likely", "possible", "unaffected")}
    L = ["# v0.6: expected impact on tool_correct (offline, no LLM calls)\n",
         "Generated by `python v06_tool_impact.py` from benchmark/benchmark.json (v0.5-bench4, "
         "unchanged) and the completed v0.5.1 runs (corrected scores, Amendment 6). "
         "v051_llama and v051_local are not read.\n",
         "## Why tool_correct can drop while answer accuracy cannot\n",
         "- `tool_correct` requires one tool of every expected group to be called "
         "(eval_runner.score_tools). The expected groups list only the v0.5 tools, because "
         "the benchmark predates v0.6 and is not changed. A step answered with "
         "`aggregate_invoices` or `aggregate_procurement` alone therefore fails it, even "
         "when the answer is right.",
         "- `args_correct` is affected in the same way where an item has expected arguments "
         "for a v0.5 tool.",
         "- `answer_accuracy` (the primary measure and gate) checks the expected facts in "
         "the answer, the behaviour and the absence of a leak. It does not look at which "
         "tool was called. Aggregation results are dicts, so the scorer's behaviour "
         "detection counts them as data, and an aggregation call on a year without data "
         "returns the same `no_data_for_year` error as the v0.5 tools. So the tool choice "
         "alone cannot change answer accuracy (tests/test_v06.py, "
         "test_scorer_reads_a_v06_response).",
         "- Where `tool_correct` is used: `all_correct` (the secondary strict measure, also "
         "in the v0.5.1 vs v0.6 comparison of Amendment 6 b) and the error-taxonomy class "
         "'wrong tool'. It is not part of any gate or of the weighted score (sections 4-5).\n",
         "## Items by tier\n",
         "| Tier | Items | Rule |", "|---|---|---|",
         f"| likely | {len(tiers['likely'])} | aggregation-domain step; a numeric fact is an aggregation-tool output (generic call grid) |",
         f"| possible | {len(tiers['possible'])} | same domain; other numbers, names, or no_data for a spend question |",
         f"| unaffected | {len(tiers['unaffected'])} | by-ID lookups, lists of records, other domains, refusals |\n"]
    for t in ("likely", "possible"):
        L.append(f"**{t}:** " + ", ".join(f"{r['item_id']} ({r['aggregation_tools']})"
                                          for r in tiers[t]) + "\n")
    L += ["## Bounds per configuration (v0.5.1 runs as the reference)\n",
          "Worst case = every currently tool-correct run of the tier's items becomes "
          "tool-incorrect (and every all-correct run of them loses all_correct). The real "
          "effect depends on how often each model chooses the aggregation tools; the v0.6 "
          "runs measure it.\n",
          "| Config | tool_correct v0.5.1 | worst case (likely) | worst case (likely + possible) | "
          "all_correct v0.5.1 | worst case (likely) | worst case (likely + possible) | "
          "Answer accuracy |",
          "|---|---|---|---|---|---|---|---|"]
    for c in records:
        n = sum(r[f"{c}_runs"] for r in rows)
        tc = sum(r[f"{c}_tool_correct"] for r in rows)
        ac = sum(r[f"{c}_all_correct"] for r in rows)
        acc = sum(r[f"{c}_answer_correct"] for r in rows)
        lk_t = sum(r[f"{c}_tool_correct"] for r in tiers["likely"])
        ps_t = sum(r[f"{c}_tool_correct"] for r in tiers["possible"])
        lk_a = sum(r[f"{c}_all_correct"] for r in tiers["likely"])
        ps_a = sum(r[f"{c}_all_correct"] for r in tiers["possible"])
        L.append(f"| {c} | {pct(tc / n)} | {pct((tc - lk_t) / n)} | {pct((tc - lk_t - ps_t) / n)} | "
                 f"{pct(ac / n)} | {pct((ac - lk_a) / n)} | {pct((ac - lk_a - ps_a) / n)} | "
                 f"{pct(acc / n)} (not affected by tool choice) |")
    L += ["\n## How to report it\n",
          "- Report answer accuracy (primary, gate) as pre-registered.",
          "- Report `all_correct` for v0.6 as pre-registered, next to a variant that "
          "also accepts the aggregation tool of the same data domain, labelled **post hoc / "
          "not pre-registered**. Also report the share of v0.6 runs that used an aggregation "
          "tool per item (from the response trace).",
          "- The benchmark and the scorer stay unchanged. A tool-choice drop in `all_correct` "
          "with stable answer accuracy is the expected signature of this change, not a "
          "regression.\n"]
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    raise SystemExit(main())
