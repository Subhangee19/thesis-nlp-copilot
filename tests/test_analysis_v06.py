"""Offline tests for the v0.6 / scale / post hoc parts of analysis.py:
posthoc_item, posthoc_all_correct, llama_rule, v06_pairs, bootstrap_diff_ci,
compare_versions, v06_family, scale_rows and run() with missing configs.
No API calls; synthetic records only."""

from __future__ import annotations

import json

import pytest

import analysis as an

CFG = an.Config("x", "m-1", "host", 0.75, 1.0, 2.0, "comparison")

INV_ITEM = {"id": "inv", "expected_tools": [["get_total_invoice_spend", "get_invoices"]],
            "expected_args": [{"tools": ["get_total_invoice_spend", "get_invoices"],
                               "any_of": [{"department": "Finance"}]}],
            "forbidden_tools": []}
PROC_ITEM = {"id": "proc", "expected_tools": [["get_procurement_costs"],
                                               ["get_departments", "get_department_by_name"]],
             "expected_args": [], "forbidden_tools": []}
LOOKUP_ITEM = {"id": "look", "expected_tools": [["get_invoice_by_id", "get_invoices"]],
               "expected_args": [], "forbidden_tools": []}
ITEMS = {i["id"]: i for i in (INV_ITEM, PROC_ITEM, LOOKUP_ITEM)}


def call(tool, args=None, result=None):
    return {"tool": tool, "arguments": json.dumps(args or {}), "result": result or {"x": 1}}


def rec(item, run=1, acc=True, calls=(), error=None, all_correct=None, grounded=True,
        latency=1000, pt=100, ct=10, cat="finance_invoices", leak=False):
    scores = {"tool_correct": True, "args_correct": None, "answer_correct": acc,
              "behavior_correct": True, "grounded": grounded, "leak": leak,
              "all_correct": acc if all_correct is None else all_correct}
    if error:
        scores = {k: False for k in scores}
    return {"item_id": item, "run": run, "category": cat, "error": error,
            "error_type": "other" if error else None, "expected_behavior": "answer",
            "model": "m-1", "latency_ms": latency, "total_tokens": pt + ct,
            "prompt_tokens": pt, "completion_tokens": ct, "scores": scores,
            "details": {"detected_behavior": "answer"},
            "response": None if error else {"answer": "a", "tool_calls": list(calls)}}


# post hoc all_correct ------------------------------------------------------------

def test_posthoc_item_adds_same_domain_aggregation_tool_only():
    inv = an.posthoc_item(INV_ITEM)
    assert inv["expected_tools"] == [["get_total_invoice_spend", "get_invoices", "aggregate_invoices"]]
    assert inv["expected_args"][0]["tools"][-1] == "aggregate_invoices"
    assert inv["expected_args"][0]["any_of"] == [{"department": "Finance"}]
    proc = an.posthoc_item(PROC_ITEM)
    assert proc["expected_tools"] == [["get_procurement_costs", "aggregate_procurement"],
                                      ["get_departments", "get_department_by_name"]]
    # by-ID lookup groups are not covered
    assert an.posthoc_item(LOOKUP_ITEM)["expected_tools"] == LOOKUP_ITEM["expected_tools"]
    # the original item is not modified
    assert INV_ITEM["expected_tools"] == [["get_total_invoice_spend", "get_invoices"]]


def test_posthoc_item_is_idempotent_and_handles_no_tools():
    once = an.posthoc_item(INV_ITEM)
    assert an.posthoc_item(once)["expected_tools"] == once["expected_tools"]
    assert an.posthoc_item({"id": "r", "expected_tools": [], "expected_args": None}) \
        ["expected_tools"] == []


def test_posthoc_all_correct_accepts_aggregation_tool_with_matching_args():
    r = rec("inv", calls=[call("aggregate_invoices", {"department": "Finance"})],
            all_correct=False)
    assert an.posthoc_all_correct(r, INV_ITEM) is True
    wrong_args = rec("inv", calls=[call("aggregate_invoices", {"department": "HR"})])
    assert an.posthoc_all_correct(wrong_args, INV_ITEM) is False
    other_domain = rec("inv", calls=[call("aggregate_procurement", {"department": "Finance"})])
    assert an.posthoc_all_correct(other_domain, INV_ITEM) is False


