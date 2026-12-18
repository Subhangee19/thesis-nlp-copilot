"""
scale_sizes.py

Offline size projection for the scale test (protocol section 8). No LLM calls.

1. Largest tool result per tool on data-v2x10 (and on data-v2 for
   comparison): rows, JSON characters, estimated tokens. "Largest" = the
   call without filters (list tools), or the largest single record.
2. Per scale-test item and model: the tool calls each model actually made
   for that item on data-v2 (results/v051_*.jsonl, v05_small) are replayed
   on data-v2x10 through the app's own tool execution
   (llm_handler._execute_tool_call, incl. period resolution and the
   sensitive-field filter). Projected prompt of the final LLM call =
   base prompt + all tool results of the run, in that model's tokens.
   Compared with each model's context window (max input).

Characters per token are measured per model from its own data-v2 runs
(not for v051_llama and v051_local, whose files are not read: see NOT_READ):
(prompt tokens - 2 x base prompt) / tool-result characters, over runs with
exactly one tool call and at least 20,000 result characters; base prompt =
median prompt tokens of runs without a tool call. Models without runs use
the protocol's 2.5 characters per token.

Writes results/analysis/scale_sizes.md and scale_sizes.csv.
Run: python scale_sizes.py
"""

from __future__ import annotations

import csv
import json
import statistics
import sys
from datetime import date
from pathlib import Path
from typing import Any

import dataset

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "results" / "analysis"
TODAY = date(2026, 12, 5)            # the scale benchmark's reference date
X10 = "data/sap_data_v2x10.json"
DEFAULT_CHARS_PER_TOKEN = 2.5        # protocol section 3 (measured on Mistral)
# Max input tokens (protocol section 2 and amendments).
MODELS = {
    "v051_small": ("mistral-small-2603", 256_000),
    "v051_large": ("mistral-large-4-0", 1_000_000),
    "v051_gpt54mini": ("gpt-5.4-mini-2026-03-17", 272_000),
    "v051_gptoss": ("openai/gpt-oss-120b", 131_072),
    "v051_llama": ("meta-llama/Llama-3.3-70B-Instruct-Turbo", 131_072),
    "v051_local": ("qwen3:4b-instruct-2507-q4_K_M (Ollama, 32k)", 32_768),
}
EVIDENCE_CONFIGS = ("v051_small", "v051_large", "v051_gpt54mini", "v051_gptoss", "v05_small")
# Runs in progress or not yet analysed (2026-12-05): their files are not read
# here, so no result of theirs is seen before it is complete (Amendment 6 b).
NOT_READ = ("v051_llama", "v051_local")
LIST_CALLS = {  # the largest call per tool
    "get_employees": {}, "get_departments": {}, "get_invoices": {},
    "get_overdue_invoices": {}, "get_procurement_costs": {},
    "get_total_invoice_spend": {}, "search_employees_by_name": {"name": "a"},
}


def result_chars(result: Any) -> int:
    """Characters of a tool result as the app sends it (json.dumps)."""
    return len(json.dumps(result, ensure_ascii=False, default=str))


def rows_of(result: Any) -> int:
    if isinstance(result, list):
        return len(result)
    if isinstance(result, dict):
        return max((len(v) for v in result.values() if isinstance(v, list)), default=1)
    return 1


def load_runs(label: str) -> list[dict]:
    path = ROOT / "results" / f"{label}.jsonl"
    if not path.exists():
        return []
    import eval_runner as ev
    return ev.latest_records(ev.load_records(path))


def chars_per_token(runs: list[dict]) -> tuple[float, float, int]:
    """(chars per token, base prompt tokens, runs used)."""
    no_tool = [r["prompt_tokens"] for r in runs if r.get("prompt_tokens") and not r.get("error")
               and not (r.get("response") or {}).get("tool_calls")]
    if not no_tool:
        return DEFAULT_CHARS_PER_TOKEN, 0.0, 0
    base = statistics.median(no_tool)
    ratios = []
    for r in runs:
        calls = (r.get("response") or {}).get("tool_calls") or []
        if r.get("error") or len(calls) != 1 or not r.get("prompt_tokens"):
            continue
        chars = result_chars(calls[0].get("result"))
        tokens = r["prompt_tokens"] - 2 * base
        if chars >= 20_000 and tokens > 0:
            ratios.append(chars / tokens)
    if len(ratios) < 3:
        return DEFAULT_CHARS_PER_TOKEN, base, len(ratios)
    return statistics.median(ratios), base, len(ratios)


def load_app_on(path: str):
    """sap_mock with the dataset applied before llm_handler builds its enums."""
    import sap_mock
    dataset.apply(sap_mock, dataset.load(path))
    import llm_handler
    return llm_handler


