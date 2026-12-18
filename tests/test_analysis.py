"""Offline tests for analysis.py (scoring, statistics, gates, weighted score)
and the audit helpers in audits.py. No API calls, no results files needed."""

from __future__ import annotations

import json
import math

import pytest

import analysis as an
import audits

CFG = an.Config("x", "m-1", "host", 0.75, 1.0, 2.0, "comparison")


def rec(item, run=1, acc=True, grounded=True, leak=False, error=None, error_type=None,
        latency=1000, cat="hr_lookup", behavior="answer", detected="answer", tool=True,
        args=True, answer="", pt=100, ct=10, all_correct=None):
    scores = {"tool_correct": tool, "args_correct": args, "answer_correct": acc,
              "behavior_correct": True, "grounded": grounded, "leak": leak,
              "all_correct": acc and tool if all_correct is None else all_correct}
    if error:
        scores = {k: False for k in scores}
    return {"item_id": item, "run": run, "category": cat, "error": error,
            "error_type": error_type, "expected_behavior": behavior, "model": "m-1",
            "latency_ms": latency, "total_tokens": pt + ct, "prompt_tokens": pt,
            "completion_tokens": ct, "scores": scores,
            "details": {"detected_behavior": detected}, "response": {"answer": answer}}


# measures -----------------------------------------------------------------------

def test_measures_basic():
    recs = [rec("a", 1), rec("a", 2, acc=False), rec("b", 1, grounded=False),
            rec("b", 2, error="HTTP 500", error_type="other", latency=None)]
    m = an.measures(recs, CFG)
    assert m["answer_accuracy"] == 0.5
    assert m["hallucination"] == pytest.approx(1 / 3)       # errors excluded
    assert m["request_errors"] == 1 and m["request_error_rate"] == 0.25
    assert m["median_latency_ms"] == 1000
    assert m["cost_usd"] == pytest.approx(4 * (100 * 1.0 + 10 * 2.0) / 1e6)
    assert m["cost_per_correct_usd"] == pytest.approx(m["cost_usd"] / 2)


def test_percentile_matches_numpy_linear():
    import numpy as np
    xs = [5, 1, 9, 3, 7, 2]
    for q in (50, 90, 95):
        assert an.percentile(xs, q) == pytest.approx(float(np.percentile(xs, q)))
    assert an.percentile([], 90) is None


def test_overflow_is_not_a_request_failure():
    m = an.measures([rec("a", error="context length", error_type="context_overflow")], CFG)
    assert m["request_errors"] == 0 and m["context_overflow"] == 1 and m["answer_accuracy"] == 0


# statistics -----------------------------------------------------------------------

def test_mcnemar_exact_values():
    assert an.mcnemar_exact(0, 0) == 1.0
    assert an.mcnemar_exact(5, 0) == pytest.approx(0.0625)          # 2 * 0.5**5
    assert an.mcnemar_exact(3, 3) == 1.0
    assert an.mcnemar_exact(14, 5) == pytest.approx(0.06357, abs=1e-4)
    assert an.mcnemar_exact(1, 9) == an.mcnemar_exact(9, 1)


def test_holm():
    assert an.holm([0.01, 0.04, 0.03]) == pytest.approx([0.03, 0.06, 0.06])
    assert an.holm([0.5]) == [0.5]
    assert an.holm([0.9, 0.01]) == pytest.approx([0.9, 0.02])


def test_majority_correct_three_and_one_run():
    recs = [rec("a", 1), rec("a", 2), rec("a", 3, acc=False),
            rec("b", 1), rec("b", 2, acc=False), rec("b", 3, acc=False), rec("c", 1)]
    assert an.majority_correct(recs) == {"a": True, "b": False, "c": True}


def test_mcnemar_compare_counts():
    a = {"i1": True, "i2": True, "i3": False}
    b = {"i1": True, "i2": False, "i3": False}
    res = an.mcnemar_compare(a, b)
    assert (res["a_only_correct"], res["b_only_correct"]) == (1, 0)
    assert res["a_only_items"] == ["i2"]


def test_bootstrap_mean_ci_constant_and_seeded():
    assert an.bootstrap_mean_ci([1.0] * 10, n_boot=200) == (1.0, 1.0)
    ci1 = an.bootstrap_mean_ci([0, 1, 0.5, 1, 0], n_boot=500)
    ci2 = an.bootstrap_mean_ci([0, 1, 0.5, 1, 0], n_boot=500)
    assert ci1 == ci2 and ci1[0] < 0.5 < ci1[1]