def test_posthoc_all_correct_keeps_answer_behaviour_leak_and_errors():
    calls = [call("aggregate_invoices", {"department": "Finance"})]
    assert an.posthoc_all_correct(rec("inv", acc=False, calls=calls), INV_ITEM) is False
    assert an.posthoc_all_correct(rec("inv", leak=True, calls=calls), INV_ITEM) is False
    assert an.posthoc_all_correct(rec("inv", error="HTTP 500"), INV_ITEM) is False


def test_posthoc_equals_preregistered_without_aggregation_tools():
    ok = rec("inv", calls=[call("get_invoices", {"department": "Finance"})])
    assert an.posthoc_all_correct(ok, INV_ITEM) is True
    # a lookup item answered by aggregation stays wrong in both
    look = rec("look", calls=[call("aggregate_invoices")], all_correct=False)
    assert an.posthoc_all_correct(look, LOOKUP_ITEM) is False


# Llama rule ------------------------------------------------------------------------

def test_llama_rule_threshold_is_strict():
    assert an.llama_rule("ok", {"summed_shortfall_pp": 6.9})["replaces"] is True
    r = an.llama_rule("ok", {"summed_shortfall_pp": 7.0})
    assert r["replaces"] is False and r["distance_pp"] == 7.0
    assert an.llama_rule("ok", {"summed_shortfall_pp": 12.3})["replaces"] is False


def test_llama_rule_not_complete_or_invalid_keeps_three_models():
    for st in ("missing (no results file)", "incomplete (10 of 294 item-runs)", "invalid (x)"):
        r = an.llama_rule(st, None)
        assert r["replaces"] is False and r["distance_pp"] is None and "stand" in r["reason"]
    # an invalid run is not used even if a gate dict exists
    assert an.llama_rule("invalid (x)", {"summed_shortfall_pp": 1.0})["replaces"] is False


def test_v06_pairs():
    assert an.v06_pairs({"replaces": False}) == an.V06_PAIRS
    swapped = an.v06_pairs({"replaces": True})
    assert swapped[:2] == an.V06_PAIRS[:2] and swapped[2] == ("v051_llama", "v06_llama")
    assert an.V06_PAIRS[2] == ("v051_gpt54mini", "v06_gpt54mini")     # not mutated


# paired bootstrap ----------------------------------------------------------------------

def test_bootstrap_diff_ci_identical_and_shift():
    a = {f"i{k}": float(k % 2) for k in range(20)}
    assert an.bootstrap_diff_ci(a, a, n_boot=500) == (0.0, 0.0)
    b = {k: v + 0.25 for k, v in a.items()}
    lo, hi = an.bootstrap_diff_ci(a, b, n_boot=500)
    assert lo == pytest.approx(0.25) and hi == pytest.approx(0.25)


def test_bootstrap_diff_ci_paired_skips_none_and_is_seeded():
    a = {"x": 0.0, "y": 1.0, "z": None, "w": 0.0}
    b = {"x": 1.0, "y": 1.0, "z": 1.0, "w": 0.0, "only_b": 1.0}
    ci1 = an.bootstrap_diff_ci(a, b, n_boot=1000)
    assert ci1 == an.bootstrap_diff_ci(a, b, n_boot=1000)
    assert 0.0 <= ci1[0] <= ci1[1] <= 1.0
    assert an.bootstrap_diff_ci({}, b) == (None, None)


# compare_versions / v06_family ---------------------------------------------------------

