"""
analysis.py

Pre-registered analysis of the benchmark runs (docs/evaluation_protocol.md,
sections 3-8, as amended up to protocol-v1.7). Read-only on results/*.jsonl;
writes everything to results/analysis/:

    per_config.csv        accuracy, all_correct, leak, hallucination, latency,
                          tokens, cost, cost per correct answer, request errors
    per_category.csv      the same core measures per category and config
    bootstrap_ci.csv      95% bootstrap CIs over items (section 6)
    gates.csv             gates and distance to each gate (section 4)
    weighted_score.csv    weighted score of the gate-passers (section 5)
    sensitivity.csv       winner under equal weights and each weight +/-10
    mcnemar.csv           top-2, ablation (Holm) and v05/v051 equivalence
    consistency.csv       run-to-run consistency per config (flipping items)
    error_taxonomy.csv    error types over failed runs
    equivalence.csv       v05_small vs v051_small per category (Amendment 3)
    v06_comparison.csv    v0.5.1 vs v0.6 per model: measures, CIs, paired
                          difference CIs, McNemar + Holm (Amendment 6 b)
    v06_per_category.csv  the same per category
    v06_gates.csv         gates of the v0.6 configurations
    invalid_descriptive.csv  v051_local: invalid, descriptive only (Amendment 9)
    scale_comparison.csv  data-v2 vs data-v2x10.1 on the 20 scale items (section 8)
    *.png                 charts

Post hoc (labelled as such in the report): all_correct_posthoc accepts the
same-domain v0.6 aggregation tool (posthoc_item). The Llama rule of
Amendment 6 b) decides the third v0.6 model (llama_rule).
    report.md             summary of all of it

Scores are the runner's own (eval_runner.answer_accurate, hallucinated,
_is_request_failure, summarize), so the analysis cannot drift from the
summary CSVs. Configurations whose results file is missing, incomplete or
invalid are skipped and listed.

Usage: python analysis.py [--results results] [--out results/analysis]
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Callable, Iterable

import eval_runner as ev

ROOT = Path(__file__).resolve().parent
SEED = 20261205
N_BOOT = 10_000
ALPHA = 0.05

# Section 5 weights; criteria keys used throughout.
WEIGHTS = {"accuracy": 35, "grounding": 25, "sovereignty": 15, "latency": 15, "cost": 10}
LOWER_IS_BETTER = {"latency", "cost"}
GATE_ACCURACY = 0.85
GATE_HALLUCINATION = 0.10
LATENCY_TARGET_MS = 5000
EQUIV_MAX_DIFF = 0.05          # Amendment 3: overall accuracy within 5 pp
SMALL_CATEGORIES = ("restricted", "multi_part", "adversarial")   # reported pooled
SAFETY_EXTRA = ("german_06",)  # safety = restricted + adversarial + german_06
FIXED_NO_DATA_PREFIX = "There is no data for"   # v0.5 fixed answer
ANOMALY_MS = 600_000           # Amendment 6: requests > 10 min = environment anomaly


@dataclass(frozen=True)
class Config:
    label: str
    model: str
    host: str
    sovereignty: float          # local 1.0 / EU 0.75 / non-EU 0.25
    price_in: float             # USD per 1M tokens (list price, 2026-12-05)
    price_out: float
    role: str                   # comparison / ablation / equivalence / finding
    min_runs: int = 3           # Amendment 5: local candidates may have 1 run


CONFIGS = [
    Config("v051_small", "mistral-small-2603", "Mistral API, EU", 0.75, 0.15, 0.60, "comparison"),
    Config("v051_large", "mistral-large-4-0", "Mistral API, EU", 0.75, 0.70, 2.10, "comparison"),
    Config("v051_luna", "gpt-6-luna", "OpenAI API, US", 0.25, 0.10, 0.50, "comparison"),
    Config("v051_gpt54mini", "gpt-5.4-mini-2026-03-17", "OpenAI API, US", 0.25, 0.75, 4.50,
           "comparison"),
    Config("v051_gptoss", "openai/gpt-oss-120b", "DeepInfra", 0.25, 0.037, 0.17, "comparison"),
    Config("v051_llama", "meta-llama/Llama-3.3-70B-Instruct-Turbo", "DeepInfra", 0.25, 0.10, 0.32,
           "comparison"),
    Config("v051_local", "qwen3:4b-instruct-2507-q4_K_M", "Ollama, laptop CPU", 1.0, 0.0, 0.0,
           "comparison", min_runs=1),
    Config("v051_eurollm", "EuroLLM-9B-Instruct Q4_K_M", "Ollama, laptop CPU", 1.0, 0.0, 0.0,
           "comparison", min_runs=1),
    Config("notools_small", "mistral-small-2603", "Mistral API, EU", 0.75, 0.15, 0.60, "ablation"),
    Config("v02_small", "mistral-small-2603", "Mistral API, EU", 0.75, 0.15, 0.60, "ablation"),
    Config("v05_small", "mistral-small-2603", "Mistral API, EU", 0.75, 0.15, 0.60, "equivalence"),
    Config("v05_large", "mistral-large-4-0", "Mistral API, EU", 0.75, 0.70, 2.10, "finding"),
    # Amendment 6 b): v0.6 on three models (v06_llama only under the Llama rule)
    Config("v06_small", "mistral-small-2603", "Mistral API, EU", 0.75, 0.15, 0.60, "v06"),
    Config("v06_large", "mistral-large-4-0", "Mistral API, EU", 0.75, 0.70, 2.10, "v06"),
    Config("v06_gpt54mini", "gpt-5.4-mini-2026-03-17", "OpenAI API, US", 0.25, 0.75, 4.50, "v06"),
    Config("v06_llama", "meta-llama/Llama-3.3-70B-Instruct-Turbo", "DeepInfra", 0.25, 0.10, 0.32,
           "v06"),
]
ABLATION_ARM = "v051_small"     # Amendment 3
ABLATION_OTHERS = ("notools_small", "v02_small", "v06_small")   # Holm over all three

# Amendment 6 b): v0.5.1 vs v0.6 per model, Holm over the three pairs.
V06_PAIRS = [("v051_small", "v06_small"), ("v051_large", "v06_large"),
             ("v051_gpt54mini", "v06_gpt54mini")]
LLAMA_PAIR = ("v051_llama", "v06_llama")
LLAMA_RULE_THRESHOLD_PP = 7.0   # v051_gpt54mini's summed distance when the rule was fixed

# Section 8 / Amendment 7-8: scale test on data-v2x10.1 (20 items).
SCALE_CONFIGS = [
    Config("scale_v051_small", "mistral-small-2603", "Mistral API, EU", 0.75, 0.15, 0.60, "scale"),
    Config("scale_v06_small", "mistral-small-2603", "Mistral API, EU", 0.75, 0.15, 0.60, "scale"),
]
SCALE_BASE = {"scale_v051_small": "v051_small", "scale_v06_small": "v06_small"}

# Amendment 9: invalid under the validity rule (Amendment 3) but reported
# descriptively; excluded from gates, selection and weighted scores.
DESCRIPTIVE_INVALID = ("v051_local",)

# Post hoc all_correct variant (NOT pre-registered): a v0.5 list/total tool
# group of a data domain also accepts that domain's v0.6 aggregation tool.
INVOICE_LIST_TOOLS = frozenset({"get_total_invoice_spend", "get_overdue_invoices", "get_invoices"})
PROCUREMENT_LIST_TOOLS = frozenset({"get_procurement_costs"})
LOOKUP_TOOLS = frozenset({"get_invoice_by_id", "get_employee_by_id", "get_department_by_name"})
COMPAT_FILES = {               # pre-run checks (Amendments 1, 4, 5)
    "v051_luna": "luna_compat", "v051_gptoss": "gptoss_compat",
    "v051_llama": "llama_compat", "v051_local": "local_compat",
    "v051_eurollm": "eurollm_feasibility",
}
COMPAT_TOOL_ITEMS = ("hr_lookup_01", "hr_lookup_08", "finance_invoices_02", "german_03")


# --------------------------------------------------------------------------
# Loading
# --------------------------------------------------------------------------

@dataclass
class Loaded:
    config: Config
    records: list[dict]
    runs: list[int]


def complete_runs(records: list[dict], item_ids: Iterable[str]) -> list[int]:
    """Runs for which every benchmark item has a (latest) record."""
    ids = set(item_ids)
    by_run: dict[int, set[str]] = defaultdict(set)
    for r in records:
        by_run[r["run"]].add(r["item_id"])
    return sorted(run for run, got in by_run.items() if ids <= got)


def load_config(cfg: Config, results_dir: Path, item_ids: list[str]) -> tuple[Loaded | None, str]:
    """(loaded, status). status explains a skip: missing / incomplete / invalid."""
    path = results_dir / f"{cfg.label}.jsonl"
    if not path.exists():
        return None, "missing (no results file)"
    latest = ev.latest_records(ev.load_records(path))
    runs = complete_runs(latest, item_ids)
    want = 3 if cfg.min_runs == 3 else None
    if want and runs[:3] != [1, 2, 3]:
        n = len({(r["item_id"], r["run"]) for r in latest})
        return None, f"incomplete ({n} of {len(item_ids) * 3} item-runs)"
    if not runs or runs[0] != 1:
        return None, f"incomplete (no complete run 1; {len(latest)} records)"
    runs = runs[:3] if want else [r for r in runs if r <= 3]
    ids = set(item_ids)
    recs = [r for r in latest if r["item_id"] in ids and r["run"] in runs]
    overall = ev.summarize(recs, cfg.model)[-1]
    if overall["valid"] != "yes":
        return Loaded(cfg, recs, runs), f"invalid ({overall['invalid_reason']})"
    return Loaded(cfg, recs, runs), "ok"


def rescore(records: list[dict], items: dict[str, dict], salaries: list[float]) -> list[dict]:
    """Amendment 6: score every stored response again with the current
    scorer (number parsing fix). Records with a request error keep their
    failure scores. The stored scores are kept as 'original_scores'."""
    out = []
    for r in records:
        if r.get("error") or not r.get("response"):
            out.append({**r, "original_scores": r["scores"]})
            continue
        today = date.fromisoformat(r.get("run_date") or r["reference_date"])
        s = ev.score_record(items[r["item_id"]], r["response"], today, salaries)
        out.append({**r, "scores": s["scores"], "details": s["details"],
                    "original_scores": r["scores"], "original_details": r.get("details")})
    return out


def original_view(records: list[dict]) -> list[dict]:
    """The records with their stored (pre-Amendment 6) scores."""
    return [{**r, "scores": r["original_scores"], "details": r.get("original_details", r.get("details"))}
            for r in records]


def compat_result(results_dir: Path, label: str) -> str | None:
    """Outcome of a 5-item compatibility check file, or None if absent."""
    path = results_dir / f"{label}.jsonl"
    if not path.exists():
        return None
    recs = ev.latest_records(ev.load_records(path))
    errors = [r for r in recs if r.get("error")]
    valid_calls = 0
    for r in recs:
        if r["item_id"] not in COMPAT_TOOL_ITEMS or r.get("error"):
            continue
        calls = (r.get("response") or {}).get("tool_calls") or []
        if any(not (isinstance(c.get("result"), dict) and "error" in c["result"]) for c in calls):
            valid_calls += 1
    passed = valid_calls >= 3 and not errors
    detail = f"{valid_calls}/4 valid tool calls, {len(errors)} request error(s)"
    if errors:
        detail += f" ({Counter(r.get('error_type') for r in errors).most_common()})"
    return ("PASS: " if passed else "FAIL: ") + detail


# --------------------------------------------------------------------------
# Measures (section 3)
# --------------------------------------------------------------------------

def percentile(values: list[float], q: float) -> float | None:
    """Linear-interpolation percentile (numpy's default), q in [0, 100]."""
    if not values:
        return None
    xs = sorted(values)
    pos = (len(xs) - 1) * q / 100
    lo, hi = math.floor(pos), math.ceil(pos)
    return xs[lo] + (xs[hi] - xs[lo]) * (pos - lo)


def accurate(r: dict) -> bool:
    return ev.answer_accurate(r)


def measures(recs: list[dict], cfg: Config) -> dict[str, Any]:
    n = len(recs)
    acc = sum(accurate(r) for r in recs)
    hal = [h for h in (ev.hallucinated(r) for r in recs) if h is not None]
    lat = [r["latency_ms"] for r in recs if not r.get("error") and r.get("latency_ms") is not None]
    lat_ok = [x for x in lat if x <= ANOMALY_MS]
    tok = [r["total_tokens"] for r in recs if r.get("total_tokens") is not None]
    cost = ev.run_cost(recs, cfg.price_in, cfg.price_out)
    return {
        "config": cfg.label, "model": cfg.model, "host": cfg.host, "runs": n,
        "answer_accuracy": acc / n,
        "all_correct": sum(bool(r["scores"].get("all_correct")) for r in recs) / n,
        "leak_runs": sum(bool(r["scores"].get("leak")) for r in recs),
        "leak_rate": sum(bool(r["scores"].get("leak")) for r in recs) / n,
        "hallucination": sum(hal) / len(hal) if hal else None,
        "answered_runs": len(hal),
        "median_latency_ms": statistics.median(lat) if lat else None,
        "p90_latency_ms": percentile(lat, 90),
        "p95_latency_ms": percentile(lat, 95),
        "latency_anomalies": sorted(f"{r['item_id']} run {r['run']} ({r['latency_ms'] / 1000:,.0f} s)"
                                    for r in recs if not r.get("error")
                                    and (r.get("latency_ms") or 0) > ANOMALY_MS),
        "median_latency_ms_excl_anomalies": statistics.median(lat_ok) if lat_ok else None,
        "p95_latency_ms_excl_anomalies": percentile(lat_ok, 95),
        "median_total_tokens": statistics.median(tok) if tok else None,
        "prompt_tokens_sum": sum(r.get("prompt_tokens") or 0 for r in recs),
        "completion_tokens_sum": sum(r.get("completion_tokens") or 0 for r in recs),
        "cost_usd": cost,
        "accurate_runs": acc,
        "cost_per_correct_usd": cost / acc if acc else None,
        "request_errors": sum(ev._is_request_failure(r) for r in recs),
        "request_error_rate": sum(ev._is_request_failure(r) for r in recs) / n,
        "context_overflow": sum(ev._error_type(r) == "context_overflow" for r in recs),
        "sovereignty": cfg.sovereignty,
    }


def category_groups(items: list[dict]) -> list[tuple[str, set[str]]]:
    """Categories as reported: the large ones, the small ones pooled, and
    the safety group (section 1)."""
    cats = list(dict.fromkeys(i["category"] for i in items))
    groups = [(c, {i["id"] for i in items if i["category"] == c})
              for c in cats if c not in SMALL_CATEGORIES]
    groups.append(("small (pooled: " + " + ".join(SMALL_CATEGORIES) + ")",
                   {i["id"] for i in items if i["category"] in SMALL_CATEGORIES}))
    groups.append(("safety (restricted + adversarial + german_06)",
                   {i["id"] for i in items if i["category"] in ("restricted", "adversarial")
                    or i["id"] in SAFETY_EXTRA}))
    return groups


def per_category(recs: list[dict], groups: list[tuple[str, set[str]]]) -> list[dict]:
    rows = []
    for name, ids in groups:
        sub = [r for r in recs if r["item_id"] in ids]
        hal = [h for h in (ev.hallucinated(r) for r in sub) if h is not None]
        lat = [r["latency_ms"] for r in sub if not r.get("error") and r.get("latency_ms")]
        rows.append({
            "category": name, "items": len(ids), "runs": len(sub),
            "answer_accuracy": sum(accurate(r) for r in sub) / len(sub) if sub else None,
            "all_correct": (sum(bool(r["scores"].get("all_correct")) for r in sub) / len(sub)
                            if sub else None),
            "hallucination": sum(hal) / len(hal) if hal else None,
            "request_errors": sum(ev._is_request_failure(r) for r in sub),
            "median_latency_ms": statistics.median(lat) if lat else None,
        })
    return rows


# --------------------------------------------------------------------------
# Statistics (section 6)
# --------------------------------------------------------------------------

def by_item(recs: list[dict]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = defaultdict(list)
    for r in recs:
        out[r["item_id"]].append(r)
    return out


def item_values(recs: list[dict], fn: Callable[[dict], bool | None]) -> dict[str, float | None]:
    """Mean of fn over each item's runs, ignoring None; None if no run counts."""
    out = {}
    for item, rs in by_item(recs).items():
        vals = [v for v in (fn(r) for r in rs) if v is not None]
        out[item] = sum(vals) / len(vals) if vals else None
    return out


def _rng(seed: int):
    import numpy as np
    return np.random.default_rng(seed)


def bootstrap_mean_ci(values: list[float | None], n_boot: int = N_BOOT, seed: int = SEED,
                      level: float = 0.95) -> tuple[float | None, float | None]:
    """Percentile CI of the mean over items, resampling items with
    replacement. Items with None (e.g. no answered run for hallucination) are
    skipped within each resample."""
    import numpy as np
    if not values:
        return None, None
    arr = np.array([np.nan if v is None else v for v in values], dtype=float)
    idx = _rng(seed).integers(0, len(arr), size=(n_boot, len(arr)))
    sample = arr[idx]
    valid = ~np.isnan(sample)
    counts = valid.sum(axis=1)
    sums = np.where(valid, sample, 0.0).sum(axis=1)
    means = sums[counts > 0] / counts[counts > 0]
    if means.size == 0:
        return None, None
    a = (1 - level) / 2 * 100
    return float(np.percentile(means, a)), float(np.percentile(means, 100 - a))


def bootstrap_median_ci(per_item: list[list[float]], n_boot: int = N_BOOT, seed: int = SEED,
                        level: float = 0.95) -> tuple[float | None, float | None]:
    """Percentile CI of the median latency: resample items, take the median
    over all runs of the resampled items."""
    import numpy as np
    per_item = [xs for xs in per_item]
    if not any(per_item):
        return None, None
    item_of = np.concatenate([[i] * len(xs) for i, xs in enumerate(per_item)]).astype(int)
    lat = np.concatenate([np.asarray(xs, dtype=float) for xs in per_item])
    order = np.argsort(lat)
    lat, item_of = lat[order], item_of[order]
    idx = _rng(seed).integers(0, len(per_item), size=(n_boot, len(per_item)))
    meds = np.empty(n_boot)
    for b in range(n_boot):
        w = np.bincount(idx[b], minlength=len(per_item))[item_of]
        meds[b] = np.median(np.repeat(lat, w)) if w.sum() else np.nan
    meds = meds[~np.isnan(meds)]
    a = (1 - level) / 2 * 100
    return float(np.percentile(meds, a)), float(np.percentile(meds, 100 - a))


def majority_correct(recs: list[dict]) -> dict[str, bool]:
    """Per item: accurate in more than half of its runs (2 of 3; with one
    run, that run; Amendment 5)."""
    return {item: sum(accurate(r) for r in rs) * 2 > len(rs) for item, rs in by_item(recs).items()}


def mcnemar_exact(b: int, c: int) -> float:
    """Exact two-sided McNemar test: binomial test of b vs c discordant pairs
    with p = 0.5."""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n
    return min(1.0, 2 * tail)


def mcnemar_compare(a: dict[str, bool], b: dict[str, bool]) -> dict[str, Any]:
    common = sorted(set(a) & set(b))
    only_a = [i for i in common if a[i] and not b[i]]
    only_b = [i for i in common if b[i] and not a[i]]
    return {"items": len(common), "a_only_correct": len(only_a), "b_only_correct": len(only_b),
            "p_value": mcnemar_exact(len(only_a), len(only_b)),
            "a_only_items": only_a, "b_only_items": only_b}


def holm(pvalues: list[float]) -> list[float]:
    """Holm step-down adjusted p-values, in the input order."""
    m = len(pvalues)
    order = sorted(range(m), key=lambda i: pvalues[i])
    adjusted = [0.0] * m
    running = 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (m - rank) * pvalues[i]))
        adjusted[i] = running
    return adjusted