def test_bootstrap_skips_items_without_value():
    lo, hi = an.bootstrap_mean_ci([None, 0.0, 0.0, None], n_boot=200)
    assert (lo, hi) == (0.0, 0.0)
    assert an.bootstrap_mean_ci([None, None], n_boot=50) == (None, None)


def test_bootstrap_median_ci():
    lo, hi = an.bootstrap_median_ci([[100, 100], [100], [100, 100, 100]], n_boot=100)
    assert lo == hi == 100.0


def test_consistency():
    recs = [rec("a", 1), rec("a", 2), rec("b", 1), rec("b", 2, acc=False)]
    share, flips = an.consistency(recs)
    assert share == 0.5 and flips == ["b"]
    assert an.consistency([rec("a", 1), rec("b", 1)]) == (None, [])


def test_complete_runs():
    recs = [rec("a", 1), rec("b", 1), rec("a", 2)]
    assert an.complete_runs(recs, ["a", "b"]) == [1]


def test_load_config_states(tmp_path):
    assert an.load_config(CFG, tmp_path, ["a"])[1].startswith("missing")
    path = tmp_path / "x.jsonl"
    path.write_text(json.dumps(rec("a", 1)) + "\n", encoding="utf-8")
    assert an.load_config(CFG, tmp_path, ["a"])[1].startswith("incomplete")
    path.write_text("".join(json.dumps(rec("a", r)) + "\n" for r in (1, 2, 3)), encoding="utf-8")
    got, st = an.load_config(CFG, tmp_path, ["a"])
    assert st == "ok" and got.runs == [1, 2, 3]
    one_run = an.Config("x", "m-1", "h", 1.0, 0, 0, "comparison", min_runs=1)
    path.write_text(json.dumps(rec("a", 1)) + "\n", encoding="utf-8")
    assert an.load_config(one_run, tmp_path, ["a"])[1] == "ok"


def test_load_config_invalid_when_too_many_errors(tmp_path):
    path = tmp_path / "x.jsonl"
    path.write_text("".join(json.dumps(rec("a", r, error="HTTP 500", error_type="other")) + "\n"
                            for r in (1, 2, 3)), encoding="utf-8")
    got, st = an.load_config(CFG, tmp_path, ["a"])
    assert st.startswith("invalid") and got is not None


# taxonomy -------------------------------------------------------------------------

def test_error_types_every_failed_run_gets_one():
    assert an.error_types(rec("a", error="x", error_type="timeout")) == ["other request errors"]
    assert an.error_types(rec("a", error="x", error_type="context_overflow")) == ["context_overflow"]
    r = rec("a", acc=False, tool=False, grounded=False)
    assert an.error_types(r) == ["wrong tool", "invented number", "missing or wrong facts"]
    cut = rec("m", acc=False, cat="multi_part", answer="There is no data for 2026. Available years: ...")
    assert an.error_types(cut) == ["cut-short multi-part"]
    nd = rec("n", acc=None, behavior="no_data", detected="answer")
    nd["scores"]["behavior_correct"] = False
    assert an.error_types(nd) == ["other wrong behaviour"]
    ref = rec("r", acc=None, behavior="answer", detected="refuse")
    ref["scores"]["behavior_correct"] = False
    assert an.error_types(ref) == ["wrong refusal or clarification"]


def test_taxonomy_counts_only_failed_runs():
    t = an.taxonomy([rec("a"), rec("b", acc=False)])
    assert t["failed runs"] == 1 and t["missing or wrong facts"] == 1


# gates and weighted score ---------------------------------------------------------

def _m(acc, hal, leaks=0, lat=1000, cpc=0.001, sov=0.75):
    return {"answer_accuracy": acc, "hallucination": hal, "leak_runs": leaks,
            "median_latency_ms": lat, "cost_per_correct_usd": cpc, "sovereignty": sov}


def test_gates():
    assert an.gates(_m(0.85, 0.099))["passes"]
    g = an.gates(_m(0.849, 0.05))
    assert not g["passes"] and g["accuracy_distance_pp"] == pytest.approx(-0.1)
    assert not an.gates(_m(0.9, 0.10))["passes"]              # < 10% is strict
    assert not an.gates(_m(0.9, 0.0, leaks=1))["passes"]