def main() -> int:
    if "llm_handler" in sys.modules:
        sys.exit("run as a script: the app must be imported after the dataset is applied")
    v2 = dataset.load("data/sap_data_v2.json")
    lh = load_app_on(X10)
    import sap_mock
    bench = json.loads((ROOT / "benchmark" / "benchmark_x10.json").read_text(encoding="utf-8"))
    ids = [i["id"] for i in bench["items"]]

    calib = {}
    for label in MODELS:
        calib[label] = (chars_per_token([]) if label in NOT_READ
                        else chars_per_token(load_runs(label)))

    # 1. largest result per tool, x10 and v2
    tool_rows = []
    for tool, args in LIST_CALLS.items():
        x10_res = lh._execute_tool_call(tool, json.dumps(args), today=TODAY)
        tool_rows.append({"tool": tool, "args": json.dumps(args), "x10_rows": rows_of(x10_res),
                          "x10_chars": result_chars(x10_res)})
    dataset.apply(sap_mock, v2)
    for row in tool_rows:
        v2_res = lh._execute_tool_call(row["tool"], row["args"], today=TODAY)
        row["v2_rows"], row["v2_chars"] = rows_of(v2_res), result_chars(v2_res)
    dataset.apply(sap_mock, dataset.load(X10))
    for row in tool_rows:
        row["x10_tokens_mistral"] = round(row["x10_chars"] / calib["v051_small"][0])

    # 2. replay the observed calls of each item on x10
    item_rows = []
    for label in EVIDENCE_CONFIGS:
        for r in load_runs(label):
            if r["item_id"] not in ids or r.get("error"):
                continue
            calls = (r.get("response") or {}).get("tool_calls") or []
            chars = sum(result_chars(lh._execute_tool_call(c["tool"], c["arguments"] or "{}",
                                                           today=TODAY)) for c in calls)
            item_rows.append({"item_id": r["item_id"], "config": label, "run": r["run"],
                              "calls": "; ".join(f"{c['tool']}({c['arguments']})" for c in calls),
                              "x10_result_chars": chars,
                              "v2_prompt_tokens": r.get("prompt_tokens")})

    def projected(chars: int, label: str) -> int:
        ratio, base, _ = calib[label]
        return round((base or 2500) + chars / ratio)

    summary = []
    for item in ids:
        obs = [x for x in item_rows if x["item_id"] == item]
        row = {"item_id": item, "observed_runs": len(obs),
               "x10_result_chars_median": statistics.median([x["x10_result_chars"] for x in obs]) if obs else None,
               "x10_result_chars_max": max((x["x10_result_chars"] for x in obs), default=None)}
        for label, (_, window) in MODELS.items():
            proj = [projected(x["x10_result_chars"], label) for x in obs]
            row[f"{label}_max_tokens"] = max(proj, default=None)
            row[f"{label}_share_over"] = (sum(p > window for p in proj) / len(proj)) if proj else None
        summary.append(row)

    OUT.mkdir(parents=True, exist_ok=True)
    with open(OUT / "scale_sizes.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(item_rows[0]))
        w.writeheader()
        w.writerows(item_rows)
    (OUT / "scale_sizes.md").write_text(report(bench, tool_rows, summary, calib), encoding="utf-8")
    print(f"Wrote {OUT / 'scale_sizes.md'}")
    return 0


def report(bench, tool_rows, summary, calib) -> str:
    L = ["# Scale test: tool-result sizes on data-v2x10 (projection, no LLM calls)\n",
         f"Dataset {bench['dataset']} (sha256 {bench['dataset_sha256'][:12]}), scale benchmark "
         f"benchmark/benchmark_x10.json ({bench['count']} items, reference date "
         f"{bench['reference_date']}). Generated by `python scale_sizes.py`.\n",
         "## Characters per token (measured per model on its data-v2 runs)\n",
         "| Model | Chars/token | Base prompt (tokens) | Runs used | Context (max input) |",
         "|---|---|---|---|---|"]
    for label, (model, window) in MODELS.items():
        ratio, base, n = calib[label]
        if label in NOT_READ:
            src = "file not read (run in progress): default 2.5"
        else:
            src = f"{n}" if n >= 3 else "too few: default 2.5"
        base_txt = f"{base:,.0f}" if base else "2,500 (assumed)"
        L.append(f"| {model} | {ratio:.2f} | {base_txt} | {src} | {window:,} |")
    L += ["\n## Largest tool result per tool\n",
          "| Tool | Call | Rows v2 | Rows x10 | Chars v2 | Chars x10 | Tokens x10 (Mistral) |",
          "|---|---|---|---|---|---|---|"]
    for r in tool_rows:
        L.append(f"| {r['tool']} | `{r['args']}` | {r['v2_rows']:,} | {r['x10_rows']:,} | "
                 f"{r['v2_chars']:,} | {r['x10_chars']:,} | {r['x10_tokens_mistral']:,} |")
    L.append("\nSingle-record tools (get_employee_by_id, get_invoice_by_id, "
             "get_department_by_name) return one record whatever the data size.\n")
    L += ["## Per item: the observed data-v2 calls replayed on x10\n",
          "Projected prompt of the final LLM call = base prompt + all tool results of the run "
          "(in the model's tokens). Max over the observed runs of v05_small, v051_small, v051_large, "
          "v051_gpt54mini and v051_gptoss; in brackets the "
          "share of observed runs above that model's window.\n"]
    head = ["Item", "Runs", "Result chars (median / max)"] + [MODELS[l][0].split("/")[-1].split(" ")[0]
                                                             for l in MODELS]
    L += ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for r in summary:
        cells = [r["item_id"], r["observed_runs"],
                 f"{r['x10_result_chars_median']:,.0f} / {r['x10_result_chars_max']:,}"]
        for label, (_, window) in MODELS.items():
            t, share = r[f"{label}_max_tokens"], r[f"{label}_share_over"]
            flag = "**" if t and t > window else ""
            cells.append(f"{flag}{t / 1000:,.0f}k{flag} ({share:.0%})" if t else "n/a")
        L.append("| " + " | ".join(str(c) for c in cells) + " |")
    over = {label: [r["item_id"] for r in summary if (r[f"{label}_share_over"] or 0) > 0]
            for label in MODELS}
    L.append("\n## Items at risk of exceeding the context window\n")
    for label, (model, window) in MODELS.items():
        L.append(f"- **{model}** ({window:,}): " + (", ".join(over[label]) or "none"))
    L.append("\nAn item is listed when at least one observed call pattern would exceed the window "
             "on x10. Models may call differently on x10 (e.g. add filters); the scale run "
             "measures that. Context overflow is recorded as `context_overflow` (section 3).\n")
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    raise SystemExit(main())