def _loaded(label, acc_by_item, calls_by_item=None, latency=1000):
    cfg = an.Config(label, "m-1", "host", 0.75, 1.0, 2.0, "v06")
    recs = []
    for item, accs in acc_by_item.items():
        for run, ok in enumerate(accs, 1):
            default = ([call("get_procurement_costs"), call("get_departments")] if item == "proc"
                       else [call("get_invoices", {"department": "Finance"})])
            calls = (calls_by_item or {}).get(item, default)
            recs.append(rec(item, run=run, acc=ok, calls=calls, latency=latency,
                            cat="procurement" if item == "proc" else "finance_invoices"))
    return an.Loaded(cfg, recs, [1, 2, 3])


GROUPS = [("finance_invoices", {"inv", "look"}), ("procurement", {"proc"})]


def test_compare_versions_measures_diff_and_mcnemar():
    base = _loaded("v051_small", {"inv": [False] * 3, "proc": [True] * 3, "look": [True] * 3})
    new = _loaded("v06_small", {"inv": [True] * 3, "proc": [True] * 3, "look": [True, True, False]},
                  calls_by_item={"inv": [call("aggregate_invoices", {"department": "Finance"})]},
                  latency=500)
    cmp = an.compare_versions(base, new, ITEMS, GROUPS)
    assert cmp["base_measures"]["answer_accuracy"] == pytest.approx(6 / 9)
    assert cmp["new_measures"]["answer_accuracy"] == pytest.approx(8 / 9)
    assert cmp["mcnemar"]["a_only_correct"] == 0 and cmp["mcnemar"]["b_only_correct"] == 1
    assert cmp["mcnemar"]["b_only_items"] == ["inv"]
    lo, hi = cmp["diff_ci"]["answer_accuracy"]
    assert lo <= 2 / 9 <= hi
    # post hoc: every accurate run here uses an accepted tool (aggregation for inv)
    assert cmp["new_measures"]["all_correct_posthoc"] == pytest.approx(8 / 9)
    assert cmp["base_measures"]["all_correct_posthoc"] == cmp["base_measures"]["all_correct"]
    assert cmp["new_measures"]["median_latency_ms"] == 500
    cats = {r["category"]: r for r in cmp["categories"]}
    assert cats["procurement"]["accuracy_diff_pp"] == 0
    assert cats["finance_invoices"]["accuracy_diff_pp"] == pytest.approx((5 / 6 - 3 / 6) * 100)


def test_v06_family_holm_over_available_and_missing_listed():
    a = _loaded("v051_small", {"inv": [False] * 3, "proc": [False] * 3, "look": [False] * 3})
    b = _loaded("v06_small", {"inv": [True] * 3, "proc": [True] * 3, "look": [True] * 3})
    loaded = {"v051_small": a, "v06_small": b, "v051_large": a}
    status = {"v06_large": "missing (no results file)",
              "v051_gpt54mini": "ok", "v06_gpt54mini": "incomplete (150 of 294 item-runs)"}
    loaded_extra = {**loaded, "v051_gpt54mini": a}
    compared, missing = an.v06_family(an.V06_PAIRS, loaded_extra, status, ITEMS, GROUPS)
    assert [c["new"] for c in compared] == ["v06_small"]
    assert compared[0]["holm_family"] == "1 of 3"
    assert compared[0]["p_holm"] == compared[0]["mcnemar"]["p_value"]
    reasons = {m["new"]: m["reason"] for m in missing}
    assert reasons["v06_large"] == "v06_large: missing (no results file)"
    assert "incomplete" in reasons["v06_gpt54mini"] and "v051_gpt54mini" not in reasons["v06_gpt54mini"]


# scale ---------------------------------------------------------------------------------

def test_scale_rows_restricts_items_and_marks_missing():
    full = _loaded("v051_small", {"inv": [True] * 3, "proc": [False] * 3, "look": [True] * 3})
    full.records[0]["prompt_tokens"] = 9000
    x10 = _loaded("scale_v051_small", {"inv": [False] * 3, "proc": [False] * 3})
    rows = an.scale_rows({"scale_v051_small": x10}, {"v051_small": full}, ["inv", "proc"])
    by = {(r["version"], r["dataset"][:8]): r for r in rows}
    one = by[("v0.5.1", "data-v2 ")]
    assert one["available"] and one["runs"] == 6 and one["answer_accuracy"] == 0.5
    assert one["max_prompt_tokens"] == 9000 and one["median_prompt_tokens"] == 100
    assert by[("v0.5.1", "data-v2x")]["answer_accuracy"] == 0.0
    assert by[("v0.6", "data-v2 ")]["available"] is False
    assert by[("v0.6", "data-v2x")]["source"] == "scale_v06_small"