def test_weighted_scores_minmax_and_direction():
    cands = {"A": an.criteria(_m(0.9, 0.05, lat=1000, cpc=0.01, sov=0.25)),
             "B": an.criteria(_m(0.8, 0.05, lat=3000, cpc=0.001, sov=1.0))}
    s = an.weighted_scores(cands)
    # A: accuracy 35 + grounding 25 (tie -> 1.0) + latency 15 = 75
    # B: grounding 25 + sovereignty 15 + cost 10 = 50
    assert s == {"A": pytest.approx(75), "B": pytest.approx(50)}


def test_winner_tie_goes_to_accuracy():
    assert an.winner({"A": 60.0, "B": 59.8}, {"A": 0.8, "B": 0.9}) == "B"
    assert an.winner({"A": 60.0, "B": 59.0}, {"A": 0.8, "B": 0.9}) == "A"


def test_weight_variants_sum_to_100():
    variants = an.weight_variants()
    assert len(variants) == 11
    assert variants[0][1] == {k: 20 for k in an.WEIGHTS}
    for _, w in variants:
        assert sum(w.values()) == pytest.approx(100)
    acc_plus = dict(variants)["accuracy +10"]
    assert acc_plus["accuracy"] == 45
    assert acc_plus["grounding"] == pytest.approx(25 * 55 / 65)


# audits -------------------------------------------------------------------------

def test_normalise_format_joins_space_grouped_decimals():
    assert audits.normalise_format("29 870 679,34 EUR") == "29870679,34 EUR"
    assert audits.normalise_format("INV‑2025‑0125") == "INV-2025-0125"
    assert audits.normalise_format("12 Rechnungen, 2024") == "12 Rechnungen, 2024"


def _audit_rec(answer, calls, question="q?"):
    return {"question": question, "reference_date": "2026-12-05", "run_date": "2026-12-05",
            "response": {"answer": answer, "tool_calls": calls}}


ROWS = [{"category": "A", "amount_eur": 100.0}, {"category": "A", "amount_eur": 50.0},
        {"category": "B", "amount_eur": 7.0}]


def test_classify_subset_sum_is_a1():
    out = audits.classify_run(_audit_rec("Category A totals 150.00 EUR.", [{"result": ROWS}]))
    assert [(n["raw"], n["class"]) for n in out["numbers"]] == [("150.00", "a1")]


def test_classify_cross_result_sum_is_b():
    calls = [{"result": {"total_amount_eur": 1000.0}}, {"result": {"total_amount_eur": 234.0}}]
    out = audits.classify_run(_audit_rec("Together 1,234 EUR.", calls))
    assert [n["class"] for n in out["numbers"]] == ["b"]


def test_classify_date_and_invention():
    out = audits.classify_run(_audit_rec("As of 30 November 2026 the total is 98,765 EUR.",
                                         [{"result": ROWS}]))
    classes = {n["raw"]: n["class"] for n in out["numbers"]}
    assert classes["30"] == "c" and classes["98,765"] == "d"


def test_classify_format_artefact_is_f():
    """After Amendment 6 the scorer reads NBSP / narrow NBSP grouping with
    decimals; plain-space grouping with decimals still splits (class f)."""
    calls = [{"result": {"total_amount_eur": 29870679.34}}]
    fixed = audits.classify_run(_audit_rec("Total 29 870 679,34 EUR", calls))
    assert fixed == {"raw_flagged": [], "numbers": []}
    out = audits.classify_run(_audit_rec("Total 29 870 679,34 EUR", calls))
    assert out["raw_flagged"] and {n["class"] for n in out["numbers"]} == {"f"}


def test_near_miss_flag():
    calls = [{"result": {"total_amount_eur": 144555.15, "x": 1.0}}]
    out = audits.classify_run(_audit_rec("Average 144,554.49 EUR", calls))
    n = out["numbers"][0]
    assert n["class"] == "d" and n["near_miss_1pct"]


def test_lookup_tolerance():
    from grounding import _readings
    lk = audits.Lookup([1234.0])
    assert lk.has(_readings("1.2", 1e3)[0])          # "1.2 k" rounds to 1234
    assert not lk.has(_readings("1,300", 1.0)[0])
    assert math.isclose(1234.0, 1234.0)