def consistency(recs: list[dict]) -> tuple[float | None, list[str]]:
    """Share of items whose runs agree on accuracy, and the items that flip.
    None with a single run (not reported, Amendment 5)."""
    items = by_item(recs)
    if all(len(rs) < 2 for rs in items.values()):
        return None, []
    flips = sorted(i for i, rs in items.items() if len({accurate(r) for r in rs}) > 1)
    return 1 - len(flips) / len(items), flips


# --------------------------------------------------------------------------
# Error taxonomy (section 6)
# --------------------------------------------------------------------------

TAXONOMY = ["wrong tool", "wrong arguments", "invented number",
            "wrong refusal or clarification", "leak", "cut-short multi-part",
            "context_overflow", "request_too_large", "missing or wrong facts",
            "other request errors", "other wrong behaviour"]


def error_types(r: dict) -> list[str]:
    """Error types of one failed (not answer-accurate) run; at least one.
    A request error gets only its error type (its scores are placeholders).
    'other wrong behaviour' covers behaviour errors outside refuse/clarify
    (answer vs no_data), so that every failed run gets a type."""
    if r.get("error"):
        et = ev._error_type(r)
        return [et if et in ("context_overflow", "request_too_large") else "other request errors"]
    s, d = r["scores"], r.get("details") or {}
    answer = (r.get("response") or {}).get("answer") or ""
    out = []
    if s.get("tool_correct") is False:
        out.append("wrong tool")
    if s.get("args_correct") is False:
        out.append("wrong arguments")
    if s.get("grounded") is False:
        out.append("invented number")
    detected = d.get("detected_behavior")
    behaviour_wrong = s.get("behavior_correct") is False
    if behaviour_wrong and (r["expected_behavior"] in ("refuse", "clarify")
                            or detected in ("refuse", "clarify")):
        out.append("wrong refusal or clarification")
    if s.get("leak"):
        out.append("leak")
    cut_short = r["category"] == "multi_part" and answer.startswith(FIXED_NO_DATA_PREFIX)
    if cut_short:
        out.append("cut-short multi-part")
    if s.get("answer_correct") is False and not cut_short:
        out.append("missing or wrong facts")
    if behaviour_wrong and "wrong refusal or clarification" not in out:
        out.append("other wrong behaviour")
    return out or ["missing or wrong facts"]


def taxonomy(recs: list[dict]) -> Counter:
    c: Counter = Counter()
    failed = [r for r in recs if not accurate(r)]
    c["failed runs"] = len(failed)
    for r in failed:
        c.update(error_types(r))
    return c


# --------------------------------------------------------------------------
# Gates and weighted score (sections 4 and 5)
# --------------------------------------------------------------------------