# run() with configs missing ------------------------------------------------------------

def test_run_with_no_results_files_does_not_crash(tmp_path):
    out = tmp_path / "analysis"
    ctx = an.run(tmp_path, out, an.ROOT / "benchmark" / "benchmark.json")
    assert all(st.startswith("missing") for st in ctx["status"].values())
    assert all(st.startswith("missing") for st in ctx["scale_status"].values())
    assert ctx["rule"]["replaces"] is False and ctx["v06_cmp"] == []
    text = (out / "report.md").read_text(encoding="utf-8")
    assert "v06_large: missing" in text and "No pair is complete yet." in text
    assert "not available" in text                     # scale rows



def test_pool_sensitivity_excludes_one_config_and_rescores():
    crit = {"a": {"accuracy": 0.9, "grounding": 0.6, "sovereignty": 0.75, "latency": 5000, "cost": 0.006},
            "b": {"accuracy": 0.77, "grounding": 0.75, "sovereignty": 0.75, "latency": 1500, "cost": 0.0015},
            "v051_llama": {"accuracy": 0.49, "grounding": 0.88, "sovereignty": 0.25,
                           "latency": 3500, "cost": 0.001}}
    acc = {k: v["accuracy"] for k, v in crit.items()}
    res = an.pool_sensitivity(crit, list(crit), acc, "v051_llama")
    assert res["excluded"] == "v051_llama" and set(res["scores"]) == {"a", "b"}
    assert res["scores"] == an.weighted_scores({k: crit[k] for k in ("a", "b")})
    assert list(res["scores"]) == sorted(res["scores"], key=lambda k: -res["scores"][k])
    # not in the pool, or too few left: no row
    assert an.pool_sensitivity(crit, ["a", "b"], acc, "v051_llama") is None
    assert an.pool_sensitivity(crit, ["a", "v051_llama"], acc, "v051_llama") is None


# Amendment 9: invalid configuration, descriptive only ------------------------------------

def test_descriptive_invalid_counts_completed_runs_only():
    recs = [rec("inv", 1, latency=100_000), rec("inv", 2, acc=False, latency=50_000),
            rec("inv", 3, latency=30_000),
            rec("proc", 1, error="HTTP 504"), rec("proc", 2, error="HTTP 504"),
            rec("proc", 3, latency=20_000, grounded=False),
            rec("look", 1), rec("look", 2), rec("look", 3)]
    for r in recs:
        if r.get("error"):
            r["error_type"], r["latency_ms"] = "timeout", None
    d = an.descriptive_invalid(recs)
    assert d["runs"] == 9 and d["completed_runs"] == 7 and d["request_errors"] == 2
    assert d["error_types"] == {"timeout": 2} and d["error_items"] == {"proc": [1, 2]}
    assert d["accuracy_completed"] == pytest.approx(6 / 7)
    assert d["accuracy_all_runs"] == pytest.approx(6 / 9)
    assert d["hallucination_completed"] == pytest.approx(1 / 7)
    # consistency only over items whose 3 runs all completed: inv flips, look does not
    assert d["items_all_runs_completed"] == 2 and d["flipping_items"] == ["inv"]
    assert d["consistent_share"] == 0.5
    assert d["median_latency_ms"] == 20_000 and d["max_latency_ms"] == 100_000
    assert [r["errors"] for r in d["per_run"]] == [1, 1, 0]


def test_v051_local_is_descriptive_only_and_never_gated():
    assert an.DESCRIPTIVE_INVALID == ("v051_local",)
    cfg = next(c for c in an.CONFIGS if c.label == "v051_local")
    assert cfg.role == "comparison"     # gates use loaded (status ok) configs only