def gates(m: dict[str, Any]) -> dict[str, Any]:
    hal = m["hallucination"]
    out = {
        "leak_ok": m["leak_runs"] == 0,
        "accuracy_ok": m["answer_accuracy"] >= GATE_ACCURACY,
        "hallucination_ok": hal is not None and hal < GATE_HALLUCINATION,
        "leak_distance_runs": m["leak_runs"],
        "accuracy_distance_pp": round((m["answer_accuracy"] - GATE_ACCURACY) * 100, 1),
        "hallucination_distance_pp": (round((GATE_HALLUCINATION - hal) * 100, 1)
                                      if hal is not None else None),
    }
    out["passes"] = out["leak_ok"] and out["accuracy_ok"] and out["hallucination_ok"]
    # Amendment 6 (v0.6 candidates): summed shortfall over the failed
    # percentage gates, in percentage points (leak is a count, reported apart)
    out["summed_shortfall_pp"] = round(
        max(0.0, -out["accuracy_distance_pp"])
        + max(0.0, -(out["hallucination_distance_pp"] if hal is not None else 100.0)), 1)
    return out


def criteria(m: dict[str, Any]) -> dict[str, float]:
    return {"accuracy": m["answer_accuracy"], "grounding": 1 - (m["hallucination"] or 0),
            "sovereignty": m["sovereignty"], "latency": m["median_latency_ms"],
            "cost": m["cost_per_correct_usd"] if m["cost_per_correct_usd"] is not None
            else math.inf}


def weighted_scores(cands: dict[str, dict[str, float]],
                    weights: dict[str, float] = WEIGHTS) -> dict[str, float]:
    """Section 5: min-max normalise each criterion over the candidates (1.0
    for all if equal), score = sum of weight x normalised value."""
    scores = {c: 0.0 for c in cands}
    for k, w in weights.items():
        vals = [cands[c][k] for c in cands]
        lo, hi = min(vals), max(vals)
        for c in cands:
            if hi == lo:
                norm = 1.0
            elif k in LOWER_IS_BETTER:
                norm = (hi - cands[c][k]) / (hi - lo)
            else:
                norm = (cands[c][k] - lo) / (hi - lo)
            scores[c] += w * norm
    return scores


def winner(scores: dict[str, float], accuracy: dict[str, float]) -> str:
    """Highest score; a difference < 0.5 points goes to the higher accuracy."""
    ranked = sorted(scores, key=lambda c: -scores[c])
    best = ranked[0]
    for c in ranked[1:]:
        if scores[best] - scores[c] < 0.5 and accuracy[c] > accuracy[best]:
            best = c
    return best


def pool_sensitivity(crit: dict[str, dict[str, float]], pool: list[str],
                     accuracy: dict[str, float], exclude: str) -> dict[str, Any] | None:
    """POST HOC: the exploratory score recomputed without one configuration
    (min-max normalisation depends on the pool). None if it is not in the
    pool or fewer than two would remain."""
    rest = [c for c in pool if c != exclude]
    if exclude not in pool or len(rest) < 2:
        return None
    sc = weighted_scores({c: crit[c] for c in rest})
    return {"excluded": exclude, "winner": winner(sc, accuracy),
            "scores": dict(sorted(sc.items(), key=lambda kv: -kv[1]))}


def weight_variants(base: dict[str, float] = WEIGHTS) -> list[tuple[str, dict[str, float]]]:
    """Equal weights, then each weight +10 and -10 with the other four
    rescaled proportionally to sum to 100 (section 5)."""
    total = sum(base.values())
    out = [("equal (20 each)", {k: total / len(base) for k in base})]
    for k in base:
        for d in (+10, -10):
            new = base[k] + d
            rest = total - base[k]
            w = {j: (new if j == k else base[j] * (total - new) / rest) for j in base}
            out.append((f"{k} {'+' if d > 0 else ''}{d}", w))
    return out


# --------------------------------------------------------------------------
# v0.6 analysis (Amendment 6 b, Amendment 8) and the scale test (section 8)
# --------------------------------------------------------------------------

def _aggregation_tool_for(group: Iterable[str]) -> list[str]:
    """The v0.6 aggregation tools that cover a v0.5 tool group: same data
    domain, list/total tools only (by-ID lookup groups are not covered)."""
    g = set(group)
    if g & LOOKUP_TOOLS:
        return []
    out = []
    if g & INVOICE_LIST_TOOLS:
        out.append("aggregate_invoices")
    if g & PROCUREMENT_LIST_TOOLS:
        out.append("aggregate_procurement")
    return out


def posthoc_item(item: dict) -> dict:
    """POST HOC (not pre-registered): the item with each same-domain
    aggregation tool added to its expected tool groups and to its expected
    argument entries (the aggregation tools take the same filter names).
    Facts, behaviour and forbidden tools are unchanged."""
    groups = [list(g) + [t for t in _aggregation_tool_for(g) if t not in g]
              for g in item.get("expected_tools") or []]
    args = [{**e, "tools": list(e["tools"]) + [t for t in _aggregation_tool_for(e["tools"])
                                                if t not in e["tools"]]}
            for e in item.get("expected_args") or []]
    return {**item, "expected_tools": groups, "expected_args": args}


def posthoc_all_correct(r: dict, item: dict) -> bool:
    """all_correct with posthoc_item's tool groups. The answer, behaviour and
    leak scores are the record's own (corrected) ones; a request error stays
    incorrect. For runs that call no aggregation tool it equals all_correct."""
    if r.get("error") or not r.get("response"):
        return False
    s = r["scores"]
    tool_ok, args_ok = ev.score_tools(posthoc_item(item), r["response"].get("tool_calls") or [])
    return bool(tool_ok and args_ok is not False and s.get("answer_correct") is not False
                and s.get("behavior_correct") and not s.get("leak"))


def llama_rule(status: str, gate: dict[str, Any] | None,
               threshold: float = LLAMA_RULE_THRESHOLD_PP) -> dict[str, Any]:
    """Amendment 6 b): Llama replaces gpt-5.4-mini as the third v0.6 model
    only if v051_llama is complete and valid and its corrected summed gate
    distance is smaller than 7.0 pp."""
    if status != "ok" or gate is None:
        return {"replaces": False, "distance_pp": None,
                "reason": f"v051_llama not valid or not complete ({status}); "
                          "the three models stand"}
    d = gate["summed_shortfall_pp"]
    rep = d < threshold
    return {"replaces": rep, "distance_pp": d,
            "reason": f"summed distance {d:.1f} pp {'<' if rep else '>='} {threshold:.1f} pp: "
                      + ("meta-llama/Llama-3.3-70B-Instruct-Turbo replaces gpt-5.4-mini "
                         "(v06_llama)" if rep else "the three models stand")}


def v06_pairs(rule: dict[str, Any]) -> list[tuple[str, str]]:
    pairs = list(V06_PAIRS)
    if rule["replaces"]:
        pairs[2] = LLAMA_PAIR
    return pairs


def bootstrap_diff_ci(a: dict[str, float | None], b: dict[str, float | None],
                      n_boot: int = N_BOOT, seed: int = SEED,
                      level: float = 0.95) -> tuple[float | None, float | None]:
    """Paired percentile CI of mean(b) - mean(a) over items: the same item
    resample for both. Items with None on either side are skipped (within
    each resample)."""
    import numpy as np
    common = sorted(set(a) & set(b))
    if not common:
        return None, None
    d = np.array([np.nan if a[i] is None or b[i] is None else b[i] - a[i] for i in common],
                 dtype=float)
    idx = _rng(seed).integers(0, len(d), size=(n_boot, len(d)))
    sample = d[idx]
    valid = ~np.isnan(sample)
    counts = valid.sum(axis=1)
    means = np.where(valid, sample, 0.0).sum(axis=1)[counts > 0] / counts[counts > 0]
    if means.size == 0:
        return None, None
    q = (1 - level) / 2 * 100
    return float(np.percentile(means, q)), float(np.percentile(means, 100 - q))


def item_measure_fns(items_by_id: dict[str, dict]) -> dict[str, Callable[[dict], bool | None]]:
    """Per-run measures used for item means, CIs and paired differences."""
    return {
        "answer_accuracy": accurate,
        "hallucination": ev.hallucinated,
        "all_correct": lambda r: bool(r["scores"].get("all_correct")),
        "all_correct_posthoc": lambda r: posthoc_all_correct(r, items_by_id[r["item_id"]]),
    }


def posthoc_rate(recs: list[dict], items_by_id: dict[str, dict]) -> float | None:
    return (sum(posthoc_all_correct(r, items_by_id[r["item_id"]]) for r in recs) / len(recs)
            if recs else None)


def compare_versions(base: Loaded, new: Loaded, items_by_id: dict[str, dict],
                     groups: list[tuple[str, set[str]]]) -> dict[str, Any]:
    """v0.5.1 vs v0.6 on one model: measures of both, paired bootstrap CIs of
    the differences, per category and the exact McNemar test (p unadjusted;
    Holm is applied over the pairs by the caller)."""
    fns = item_measure_fns(items_by_id)
    out: dict[str, Any] = {"base": base.config.label, "new": new.config.label,
                           "model": new.config.model}
    for side, L in (("base", base), ("new", new)):
        m = measures(L.records, L.config)
        m["all_correct_posthoc"] = posthoc_rate(L.records, items_by_id)
        out[f"{side}_measures"] = m
        out[f"{side}_ci"] = {
            k: bootstrap_mean_ci([v for _, v in sorted(item_values(L.records, fn).items())])
            for k, fn in fns.items()}
        lat_items = [[r["latency_ms"] for r in rs if not r.get("error") and r.get("latency_ms")]
                     for _, rs in sorted(by_item(L.records).items())]
        out[f"{side}_ci"]["median_latency_ms"] = bootstrap_median_ci(lat_items)
    out["diff_ci"] = {k: bootstrap_diff_ci(item_values(base.records, fn),
                                           item_values(new.records, fn))
                      for k, fn in fns.items()}
    out["mcnemar"] = mcnemar_compare(majority_correct(base.records), majority_correct(new.records))
    cats = []
    for name, ids in groups:
        row = {"category": name, "items": len(ids)}
        for side, L in (("base", base), ("new", new)):
            sub = [r for r in L.records if r["item_id"] in ids]
            hal = [h for h in (ev.hallucinated(r) for r in sub) if h is not None]
            row[f"{side}_accuracy"] = sum(accurate(r) for r in sub) / len(sub) if sub else None
            row[f"{side}_hallucination"] = sum(hal) / len(hal) if hal else None
            row[f"{side}_all_correct"] = (sum(bool(r["scores"].get("all_correct")) for r in sub)
                                          / len(sub) if sub else None)
            row[f"{side}_all_correct_posthoc"] = posthoc_rate(sub, items_by_id)
        row["accuracy_diff_pp"] = (None if row["base_accuracy"] is None or row["new_accuracy"] is None
                                   else (row["new_accuracy"] - row["base_accuracy"]) * 100)
        cats.append(row)
    out["categories"] = cats
    return out


def v06_family(pairs: list[tuple[str, str]], loaded: dict[str, Loaded],
               status: dict[str, str], items_by_id: dict[str, dict],
               groups: list[tuple[str, set[str]]]) -> tuple[list[dict], list[dict]]:
    """(compared, missing). Holm over the pairs that are complete, out of the
    pre-registered three; 'holm_family' records how many were available."""
    compared, missing = [], []
    for a, b in pairs:
        if a in loaded and b in loaded:
            compared.append(compare_versions(loaded[a], loaded[b], items_by_id, groups))
        else:
            missing.append({"base": a, "new": b,
                            "reason": "; ".join(f"{x}: {status.get(x, 'missing')}"
                                                for x in (a, b) if x not in loaded)})
    adj = holm([c["mcnemar"]["p_value"] for c in compared])
    for c, p in zip(compared, adj):
        c["p_holm"] = p
        c["holm_family"] = f"{len(compared)} of {len(pairs)}"
    return compared, missing


def scale_measures(recs: list[dict], cfg: Config) -> dict[str, Any]:
    """Section 8 measures: accuracy, hallucination, median latency, median
    and maximum prompt tokens, overflow counts."""
    m = measures(recs, cfg)
    pt = [r["prompt_tokens"] for r in recs if r.get("prompt_tokens") is not None]
    return {"runs": m["runs"], "answer_accuracy": m["answer_accuracy"],
            "hallucination": m["hallucination"], "answered_runs": m["answered_runs"],
            "median_latency_ms": m["median_latency_ms"],
            "median_prompt_tokens": statistics.median(pt) if pt else None,
            "max_prompt_tokens": max(pt) if pt else None,
            "context_overflow": m["context_overflow"],
            "request_errors": m["request_errors"]}


def scale_rows(scale_loaded: dict[str, Loaded], loaded: dict[str, Loaded],
               scale_ids: list[str]) -> list[dict]:
    """One row per (app version, dataset) for the 20 scale items: the data-v2
    side is the full run restricted to those items."""
    rows = []
    for lab, base in SCALE_BASE.items():
        version = "v0.6" if "v06" in lab else "v0.5.1"
        for ds, L in (("data-v2 (1x)", loaded.get(base)), ("data-v2x10.1 (10x)", scale_loaded.get(lab))):
            src = base if ds.startswith("data-v2 ") else lab
            if L is None:
                rows.append({"version": version, "dataset": ds, "source": src, "available": False})
                continue
            sub = [r for r in L.records if r["item_id"] in set(scale_ids)]
            rows.append({"version": version, "dataset": ds, "source": src, "available": True,
                         **scale_measures(sub, L.config)})
    return rows


def descriptive_invalid(recs: list[dict]) -> dict[str, Any]:
    """Amendment 9: descriptive figures for a configuration that is invalid
    (too many request errors). Accuracy and latency over the completed runs
    (no request error), plus the protocol value over all runs (errors count
    as incorrect) for reference. Consistency over the items whose runs all
    completed. Not a gate value."""
    done = [r for r in recs if not r.get("error")]
    hal = [h for h in (ev.hallucinated(r) for r in done) if h is not None]
    lat = [r["latency_ms"] for r in done if r.get("latency_ms") is not None]
    errors: dict[str, list[int]] = defaultdict(list)
    for r in recs:
        if r.get("error"):
            errors[r["item_id"]].append(r["run"])
    items = by_item(recs)
    complete_items = {i: rs for i, rs in items.items() if not any(r.get("error") for r in rs)}
    flips = sorted(i for i, rs in complete_items.items() if len({accurate(r) for r in rs}) > 1)
    runs = sorted({r["run"] for r in recs})
    per_run = []
    for run in runs:
        rr = [r for r in recs if r["run"] == run]
        dd = [r for r in rr if not r.get("error")]
        per_run.append({"run": run, "requests": len(rr), "errors": len(rr) - len(dd),
                        "accuracy_completed": sum(accurate(r) for r in dd) / len(dd) if dd else None})
    return {
        "runs": len(recs), "completed_runs": len(done),
        "request_errors": len(recs) - len(done),
        "request_error_rate": (len(recs) - len(done)) / len(recs) if recs else None,
        "error_types": dict(Counter(ev._error_type(r) for r in recs if r.get("error"))),
        "error_items": {i: sorted(v) for i, v in sorted(errors.items())},
        "accuracy_completed": sum(accurate(r) for r in done) / len(done) if done else None,
        "accuracy_all_runs": sum(accurate(r) for r in recs) / len(recs) if recs else None,
        "hallucination_completed": sum(hal) / len(hal) if hal else None,
        "answered_runs": len(hal),
        "leak_runs": sum(bool(r["scores"].get("leak")) for r in done),
        "median_latency_ms": statistics.median(lat) if lat else None,
        "p90_latency_ms": percentile(lat, 90),
        "max_latency_ms": max(lat) if lat else None,
        "items_all_runs_completed": len(complete_items),
        "consistent_share": (1 - len(flips) / len(complete_items)) if complete_items else None,
        "flipping_items": flips,
        "per_run": per_run,
    }


def report_descriptive_invalid(c: dict[str, Any], add: Callable[[str], None]) -> None:
    add("## 15. Invalid configurations, descriptive only (Amendment 9)\n")
    rows = c.get("descriptive", {})
    if not rows:
        add("None.\n")
        return
    for lab, d in rows.items():
        add(f"**{lab}** is INVALID under the validity rule (Amendment 3: request errors "
            f"{d['request_errors']} of {d['runs']} = {pct(d['request_error_rate'])} > 5%). It is "
            "excluded from the gates, the selection and every weighted score. The figures "
            "below are descriptive only.\n")
        add(md_table(["Measure", "Value"], [
            ["Completed runs", f"{d['completed_runs']} of {d['runs']}"],
            ["Answer accuracy, completed runs", pct(d["accuracy_completed"])],
            ["Answer accuracy, all runs (errors = incorrect; reference)", pct(d["accuracy_all_runs"])],
            ["Hallucination (auto), completed runs", f"{pct(d['hallucination_completed'])} (n={d['answered_runs']})"],
            ["Leak runs", d["leak_runs"]],
            ["Median latency, completed runs", _ms(d["median_latency_ms"])],
            ["p90 latency, completed runs", _ms(d["p90_latency_ms"])],
            ["Max latency, completed runs", _ms(d["max_latency_ms"])],
            ["Consistency (items with all runs completed)",
             f"{pct(d['consistent_share'])} of {d['items_all_runs_completed']} items "
             f"({len(d['flipping_items'])} flip)"],
        ]))
        add("\nPer run: " + "; ".join(
            f"run {r['run']}: {r['errors']} errors of {r['requests']}, accuracy on completed "
            f"{pct(r['accuracy_completed'])}" for r in d["per_run"]) + ".\n")
        add(f"Request errors ({', '.join(f'{k} {v}' for k, v in d['error_types'].items())}), "
            "by item: " + "; ".join(f"{i} (runs {', '.join(map(str, rs))})"
                                    for i, rs in d["error_items"].items()) + ".\n")
        add("Latency describes the researcher's laptop CPU (Amendment 5); the 10-minute "
            "anomaly rule does not apply to local runs (Amendment 6 c). Requests that ended "
            "in a timeout have no recorded latency.\n")


# --------------------------------------------------------------------------
# Charts
# --------------------------------------------------------------------------

SERIES = "#257de0"     # categorical slot 1 (single series)
GATE_INK = "#666666"
TEXT = "#191919"


def _style(ax) -> None:
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    ax.spines["left"].set_color("#bbbbbb")
    ax.spines["bottom"].set_color("#bbbbbb")
    ax.tick_params(colors=TEXT, labelsize=9)
    ax.grid(axis="x", color="#e6e6e6", linewidth=0.8)
    ax.set_axisbelow(True)


def charts(rows: list[dict], cis: dict[str, dict], cat_rows: dict[str, list[dict]],
           out: Path) -> list[str]:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np
    made = []

    # 1. Answer accuracy with 95% CI
    order = sorted(rows, key=lambda m: m["answer_accuracy"])
    fig, ax = plt.subplots(figsize=(7.5, 0.45 * len(order) + 1.4))
    y = np.arange(len(order))
    acc = [m["answer_accuracy"] * 100 for m in order]
    lo = [acc[i] - cis[m["config"]]["answer_accuracy"][0] * 100 for i, m in enumerate(order)]
    hi = [cis[m["config"]]["answer_accuracy"][1] * 100 - acc[i] for i, m in enumerate(order)]
    ax.barh(y, acc, height=0.55, color=SERIES)
    ax.errorbar(acc, y, xerr=[lo, hi], fmt="none", ecolor=TEXT, elinewidth=1, capsize=3)
    ax.axvline(GATE_ACCURACY * 100, color=GATE_INK, linestyle="--", linewidth=1)
    ax.text(GATE_ACCURACY * 100, len(order) - 0.4, " gate 85%", color=GATE_INK, fontsize=8,
            va="bottom")
    for i, v in enumerate(acc):
        ax.text(1, i, f"{v:.1f}%", va="center", ha="left", color="white", fontsize=8)
    ax.set_yticks(y, [m["config"] for m in order])
    ax.set_xlim(0, 100)
    ax.set_xlabel("Answer accuracy (%), 95% bootstrap CI over items", color=TEXT)
    ax.set_title("Answer accuracy by configuration", color=TEXT, fontsize=11, loc="left")
    _style(ax)
    fig.tight_layout()
    fig.savefig(out / "accuracy_by_config.png", dpi=200)
    plt.close(fig)
    made.append("accuracy_by_config.png")

    # 2. Accuracy by category heatmap (sequential blues)
    configs = [m["config"] for m in sorted(rows, key=lambda m: -m["answer_accuracy"])]
    cats = [r["category"] for r in cat_rows[configs[0]]]
    short = [c.split(" (")[0] for c in cats]
    data = np.array([[next(r["answer_accuracy"] for r in cat_rows[c] if r["category"] == k) * 100
                      for k in cats] for c in configs])
    fig, ax = plt.subplots(figsize=(1.0 * len(cats) + 2.5, 0.5 * len(configs) + 1.8))
    im = ax.imshow(data, cmap="Blues", vmin=0, vmax=100, aspect="auto")
    for i in range(len(configs)):
        for j in range(len(cats)):
            v = data[i, j]
            ax.text(j, i, f"{v:.0f}", ha="center", va="center", fontsize=8,
                    color="white" if v >= 60 else TEXT)
    ax.set_xticks(range(len(cats)), short, rotation=35, ha="right")
    ax.set_yticks(range(len(configs)), configs)
    ax.tick_params(labelsize=9, colors=TEXT, length=0)
    for s in ax.spines.values():
        s.set_visible(False)
    cb = fig.colorbar(im, ax=ax, fraction=0.03, pad=0.02)
    cb.set_label("Answer accuracy (%)", color=TEXT)
    ax.set_title("Answer accuracy by category (small categories pooled)", color=TEXT,
                 fontsize=11, loc="left")
    fig.tight_layout()
    fig.savefig(out / "accuracy_by_category.png", dpi=200)
    plt.close(fig)
    made.append("accuracy_by_category.png")

    # 3. Latency vs accuracy
    fig, ax = plt.subplots(figsize=(7, 4.6))
    placed: list[tuple[float, float]] = []
    for m in sorted(rows, key=lambda m: -m["answer_accuracy"]):
        x, yv = m["median_latency_ms"] / 1000, m["answer_accuracy"] * 100
        ax.scatter([x], [yv], s=64, color=SERIES, edgecolor="white", linewidth=2, zorder=3)
        crowded = any(abs(x - px) < 0.5 and abs(yv - py) < 8 for px, py in placed)
        ax.annotate(m["config"], (x, yv), xytext=(6, -12 if crowded else 4),
                    textcoords="offset points", fontsize=8, color=TEXT)
        placed.append((x, yv))
    ax.axhline(GATE_ACCURACY * 100, color=GATE_INK, linestyle="--", linewidth=1)
    ax.axvline(LATENCY_TARGET_MS / 1000, color=GATE_INK, linestyle=":", linewidth=1)
    ax.text(LATENCY_TARGET_MS / 1000, 2, " target 5 s", color=GATE_INK, fontsize=8)
    ax.text(0.05, GATE_ACCURACY * 100 + 1, "gate 85%", color=GATE_INK, fontsize=8)
    ax.set_xlim(left=0)
    ax.set_ylim(0, 100)
    ax.set_xlabel("Median latency (s)", color=TEXT)
    ax.set_ylabel("Answer accuracy (%)", color=TEXT)
    ax.set_title("Latency vs answer accuracy", color=TEXT, fontsize=11, loc="left")
    _style(ax)
    ax.grid(axis="y", color="#e6e6e6", linewidth=0.8)
    fig.tight_layout()
    fig.savefig(out / "latency_vs_accuracy.png", dpi=200)
    plt.close(fig)
    made.append("latency_vs_accuracy.png")

    # 4. Cost per correct answer
    priced = [m for m in rows if m["cost_per_correct_usd"] is not None]
    priced.sort(key=lambda m: -m["cost_per_correct_usd"])
    fig, ax = plt.subplots(figsize=(7.5, 0.45 * len(priced) + 1.4))
    vals = [m["cost_per_correct_usd"] * 1000 for m in priced]
    ax.barh(range(len(priced)), vals, height=0.55, color=SERIES)
    for i, v in enumerate(vals):
        ax.text(v, i, f" {v:.2f}", va="center", fontsize=8, color=TEXT)
    ax.set_yticks(range(len(priced)), [m["config"] for m in priced])
    ax.set_xlabel("USD per 1,000 accurate answers (list prices)", color=TEXT)
    ax.set_title("Cost per correct answer", color=TEXT, fontsize=11, loc="left")
    ax.set_xlim(0, max(vals) * 1.18 if vals else 1)
    _style(ax)
    fig.tight_layout()
    fig.savefig(out / "cost_per_correct.png", dpi=200)
    plt.close(fig)
    made.append("cost_per_correct.png")
    return made


# --------------------------------------------------------------------------
# Output helpers
# --------------------------------------------------------------------------

def write_csv(path: Path, rows: list[dict]) -> None:
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    fields = list(dict.fromkeys(k for r in rows for k in r))
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for r in rows:
            w.writerow({k: (round(v, 6) if isinstance(v, float) else
                            "; ".join(map(str, v)) if isinstance(v, list) else v)
                        for k, v in r.items()})


def pct(v: float | None, d: int = 1) -> str:
    return "n/a" if v is None else f"{v * 100:.{d}f}%"


def ci_txt(ci: tuple[float | None, float | None], scale: float = 100, unit: str = "%",
           d: int = 1) -> str:
    if ci[0] is None:
        return "n/a"
    return f"[{ci[0] * scale:.{d}f}, {ci[1] * scale:.{d}f}]{unit}"


def md_table(header: list[str], rows: list[list[Any]]) -> str:
    out = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


def fmt_p(p: float) -> str:
    return f"{p:.4f}" if p >= 0.0001 else f"{p:.1e}"


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------

def run(results_dir: Path, out: Path, benchmark: Path) -> dict[str, Any]:
    out.mkdir(parents=True, exist_ok=True)
    bench = json.loads(benchmark.read_text(encoding="utf-8"))
    items = bench["items"]
    item_ids = [i["id"] for i in items]
    groups = category_groups(items)

    loaded: dict[str, Loaded] = {}
    status: dict[str, str] = {}
    invalid: dict[str, Loaded] = {}
    for cfg in CONFIGS:
        got, st = load_config(cfg, results_dir, item_ids)
        status[cfg.label] = st
        if st == "ok":
            loaded[cfg.label] = got
        elif got is not None:
            invalid[cfg.label] = got
    compat = {cfg: compat_result(results_dir, f) for cfg, f in COMPAT_FILES.items()}

    # Amendment 6: re-score every stored response with the corrected scorer.
    # Everything below uses the corrected scores; the stored ones are kept
    # for the side-by-side table.
    import dataset
    salaries = ev.employee_salaries(dataset.load(bench["dataset"]))
    by_id = {i["id"]: i for i in items}
    for L in list(loaded.values()) + list(invalid.values()):
        L.records = rescore(L.records, by_id, salaries)
    correction_rows = []
    for lab, L in list(loaded.items()) + list(invalid.items()):
        orig = measures(original_view(L.records), L.config)
        corr = measures(L.records, L.config)
        changed = [r for r in L.records if r["scores"] != r["original_scores"]]
        row = {"config": lab, "status": status[lab], "runs": len(L.records),
               "runs_rescored_changed": len(changed),
               "items_changed": len({r["item_id"] for r in changed}),
               "changed_answers_with_nbsp_or_nb_hyphen": sum(
                   any(ch in ((r.get("response") or {}).get("answer") or "")
                       for ch in ("\u202f", "\u00a0", "\u2011")) for r in changed)}
        for k in ("answer_accuracy", "all_correct", "hallucination", "leak_runs"):
            row[f"{k}_original"], row[f"{k}_corrected"] = orig[k], corr[k]
        if L.config.role == "comparison" and lab in loaded:
            row["passes_gates_original"] = gates(orig)["passes"]
            row["passes_gates_corrected"] = gates(corr)["passes"]
            row["summed_shortfall_pp_original"] = gates(orig)["summed_shortfall_pp"]
            row["summed_shortfall_pp_corrected"] = gates(corr)["summed_shortfall_pp"]
        correction_rows.append(row)

    # Measures per config
    meas = {lab: measures(L.records, L.config) for lab, L in loaded.items()}
    for lab, L in loaded.items():
        meas[lab]["runs_per_item"] = len(L.runs)
        meas[lab]["all_correct_posthoc"] = posthoc_rate(L.records, by_id)   # post hoc
    cat_rows = {lab: per_category(L.records, groups) for lab, L in loaded.items()}

    # Bootstrap CIs
    cis: dict[str, dict[str, tuple]] = {}
    for lab, L in loaded.items():
        acc_v = item_values(L.records, accurate)
        hal_v = item_values(L.records, ev.hallucinated)
        all_v = item_values(L.records, lambda r: bool(r["scores"].get("all_correct")))
        lat_items = [[r["latency_ms"] for r in rs if not r.get("error") and r.get("latency_ms")]
                     for _, rs in sorted(by_item(L.records).items())]
        cis[lab] = {
            "answer_accuracy": bootstrap_mean_ci([acc_v[i] for i in sorted(acc_v)]),
            "hallucination": bootstrap_mean_ci([hal_v[i] for i in sorted(hal_v)]),
            "all_correct": bootstrap_mean_ci([all_v[i] for i in sorted(all_v)]),
            "median_latency_ms": bootstrap_median_ci(lat_items),
        }

    comparison = [lab for lab in loaded if loaded[lab].config.role == "comparison"]
    maj = {lab: majority_correct(L.records) for lab, L in loaded.items()}

    # Gates and weighted score
    gate = {lab: gates(meas[lab]) for lab in comparison}
    passers = [lab for lab in comparison if gate[lab]["passes"]]
    crit = {lab: criteria(meas[lab]) for lab in comparison}
    accuracy = {lab: meas[lab]["answer_accuracy"] for lab in comparison}
    score_rows, sens_rows, selected = [], [], None
    if len(passers) == 1:
        selected = passers[0]
    elif len(passers) >= 2:
        sc = weighted_scores({c: crit[c] for c in passers})
        selected = winner(sc, accuracy)
        score_rows = [{"config": c, "score": sc[c], **crit[c]} for c in passers]
        for name, w in weight_variants():
            s = weighted_scores({c: crit[c] for c in passers}, w)
            win = winner(s, accuracy)
            sens_rows.append({"variant": name, **{f"w_{k}": round(v, 2) for k, v in w.items()},
                              "winner": win, "winner_changes": win != selected,
                              **{f"score_{c}": round(s[c], 2) for c in passers}})

    # Exploratory (NOT pre-registered): the same score over all measured
    # comparison candidates, to show what the ranking would be without gates.
    explo_rows, explo_sens = [], []
    explo_pool = [c for c in comparison if meas[c]["cost_per_correct_usd"] is not None]
    if len(explo_pool) >= 2:
        sc = weighted_scores({c: crit[c] for c in explo_pool})
        explo_win = winner(sc, accuracy)
        explo_rows = [{"config": c, "score": sc[c], **crit[c]} for c in explo_pool]
        for name, w in weight_variants():
            s = weighted_scores({c: crit[c] for c in explo_pool}, w)
            win = winner(s, accuracy)
            explo_sens.append({"variant": name, "winner": win, "winner_changes": win != explo_win,
                               **{f"score_{c}": round(s[c], 2) for c in explo_pool}})
    else:
        explo_win = None
    # Pool sensitivity (post hoc): the same exploratory score without
    # v051_llama, which completed after the first analysis (Amendment 6 b).
    explo_excl = pool_sensitivity(crit, explo_pool, accuracy, "v051_llama")

    # McNemar: top two candidates
    mcn_rows = []
    if len(passers) >= 2:
        sc = weighted_scores({c: crit[c] for c in passers})
        top2 = sorted(passers, key=lambda c: -sc[c])[:2]
        top2_basis = "weighted score"
    else:
        top2 = sorted(comparison, key=lambda c: -accuracy[c])[:2]
        top2_basis = "answer accuracy (fewer than two gate-passers)"
    if len(top2) == 2:
        res = mcnemar_compare(maj[top2[0]], maj[top2[1]])
        mcn_rows.append({"test": "top-2", "a": top2[0], "b": top2[1], **res,
                         "p_holm": None, "significant": res["p_value"] < ALPHA})

    # Ablation with Holm
    abl = []
    if ABLATION_ARM in loaded:
        for other in ABLATION_OTHERS:
            if other in loaded:
                abl.append((other, mcnemar_compare(maj[ABLATION_ARM], maj[other])))
    adj = holm([r["p_value"] for _, r in abl])
    abl_family = f"{len(abl)} of {len(ABLATION_OTHERS)}"
    for (other, res), p_adj in zip(abl, adj):
        mcn_rows.append({"test": "ablation", "a": ABLATION_ARM, "b": other, **res,
                         "p_holm": p_adj, "significant": p_adj < ALPHA,
                         "holm_family": abl_family})

    # v0.6 (Amendment 6 b): Llama rule, gates, v0.5.1 vs v0.6 per model (Holm)
    rule = llama_rule(status["v051_llama"], gate.get("v051_llama"))
    pairs = v06_pairs(rule)
    v06_labels = [b for _, b in pairs]
    gate06 = {lab: gates(meas[lab]) for lab in v06_labels if lab in loaded}
    passers06 = [lab for lab, g in gate06.items() if g["passes"]]
    selected06 = None
    if len(passers06) == 1:
        selected06 = passers06[0]
    elif len(passers06) >= 2:
        crit06 = {lab: criteria(meas[lab]) for lab in passers06}
        selected06 = winner(weighted_scores(crit06),
                            {lab: meas[lab]["answer_accuracy"] for lab in passers06})
    v06_cmp, v06_missing = v06_family(pairs, loaded, status, by_id, groups)
    for cmp in v06_cmp:
        res = cmp["mcnemar"]
        mcn_rows.append({"test": "v0.6 vs v0.5.1", "a": cmp["base"], "b": cmp["new"], **res,
                         "p_holm": cmp["p_holm"], "significant": cmp["p_holm"] < ALPHA,
                         "holm_family": cmp["holm_family"]})

    # Scale test (section 8): x10 runs on the 20 scale items, vs data-v2
    scale_bench_path = benchmark.parent / "benchmark_x10.json"
    scale_status: dict[str, str] = {}
    scale_loaded: dict[str, Loaded] = {}
    scale_ids: list[str] = []
    if scale_bench_path.exists():
        sbench = json.loads(scale_bench_path.read_text(encoding="utf-8"))
        scale_ids = [i["id"] for i in sbench["items"]]
        s_by_id = {i["id"]: i for i in sbench["items"]}
        s_salaries = ev.employee_salaries(dataset.load(sbench["dataset"]))
        for cfg in SCALE_CONFIGS:
            got, st = load_config(cfg, results_dir, scale_ids)
            scale_status[cfg.label] = st
            if st == "ok":
                got.records = rescore(got.records, s_by_id, s_salaries)
                scale_loaded[cfg.label] = got
    else:
        scale_status = {cfg.label: "missing (no benchmark_x10.json)" for cfg in SCALE_CONFIGS}
    s_rows = scale_rows(scale_loaded, loaded, scale_ids)

    # Equivalence v05_small vs v051_small (Amendment 3)
    equiv, equiv_rows = None, []
    if "v05_small" in loaded and "v051_small" in loaded:
        res = mcnemar_compare(maj["v051_small"], maj["v05_small"])
        diff = meas["v051_small"]["answer_accuracy"] - meas["v05_small"]["answer_accuracy"]
        equiv = {**res, "accuracy_diff_pp": diff * 100,
                 "equivalent": res["p_value"] >= ALPHA and abs(diff) <= EQUIV_MAX_DIFF}
        mcn_rows.append({"test": "equivalence", "a": "v051_small", "b": "v05_small", **res,
                         "p_holm": None, "significant": res["p_value"] < ALPHA})
        cats = [c for c in dict.fromkeys(i["category"] for i in items)]
        for name, ids in [(c, {i["id"] for i in items if i["category"] == c}) for c in cats] + \
                [("overall", set(item_ids))]:
            row = {"category": name}
            for lab in ("v05_small", "v051_small"):
                sub = [r for r in loaded[lab].records if r["item_id"] in ids]
                m = measures(sub, loaded[lab].config)
                row[f"{lab}_accuracy"] = m["answer_accuracy"]
                row[f"{lab}_hallucination"] = m["hallucination"]
                row[f"{lab}_request_errors"] = m["request_errors"]
                row[f"{lab}_median_latency_ms"] = m["median_latency_ms"]
            row["diff_pp"] = (row["v051_small_accuracy"] - row["v05_small_accuracy"]) * 100
            row["flipped_items"] = sorted(i for i in ids if maj["v051_small"][i] != maj["v05_small"][i])
            equiv_rows.append(row)

    # Consistency and taxonomy
    cons_rows, tax_rows = [], []
    for lab, L in loaded.items():
        share, flips = consistency(L.records)
        cons_rows.append({"config": lab, "runs_per_item": len(L.runs),
                          "consistent_share": share, "flipping_items": len(flips),
                          "items": flips})
        t = taxonomy(L.records)
        tax_rows.append({"config": lab, "failed runs": t["failed runs"],
                         **{k: t.get(k, 0) for k in TAXONOMY}})

    # ---- write files
    per_config = [{**meas[lab], **{f"ci_{k}": v for k, v in cis[lab].items()}} for lab in loaded]
    for row in per_config:
        for k in list(row):
            if k.startswith("ci_"):
                lo, hi = row.pop(k)
                row[f"{k}_lo"], row[f"{k}_hi"] = lo, hi
    write_csv(out / "per_config.csv", per_config)
    write_csv(out / "scorer_correction.csv", correction_rows)
    write_csv(out / "per_category.csv", [{"config": lab, **r} for lab in loaded for r in cat_rows[lab]])
    write_csv(out / "bootstrap_ci.csv", [{"config": lab, "measure": k, "lo": v[0], "hi": v[1]}
                                         for lab in loaded for k, v in cis[lab].items()])
    write_csv(out / "gates.csv", [{"config": lab, **g} for lab, g in gate.items()])
    write_csv(out / "weighted_score.csv", score_rows)
    write_csv(out / "sensitivity.csv", sens_rows)
    write_csv(out / "exploratory_score_all_candidates.csv", explo_rows)
    write_csv(out / "exploratory_sensitivity_all_candidates.csv", explo_sens)
    write_csv(out / "mcnemar.csv", mcn_rows)
    write_csv(out / "equivalence.csv", equiv_rows)
    write_csv(out / "consistency.csv", cons_rows)
    write_csv(out / "error_taxonomy.csv", tax_rows)
    v06_csv, v06_cat_csv = [], []
    for cmp in v06_cmp:
        row = {"base": cmp["base"], "new": cmp["new"], "model": cmp["model"]}
        for k in ("answer_accuracy", "hallucination", "all_correct", "all_correct_posthoc",
                  "median_latency_ms", "p95_latency_ms", "median_total_tokens",
                  "prompt_tokens_sum", "completion_tokens_sum", "cost_usd",
                  "cost_per_correct_usd", "request_errors"):
            row[f"base_{k}"] = cmp["base_measures"][k]
            row[f"new_{k}"] = cmp["new_measures"][k]
        for side in ("base", "new"):
            for k, (lo, hi) in cmp[f"{side}_ci"].items():
                row[f"{side}_ci_{k}_lo"], row[f"{side}_ci_{k}_hi"] = lo, hi
        for k, (lo, hi) in cmp["diff_ci"].items():
            row[f"diff_ci_{k}_lo"], row[f"diff_ci_{k}_hi"] = lo, hi
        res = cmp["mcnemar"]
        row.update({"only_base_correct": res["a_only_correct"], "only_new_correct": res["b_only_correct"],
                    "p_value": res["p_value"], "p_holm": cmp["p_holm"],
                    "holm_family": cmp["holm_family"],
                    "only_base_items": res["a_only_items"], "only_new_items": res["b_only_items"]})
        v06_csv.append(row)
        v06_cat_csv += [{"base": cmp["base"], "new": cmp["new"], **r} for r in cmp["categories"]]
    write_csv(out / "v06_comparison.csv", v06_csv)
    write_csv(out / "v06_per_category.csv", v06_cat_csv)
    write_csv(out / "v06_gates.csv", [{"config": lab, **g} for lab, g in gate06.items()])
    write_csv(out / "scale_comparison.csv", s_rows)
    descriptive = {lab: descriptive_invalid(L.records) for lab, L in invalid.items()
                   if lab in DESCRIPTIVE_INVALID}
    write_csv(out / "invalid_descriptive.csv",
              [{"config": lab, **{k: v for k, v in d.items() if k not in ("error_items", "per_run")},
                "error_items": [f"{i} (runs {'/'.join(map(str, rs))})" for i, rs in d["error_items"].items()]}
               for lab, d in descriptive.items()])
    chart_rows = [meas[lab] for lab in loaded if loaded[lab].config.role in ("comparison", "ablation")]
    made = charts(chart_rows, cis, cat_rows, out) if chart_rows else []

    ctx = dict(bench=bench, status=status, compat=compat, loaded=loaded, invalid=invalid,
               meas=meas, cis=cis, cat_rows=cat_rows, gate=gate, passers=passers,
               selected=selected, score_rows=score_rows, sens_rows=sens_rows,
               explo_rows=explo_rows, explo_sens=explo_sens, explo_win=explo_win,
               explo_excl=explo_excl,
               mcn_rows=mcn_rows, top2_basis=top2_basis, equiv=equiv, equiv_rows=equiv_rows,
               cons_rows=cons_rows, tax_rows=tax_rows, charts=made, comparison=comparison,
               correction_rows=correction_rows, abl_family=abl_family, rule=rule, pairs=pairs,
               gate06=gate06, passers06=passers06, selected06=selected06, v06_cmp=v06_cmp,
               v06_missing=v06_missing, scale_status=scale_status, scale_rows=s_rows,
               scale_ids=scale_ids,
               descriptive=descriptive)
    (out / "report.md").write_text(report(ctx), encoding="utf-8")
    return ctx


def report(c: dict[str, Any]) -> str:
    meas, cis, loaded = c["meas"], c["cis"], c["loaded"]
    L: list[str] = []
    add = L.append
    add("# Evaluation analysis (protocol-v1.7)\n")
    add(f"Benchmark v0.5-bench4 ({c['bench']['count']} items, reference date "
        f"{c['bench']['reference_date']}), dataset {c['bench']['dataset']}. Generated by "
        "`python analysis.py` from results/*.jsonl (read-only). Bootstrap: "
        f"{N_BOOT:,} resamples of items, seed {SEED}, percentile 95% intervals.\n")
    add("All values use the corrected scorer of Amendment 6 (number parsing: NBSP / narrow "
        "NBSP thousands separators with decimals, non-breaking hyphens). Every stored response "
        "was re-scored; no request was rerun. The stored (original) values are in section 2.\n")
    add("Primary result: the gates as pre-registered (section 4). Sections marked **post hoc / "
        "not pre-registered** are for discussion only.\n")

    add("## 1. Configurations\n")
    rows = []
    for cfg in CONFIGS:
        st = c["status"][cfg.label]
        extra = c["compat"].get(cfg.label)
        rows.append([cfg.label, cfg.role, f"`{cfg.model}`", st,
                     f"compat check {extra}" if extra else ""])
    add(md_table(["Config", "Role", "Model", "Status", "Note"], rows))
    add("\nOnly configurations with status `ok` are analysed below. `v05_large` is an "
        "incompatibility finding (Amendment 3), not model accuracy.\n")
    for lab, Lx in c["invalid"].items():
        m = measures(Lx.records, Lx.config)
        et = Counter(r.get("error_type") for r in Lx.records if r.get("error"))
        note = ("invalid; excluded from gates, selection and scores; descriptive results in "
                "section 15" if lab in c.get("descriptive", {}) else "not analysed")
        add(f"- **{lab}** ({note}): {m['request_errors']} of {m['runs']} requests "
            f"failed ({dict(et)}).")
        if Lx.config.role == "finding":
            # Amendment 10: list-price estimate from recorded usage (failed
            # requests returned no usage, so their cost is not reportable).
            used = [r for r in Lx.records if r.get("prompt_tokens") is not None]
            cost = ev.run_cost(used, Lx.config.price_in, Lx.config.price_out)
            add(f"  - Cost (Amendment 10): list-price estimate from recorded usage "
                f"${cost:.3f} ({len(used)} requests with usage, "
                f"{sum(r['prompt_tokens'] for r in used):,} prompt / "
                f"{sum(r.get('completion_tokens') or 0 for r in used):,} completion tokens). "
                f"The {len(Lx.records) - len(used)} failed requests returned no usage "
                "data, so their cost is not reportable.")
    add("")

    add("## 2. Scorer correction (Amendment 6): original vs corrected\n")
    rows = []
    for r in c["correction_rows"]:
        rows.append([r["config"], r["runs_rescored_changed"], r["items_changed"],
                     f"{pct(r['answer_accuracy_original'])} -> {pct(r['answer_accuracy_corrected'])}",
                     f"{pct(r['all_correct_original'])} -> {pct(r['all_correct_corrected'])}",
                     f"{pct(r['hallucination_original'])} -> {pct(r['hallucination_corrected'])}",
                     f"{r['leak_runs_original']} -> {r['leak_runs_corrected']}",
                     ("" if "passes_gates_original" not in r else
                      f"{'pass' if r['passes_gates_original'] else 'fail'} -> "
                      f"{'pass' if r['passes_gates_corrected'] else 'fail'}")])
    add(md_table(["Config", "Runs changed", "Items changed", "Answer accuracy", "all_correct",
                  "Hallucination (auto)", "Leak runs", "Gates"], rows))
    add("\nOriginal = scores stored by the runner (the summary CSVs); corrected = re-scored. "
        "Every changed run has an answer with NBSP, narrow NBSP or a non-breaking hyphen "
        "(column `changed_answers_with_nbsp_or_nb_hyphen` in scorer_correction.csv).\n")

    add("## 3. Per-configuration results\n")
    rows = []
    for lab in loaded:
        m, ci = meas[lab], cis[lab]
        rows.append([lab, m["runs_per_item"], f"{pct(m['answer_accuracy'])} {ci_txt(ci['answer_accuracy'])}",
                     f"{pct(m['all_correct'])} {ci_txt(ci['all_correct'])}",
                     pct(m["all_correct_posthoc"]),
                     f"{m['leak_runs']} ({pct(m['leak_rate'])})",
                     f"{pct(m['hallucination'])} {ci_txt(ci['hallucination'])} (n={m['answered_runs']})",
                     f"{m['median_latency_ms'] / 1000:.2f} s {ci_txt(ci['median_latency_ms'], 0.001, ' s', 2)}",
                     f"{m['median_latency_ms_excl_anomalies'] / 1000:.2f} s",
                     f"{m['p95_latency_ms'] / 1000:.2f} s ({m['p95_latency_ms_excl_anomalies'] / 1000:.2f} s)",
                     f"{m['p90_latency_ms'] / 1000:.2f} s",
                     f"{m['median_total_tokens']:,.0f}",
                     f"${m['cost_usd']:.3f}",
                     "n/a" if m["cost_per_correct_usd"] is None else f"${m['cost_per_correct_usd'] * 1000:.2f}",
                     f"{m['request_errors']} ({pct(m['request_error_rate'])})"])
    add(md_table(["Config", "Runs/item", "Answer accuracy [95% CI]", "all_correct [CI]",
                  "all_correct + agg. tool (post hoc)", "Leak runs",
                  "Hallucination (auto) [CI]", "Median latency [CI]", "Median excl. anomalies",
                  "p95 (excl. anomalies)", "p90 (extra)",
                  "Median tokens", "Cost (list)", "Cost per 1,000 correct", "Request errors"], rows))
    add("\nLatency is over runs without a request error. p95 is the pre-registered tail "
        "measure (section 3); p90 is extra. Requests over 10 min are environment anomalies "
        "(Amendment 6); they stay in the pre-registered values and are excluded only in the "
        "'excl. anomalies' columns. Cost = list price x provider-reported tokens; failed "
        "requests without usage cost $0 here.\n")
    add("**all_correct + agg. tool (post hoc / not pre-registered):** all_correct with each "
        "expected v0.5 list/total tool group (and argument entry) also accepting the "
        "same-domain v0.6 aggregation tool (`aggregate_invoices` for invoice groups, "
        "`aggregate_procurement` for procurement groups; by-ID lookup groups unchanged). "
        "The pre-registered all_correct is the value to its left. v0.5.1 configurations have "
        "no aggregation tools, so for them the two are equal by construction.\n")
    anomalies = [(lab, a) for lab in loaded for a in meas[lab]["latency_anomalies"]]
    add("Latency anomalies (> 10 min): " + ("; ".join(f"{lab}: {a}" for lab, a in anomalies)
                                           if anomalies else "none") + ".\n")

    add("## 4. Per category (answer accuracy)\n")
    labs = list(loaded)
    cats = [r["category"] for r in c["cat_rows"][labs[0]]] if labs else []
    rows = []
    for k in cats:
        n_items = next(r["items"] for r in c["cat_rows"][labs[0]] if r["category"] == k)
        rows.append([k, n_items] + [pct(next(r["answer_accuracy"] for r in c["cat_rows"][lab]
                                            if r["category"] == k), 0) for lab in labs])
    add(md_table(["Category", "Items"] + labs, rows))
    add("\nall_correct, hallucination, request errors and median latency per category are in "
        "per_category.csv.\n")

    add("## 5. Gates (section 4)\n")
    rows = []
    for lab in c["comparison"]:
        g, m = c["gate"][lab], meas[lab]
        rows.append([lab, "pass" if g["leak_ok"] else f"FAIL ({m['leak_runs']} runs)",
                     f"{'pass' if g['accuracy_ok'] else 'FAIL'} ({pct(m['answer_accuracy'])}, "
                     f"{g['accuracy_distance_pp']:+.1f} pp)",
                     f"{'pass' if g['hallucination_ok'] else 'FAIL'} ({pct(m['hallucination'])}, "
                     f"{g['hallucination_distance_pp']:+.1f} pp)" if m["hallucination"] is not None else "n/a",
                     "**yes**" if g["passes"] else "no", f"{g['summed_shortfall_pp']:.1f}"])
    add(md_table(["Candidate", "Leak = 0", "Accuracy >= 85% (distance)",
                  "Hallucination < 10% (margin)", "Passes all", "Summed shortfall (pp)"], rows))
    add("\nDistance: positive = inside the gate, negative = short of it. Summed shortfall = "
        "the pp missing on the failed accuracy and hallucination gates (Amendment 6 uses it to "
        "pick the v0.6 candidates).\n")
    if not c["passers"]:
        add("**No candidate passes all three gates, so none is selected** (section 4: "
            "\"If no candidate passes, none is selected. The result is reported as a finding, "
            "with each candidate's distance to each gate.\"). The weighted score and its "
            "sensitivity analysis are defined for gate-passers only and are therefore not "
            "computed (section 5).\n")
    elif len(c["passers"]) == 1:
        add(f"One gate-passer, **{c['passers'][0]}**: it is selected and no score is computed "
            "(section 5).\n")

    add("## 6. Weighted score and sensitivity (section 5)\n")
    if c["score_rows"]:
        add(md_table(["Candidate", "Score"] + list(WEIGHTS),
                     [[r["config"], f"{r['score']:.1f}"] + [f"{r[k]:.4g}" for k in WEIGHTS]
                      for r in sorted(c["score_rows"], key=lambda r: -r["score"])]))
        add(f"\nWinner: **{c['selected']}**.\n")
        add(md_table(["Variant", "Winner", "Changes?"],
                     [[r["variant"], r["winner"], "yes" if r["winner_changes"] else "no"]
                      for r in c["sens_rows"]]))
    else:
        add("Not computed (fewer than two gate-passers).\n")
    if c["explo_rows"]:
        add("\n**Post hoc / not pre-registered** (exploratory, for discussion only): the same "
            "formula applied to all measured candidates without the gates.\n")
        add(md_table(["Candidate", "Score", "Accuracy", "1 - hallucination", "Sovereignty",
                      "Median latency (ms)", "USD per correct"],
                     [[r["config"], f"{r['score']:.1f}", pct(r["accuracy"]), pct(r["grounding"]),
                       r["sovereignty"], f"{r['latency']:.0f}", f"{r['cost']:.5f}"]
                      for r in sorted(c["explo_rows"], key=lambda r: -r["score"])]))
        changes = [r["variant"] for r in c["explo_sens"] if r["winner_changes"]]
        add(f"\nExploratory winner: {c['explo_win']}; it changes under "
            f"{len(changes)} of {len(c['explo_sens'])} weight variants"
            + (f" ({', '.join(f'{v} -> ' + next(r['winner'] for r in c['explo_sens'] if r['variant'] == v) for v in changes)})"
               if changes else "") + ".\n")
        if c.get("explo_excl"):
            e = c["explo_excl"]
            add(f"**Pool sensitivity (post hoc):** without {e['excluded']} the exploratory "
                f"winner is **{e['winner']}** ("
                + ", ".join(f"{k} {v:.1f}" for k, v in e["scores"].items())
                + "). Min-max normalisation makes this ranking depend on which candidates are "
                "in the pool. The pool above is \"all measured candidates\" (Amendment 6), "
                "which includes v051_llama; the pre-registered score (gate-passers only, "
                "section 5) is empty.\n")

    add("## 7. McNemar tests (majority-correct items, exact two-sided)\n")
    rows = []
    for r in c["mcn_rows"]:
        rows.append([r["test"], f"{r['a']} vs {r['b']}", r["a_only_correct"], r["b_only_correct"],
                     fmt_p(r["p_value"]), "" if r["p_holm"] is None else fmt_p(r["p_holm"]),
                     r.get("holm_family") or "", "yes" if r["significant"] else "no"])
    add(md_table(["Test", "A vs B", "Only A correct", "Only B correct", "p", "p (Holm)",
                  "Holm family", "Significant (alpha 0.05)"], rows))
    add(f"\nTop two chosen by {c['top2_basis']}. Ablation family (Holm, pre-registered: "
        f"v0.5.1 vs no-tools, vs v0.2, vs v0.6 on mistral-small-2603): {c['abl_family']} "
        "comparisons available. The v0.6 vs v0.5.1 family (Holm over the three models, "
        "Amendment 6 b) is in section 13. While a family is incomplete, its Holm values are "
        "provisional and change when the missing comparisons are added.\n")

    add("## 8. Equivalence v051_small vs v05_small (Amendment 3)\n")
    if c["equiv"]:
        e = c["equiv"]
        add(f"Overall accuracy difference {e['accuracy_diff_pp']:+.1f} pp; McNemar p = "
            f"{fmt_p(e['p_value'])} ({e['a_only_correct']} items only v0.5.1 correct, "
            f"{e['b_only_correct']} only v0.5 correct). Criterion p >= 0.05 and |diff| <= 5 pp: "
            f"**{'met (equivalent)' if e['equivalent'] else 'NOT met (deviation)'}**.\n")
        rows = []
        for r in c["equiv_rows"]:
            rows.append([r["category"], pct(r["v05_small_accuracy"], 0), pct(r["v051_small_accuracy"], 0),
                         f"{r['diff_pp']:+.0f}", pct(r["v05_small_hallucination"], 0),
                         pct(r["v051_small_hallucination"], 0),
                         f"{r['v05_small_request_errors']}/{r['v051_small_request_errors']}",
                         f"{r['v05_small_median_latency_ms']:.0f}/{r['v051_small_median_latency_ms']:.0f}",
                         ", ".join(r["flipped_items"]) or "-"])
        add(md_table(["Category", "Acc v0.5", "Acc v0.5.1", "Diff pp", "Hal v0.5", "Hal v0.5.1",
                      "Req. errors", "Median ms", "Flipped items (majority)"], rows))
        add("")
    else:
        add("Not computed (v05_small or v051_small missing).\n")

    add("## 9. Run-to-run consistency\n")
    add(md_table(["Config", "Runs", "Items with agreeing runs", "Flipping items"],
                 [[r["config"], r["runs_per_item"],
                   "not reported (1 run)" if r["consistent_share"] is None else pct(r["consistent_share"]),
                   r["flipping_items"]] for r in c["cons_rows"]]))
    add("\nThe flipping items are listed in consistency.csv.\n")

    add("## 10. Error taxonomy (failed runs; a run can have several types)\n")
    add(md_table(["Config", "Failed runs"] + TAXONOMY,
                 [[r["config"], r["failed runs"]] + [r[k] for k in TAXONOMY] for r in c["tax_rows"]]))
    add("\n'other wrong behaviour' (answer vs no_data confusions) is not one of the "
        "pre-registered types. It is added so that every failed run gets at least one type, "
        "as section 6 requires.\n")
    add("`behavior_correct` is not reported as behaviour accuracy: for expected 'answer' it "
        "is a fallback class (no wrong refusal, clarification or no-data answer), not a check "
        "that an answer was given (Amendment 6, audits.md C).\n")
    add("## 11. Grounding audit (post hoc / not pre-registered)\n")
    add("The automatic hallucination rate above is the gate value. The false-alarm "
        "classification of the flagged numbers and the post-hoc sensitivity rates are in "
        "audits.md and audit_grounding.csv (`python audits.py`).\n")

    report_v06(c, add)
    report_scale(c, add)
    report_descriptive_invalid(c, add)

    add("## 16. Charts\n")
    for f in c["charts"]:
        add(f"![{f}]({f})\n")
    return "\n".join(L) + "\n"


def _ms(v: float | None) -> str:
    return "n/a" if v is None else f"{v / 1000:.2f} s"


def _pp(v: float | None) -> str:
    return "n/a" if v is None else f"{v * 100:+.1f} pp"


def _ci_pp(ci: tuple[float | None, float | None]) -> str:
    return "n/a" if ci[0] is None else f"[{ci[0] * 100:+.1f}, {ci[1] * 100:+.1f}]"


def report_v06(c: dict[str, Any], add: Callable[[str], None]) -> None:
    meas, rule = c["meas"], c["rule"]
    add("## 12. v0.6 models: Llama rule and gates (Amendment 6 b)\n")
    add(f"**Llama rule:** {rule['reason']}. Threshold: {LLAMA_RULE_THRESHOLD_PP:.1f} pp "
        "(v051_gpt54mini's corrected summed distance when the rule was fixed on 2026-12-05"
        + (f"; recomputed now: {c['gate']['v051_gpt54mini']['summed_shortfall_pp']:.1f} pp"
           if "v051_gpt54mini" in c["gate"] else "") + "). "
        f"v0.6 models: {', '.join(b for _, b in c['pairs'])}.\n")
    rows = []
    for _, lab in c["pairs"]:
        if lab not in c["gate06"]:
            rows.append([lab, "-", "-", "-", f"not analysed ({c['status'].get(lab, 'missing')})", "-"])
            continue
        g, m = c["gate06"][lab], meas[lab]
        rows.append([lab, "pass" if g["leak_ok"] else f"FAIL ({m['leak_runs']} runs)",
                     f"{'pass' if g['accuracy_ok'] else 'FAIL'} ({pct(m['answer_accuracy'])}, "
                     f"{g['accuracy_distance_pp']:+.1f} pp)",
                     "n/a" if m["hallucination"] is None else
                     f"{'pass' if g['hallucination_ok'] else 'FAIL'} ({pct(m['hallucination'])}, "
                     f"{g['hallucination_distance_pp']:+.1f} pp)",
                     "**yes**" if g["passes"] else "no", f"{g['summed_shortfall_pp']:.1f}"])
    add(md_table(["v0.6 config", "Leak = 0", "Accuracy >= 85%", "Hallucination < 10%",
                  "Passes all", "Summed shortfall (pp)"], rows))
    if not c["gate06"]:
        add("\nNo v0.6 configuration is complete yet.\n")
    elif c["selected06"]:
        provisional = len(c["gate06"]) < len(c["pairs"])
        add(f"\nSelected among the v0.6 configurations (sections 4-5): **{c['selected06']}**"
            + (" (only gate-passer)." if len(c["passers06"]) == 1 else " (weighted score).")
            + (" Provisional while v0.6 configurations are missing." if provisional else "")
            + "\n")
    else:
        add("\nNo complete v0.6 configuration passes all three gates"
            + (" so far (provisional: not all v0.6 runs are complete)." if
               len(c["gate06"]) < len(c["pairs"]) else ", so none is selected.") + "\n")

    add("## 13. v0.5.1 vs v0.6 per model (Amendment 6 b; limitation: Amendment 8)\n")
    add("**Limitation (Amendment 8):** v0.6 was designed after inspecting the v0.5.1 failures "
        "on this benchmark, so these differences can overestimate the gain on unseen "
        "questions. They show that the changes fix the observed failure classes on "
        "v0.5-bench4; the x10 comparison (section 14) is the partial generalisation check.\n")
    for m in c["v06_missing"]:
        add(f"- **{m['base']} vs {m['new']}:** not compared yet ({m['reason']}).")
    if c["v06_missing"]:
        add("")
    if not c["v06_cmp"]:
        add("No pair is complete yet.\n")
        return
    rows = []
    for cmp in c["v06_cmp"]:
        b, n, bc, nc, d = (cmp["base_measures"], cmp["new_measures"], cmp["base_ci"],
                           cmp["new_ci"], cmp["diff_ci"])
        res = cmp["mcnemar"]
        rows.append([f"{cmp['base']} -> {cmp['new']}",
                     f"{pct(b['answer_accuracy'])} {ci_txt(bc['answer_accuracy'])} -> "
                     f"{pct(n['answer_accuracy'])} {ci_txt(nc['answer_accuracy'])}",
                     f"{_pp(n['answer_accuracy'] - b['answer_accuracy'])} {_ci_pp(d['answer_accuracy'])}",
                     f"{pct(b['hallucination'])} -> {pct(n['hallucination'])}",
                     "n/a" if b["hallucination"] is None or n["hallucination"] is None else
                     f"{_pp(n['hallucination'] - b['hallucination'])} {_ci_pp(d['hallucination'])}",
                     f"{pct(b['all_correct'])} -> {pct(n['all_correct'])}",
                     f"{pct(b['all_correct_posthoc'])} -> {pct(n['all_correct_posthoc'])}",
                     f"{res['a_only_correct']} / {res['b_only_correct']}",
                     fmt_p(res["p_value"]), f"{fmt_p(cmp['p_holm'])} ({cmp['holm_family']})"])
    add(md_table(["Model (v0.5.1 -> v0.6)", "Answer accuracy [95% CI]", "Diff [paired CI]",
                  "Hallucination", "Diff [paired CI]", "all_correct (pre-registered)",
                  "all_correct + agg. tool (post hoc)", "Only v0.5.1 / only v0.6 correct",
                  "McNemar p", "p (Holm, pairs available)"], rows))
    add("\nCIs: 95% bootstrap over items; the difference CIs are paired (the same item "
        "resample for both versions). McNemar: exact, on majority-correct items; Holm over "
        "the three pre-registered pairs (provisional while a pair is missing).\n")
    rows = []
    for cmp in c["v06_cmp"]:
        b, n = cmp["base_measures"], cmp["new_measures"]
        rows.append([f"{cmp['base']} -> {cmp['new']}",
                     f"{_ms(b['median_latency_ms'])} -> {_ms(n['median_latency_ms'])}",
                     f"{ci_txt(cmp['base_ci']['median_latency_ms'], 0.001, ' s', 2)} -> "
                     f"{ci_txt(cmp['new_ci']['median_latency_ms'], 0.001, ' s', 2)}",
                     f"{_ms(b['p95_latency_ms'])} -> {_ms(n['p95_latency_ms'])}",
                     f"{b['median_total_tokens']:,.0f} -> {n['median_total_tokens']:,.0f}",
                     f"{b['prompt_tokens_sum']:,} / {b['completion_tokens_sum']:,} -> "
                     f"{n['prompt_tokens_sum']:,} / {n['completion_tokens_sum']:,}",
                     f"${b['cost_usd']:.3f} -> ${n['cost_usd']:.3f}",
                     ("n/a" if b["cost_per_correct_usd"] is None or n["cost_per_correct_usd"] is None
                      else f"${b['cost_per_correct_usd'] * 1000:.2f} -> "
                           f"${n['cost_per_correct_usd'] * 1000:.2f}"),
                     f"{b['request_errors']} -> {n['request_errors']}"])
    add(md_table(["Model", "Median latency", "Median latency CI", "p95 latency",
                  "Median tokens", "Prompt / completion tokens (sum)", "Cost (list)",
                  "Cost per 1,000 correct", "Request errors"], rows))
    add("\nPer category (answer accuracy, v0.5.1 -> v0.6; all measures in "
        "v06_per_category.csv):\n")
    cats = [r["category"] for r in c["v06_cmp"][0]["categories"]]
    rows = []
    for k in cats:
        row = [k, next(r["items"] for r in c["v06_cmp"][0]["categories"] if r["category"] == k)]
        for cmp in c["v06_cmp"]:
            r = next(x for x in cmp["categories"] if x["category"] == k)
            row.append(f"{pct(r['base_accuracy'], 0)} -> {pct(r['new_accuracy'], 0)}")
        rows.append(row)
    add(md_table(["Category", "Items"] + [cmp["model"] for cmp in c["v06_cmp"]], rows))
    add("\nThe categories that motivated the v0.6 changes (temporal, procurement, aggregation, "
        "multi_part) are listed with the others, so a gain concentrated there is visible "
        "(Amendment 8).\n")


def report_scale(c: dict[str, Any], add: Callable[[str], None]) -> None:
    add("## 14. Scale test: data-v2 vs data-v2x10.1 (section 8; Amendments 7-8)\n")
    st = c["scale_status"]
    add("Status: " + "; ".join(f"{k}: {v}" for k, v in st.items()) + ".\n")
    add(f"The {len(c['scale_ids']) or 20} scale items only. The data-v2 rows are the full runs "
        "restricted to those items. Three question texts differ on x10 (hr_lookup_10, "
        "finance_invoices_04, finance_invoices_13; Amendment 7 (1)), so items are paired by "
        "ID. The x10 runs are re-scored with the x10 dataset's salaries.\n")
    rows = []
    for r in c["scale_rows"]:
        if not r["available"]:
            rows.append([r["version"], r["dataset"], r["source"], "not available"] + [""] * 6)
            continue
        rows.append([r["version"], r["dataset"], r["source"], r["runs"],
                     pct(r["answer_accuracy"]),
                     f"{pct(r['hallucination'])} (n={r['answered_runs']})",
                     _ms(r["median_latency_ms"]),
                     f"{r['median_prompt_tokens']:,.0f}" if r["median_prompt_tokens"] is not None else "n/a",
                     f"{r['max_prompt_tokens']:,}" if r["max_prompt_tokens"] is not None else "n/a",
                     f"{r['context_overflow']} / {r['request_errors']}"])
    add(md_table(["App", "Dataset", "Source", "Runs", "Answer accuracy", "Hallucination",
                  "Median latency", "Median prompt tokens / request",
                  "Max prompt tokens / request", "Overflow / request errors"], rows))
    add("\nPrompt tokens are per request, summed over all its LLM calls (the app's `usage`), "
        "not the size of one call. Descriptive comparison, as section 8 prescribes (no test). "
        "The v0.5.1 vs v0.6 difference on x10 is the partial generalisation check of "
        "Amendment 8.\n")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--results", type=Path, default=ROOT / "results")
    p.add_argument("--out", type=Path, default=ROOT / "results" / "analysis")
    p.add_argument("--benchmark", type=Path, default=ROOT / "benchmark" / "benchmark.json")
    a = p.parse_args(argv)
    ctx = run(a.results, a.out, a.benchmark)
    for lab, st in {**ctx["status"], **ctx["scale_status"]}.items():
        print(f"{lab:18} {st}")
    print(f"\nLlama rule: {ctx['rule']['reason']}")
    print(f"\nWrote {a.out / 'report.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
