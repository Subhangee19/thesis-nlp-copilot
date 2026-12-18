"""Offline tests for v0.6 (no API calls): date periods, server-side
aggregation (checked against direct computation on data-v2), bounded
results, multi-part no-data handling, the grounding repair loop (fake
client), access control on the new tools, observability, the provider
adapter, and the general (not item-specific) prompt rules."""

from __future__ import annotations

import copy
import json
from collections import defaultdict
from datetime import date

import pytest

import dataset
import eval_runner as ev
import llm_handler as lh
import provider_adapter as pa
import sap_mock
from test_hardening import FakeClient, _text_response, _tool_response

TODAY = date(2026, 12, 5)
V2 = dataset.load("data/sap_data_v2.json")


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for var in ("SENSITIVE_FIELDS", "TOOL_RESULT_LIMIT", "GROUNDING_CHECK",
                "OPENAI_REASONING_EFFORT"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(lh, "_sleep", lambda s: None)


@pytest.fixture
def v2(monkeypatch):
    """The app on data-v2: data lists replaced in place and the tool enums
    rebuilt from them (as serve.py does at import), restored afterwards."""
    saved = {attr: copy.deepcopy(getattr(sap_mock, attr)) for attr in dataset.TABLES.values()}
    dataset.apply(sap_mock, V2)
    monkeypatch.setattr(lh, "TOOLS", lh.apply_enums(lh.TOOLS))
    yield V2
    for attr, rows in saved.items():
        getattr(sap_mock, attr)[:] = rows


def run(tool, args=None, today=TODAY):
    return lh._execute_tool_call(tool, json.dumps(args or {}), today)


INV = V2["invoices"]
PROC = V2["procurement_costs"]


# 1. Date periods ------------------------------------------------------------------

@pytest.mark.parametrize("period,today,expected", [
    ("this_year", date(2026, 12, 5), ("2026-01-01", "2026-12-31")),
    ("last_year", date(2026, 12, 5), ("2025-01-01", "2025-12-31")),
    ("next_year", date(2026, 12, 5), ("2027-01-01", "2027-12-31")),
    ("this_month", date(2026, 12, 5), ("2026-12-01", "2026-12-31")),
    ("last_month", date(2026, 12, 5), ("2026-11-01", "2026-11-30")),
    ("last_month", date(2026, 1, 10), ("2025-12-01", "2025-12-31")),
    ("last_month", date(2024, 3, 1), ("2024-02-01", "2024-02-29")),
    ("this_quarter", date(2026, 12, 5), ("2026-10-01", "2026-12-31")),
    ("last_quarter", date(2026, 12, 5), ("2026-07-01", "2026-09-30")),
    ("last_quarter", date(2026, 2, 1), ("2025-10-01", "2025-12-31")),
    ("2025", TODAY, ("2025-01-01", "2025-12-31")),
    ("2025-Q1", TODAY, ("2025-01-01", "2025-03-31")),
    ("2025-q4", TODAY, ("2025-10-01", "2025-12-31")),
    ("2025-H1", TODAY, ("2025-01-01", "2025-06-30")),
    ("2025-H2", TODAY, ("2025-07-01", "2025-12-31")),
    ("2025-02", TODAY, ("2025-02-01", "2025-02-28")),
    (" LAST_MONTH ", date(2026, 12, 5), ("2026-11-01", "2026-11-30")),
])
def test_period_range(period, today, expected):
    start, end = lh.period_range(period, today)
    assert (start.isoformat(), end.isoformat()) == expected


@pytest.mark.parametrize("bad", ["Q1", "2025-Q5", "2025-13", "first half", "2025-H3", ""])
def test_invalid_period_lists_allowed_forms(bad):
    with pytest.raises(ValueError, match="YYYY-Qn"):
        lh.period_range(bad, TODAY)


def _direct(rows, **kw):
    out = rows
    if "department" in kw:
        out = [i for i in out if i["department"] == kw["department"]]
    if "status" in kw:
        out = [i for i in out if i["status"] in kw["status"]]
    if "start" in kw:
        out = [i for i in out if kw["start"] <= i["issue_date"] <= kw["end"]]
    return out


def test_get_invoices_period_matches_direct_filter(v2):
    expected = _direct(INV, department="Finance & Controlling", start="2025-01-01", end="2025-06-30")
    result = run("get_invoices", {"department": "Finance & Controlling", "period": "2025-H1"})
    assert result["count"] == len(expected)
    assert result["total_eur"] == round(sum(i["amount_eur"] for i in expected), 2)
    assert result["issue_date_from"] == "2025-01-01" and result["issue_date_to"] == "2025-06-30"
    assert [i["invoice_id"] for i in result["invoices"]] == [i["invoice_id"] for i in expected][:50]


def test_date_range_and_relative_period(v2):
    expected = _direct(INV, start="2025-03-01", end="2025-03-31")
    result = run("get_invoices", {"date_from": "2025-03-01", "date_to": "2025-03-31"})
    assert result["count"] == len(expected)
    q4 = _direct(INV, start="2025-10-01", end="2025-12-31")
    total = run("get_total_invoice_spend", {"period": "2025-Q4"})
    assert total["invoice_count"] == len(q4)
    assert total["total_amount_eur"] == round(sum(i["amount_eur"] for i in q4), 2)


def test_period_wins_over_dates(v2):
    result = run("get_invoices", {"period": "2025-Q1", "date_from": "2024-01-01"})
    assert result["issue_date_from"] == "2025-01-01" and result["issue_date_to"] == "2025-03-31"


def test_period_without_data_is_no_data_for_year(v2):
    result = run("get_invoices", {"period": "last_month"})
    assert result["error"] == "no_data_for_year" and result["requested"] == 2026
    assert result["available"] == [2024, 2025]
    assert result["requested_period"] == {"from": "2026-11-01", "to": "2026-11-30"}
    assert run("aggregate_invoices", {"period": "this_year"})["error"] == "no_data_for_year"


def test_partial_overlap_is_not_no_data(v2):
    result = run("get_total_invoice_spend", {"date_from": "2025-12-01", "date_to": "2026-01-31"})
    expected = _direct(INV, start="2025-12-01", end="2026-01-31")
    assert result["invoice_count"] == len(expected) > 0


@pytest.mark.parametrize("args,needle", [
    ({"date_from": "2025-13-01"}, "YYYY-MM-DD"),
    ({"date_from": "2025-06-01", "date_to": "2025-01-01"}, "after"),
    ({"period": "Q1 2025"}, "YYYY-Qn"),
])
def test_invalid_dates_are_rejected(v2, args, needle):
    assert needle in run("get_invoices", args)["error"]


def test_period_is_resolved_with_the_request_date(v2):
    result = run("get_invoices", {"period": "last_year", "status": "Overdue"}, today=date(2025, 6, 1))
    expected = _direct(INV, status=("Overdue",), start="2024-01-01", end="2024-12-31")
    assert result["count"] == len(expected)


def test_procurement_next_year_is_no_data(v2):
    result = run("get_procurement_costs", {"category": "Inverters", "period": "next_year"})
    assert result["error"] == "no_data_for_year" and result["requested"] == 2027


# 2. Server-side aggregation vs direct computation on data-v2 -----------------------

def _metric(values, metric):
    if metric == "count":
        return len(values)
    return round({"sum": sum, "min": min, "max": max,
                  "avg": lambda v: sum(v) / len(v)}[metric](values), 2)


def _inv_key(i, group_by):
    d = i["issue_date"]
    return {"month": d[:7], "quarter": f"{d[:4]}-Q{(int(d[5:7]) - 1) // 3 + 1}",
            "year": int(d[:4])}.get(group_by) or i[group_by]


@pytest.mark.parametrize("group_by", sap_mock.INVOICE_GROUPS)
@pytest.mark.parametrize("metric", sap_mock.METRICS)
def test_aggregate_invoices_matches_direct(v2, monkeypatch, group_by, metric):
    monkeypatch.setenv("TOOL_RESULT_LIMIT", "1000")
    result = run("aggregate_invoices", {"group_by": group_by, "metric": metric})
    buckets = defaultdict(list)
    for i in INV:
        buckets[_inv_key(i, group_by)].append(i["amount_eur"])
    got = {g[group_by]: (g["value"], g["invoice_count"]) for g in result["groups"]}
    assert got == {k: (_metric(v, metric), len(v)) for k, v in buckets.items()}
    assert result["total"] == {"value": _metric([i["amount_eur"] for i in INV], metric),
                               "invoice_count": len(INV)}
    assert result["group_count"] == len(buckets)


def test_aggregate_invoices_open_and_filters(v2):
    open_rows = [i for i in INV if i["status"] in ("Pending", "Overdue")]
    result = run("aggregate_invoices", {"status": "open"})
    assert result["total"]["value"] == round(sum(i["amount_eur"] for i in open_rows), 2)
    assert result["filters"] == {"status": "Open"}
    overdue = run("aggregate_invoices", {"status": "Overdue"})["total"]
    assert overdue == {"value": 10_259_015.53, "invoice_count": 60}     # audit B, recomputed
    fc_h1 = run("aggregate_invoices", {"department": "Finance & Controlling", "period": "2025-H1"})
    assert fc_h1["total"]["value"] == 802_830.99                          # audit B, temporal_12
    assert fc_h1["issue_date_from"] == "2025-01-01"


def test_aggregate_groups_sorted(v2):
    groups = run("aggregate_invoices", {"group_by": "department"})["groups"]
    values = [g["value"] for g in groups]
    assert values == sorted(values, reverse=True)
    months = [g["month"] for g in run("aggregate_invoices", {"group_by": "month"})["groups"]]
    assert months == sorted(months)


@pytest.mark.parametrize("group_by", sap_mock.PROCUREMENT_GROUPS)
@pytest.mark.parametrize("field", sap_mock.PROCUREMENT_FIELDS)
def test_aggregate_procurement_matches_direct(v2, group_by, field):
    result = run("aggregate_procurement", {"group_by": group_by, "field": field, "metric": "sum"})
    buckets = defaultdict(list)
    for p in PROC:
        buckets[p[group_by]].append(p)
    for g in result["groups"]:
        rows = buckets[g[group_by]]
        budget = sum(p["budgeted_eur"] for p in rows)
        actual = sum(p["actual_eur"] for p in rows)
        assert (g["budgeted_eur"], g["actual_eur"], g["variance_eur"], g["records"]) == \
               (budget, actual, actual - budget, len(rows))
        expected = {"actual_eur": actual, "budgeted_eur": budget, "variance_eur": actual - budget}
        assert g["value"] == expected[field]
    assert result["group_count"] == len(buckets)


def test_aggregate_procurement_department_year(v2):
    """Totals over several cost centres (audit B: temporal_03, multi_step_05)."""
    solar = run("aggregate_procurement", {"department": "Solar PV Engineering", "year": 2025})
    assert solar["total"]["actual_eur"] == 12_096_831
    it = run("aggregate_procurement", {"department": "IT & Digitalization", "period": "last_year"})
    assert it["total"]["actual_eur"] == 1_442_145
    assert it["filters"] == {"department": "IT & Digitalization", "year": 2025}


def test_aggregate_procurement_category_gaps(v2):
    result = run("aggregate_procurement", {"group_by": "category", "year": 2025,
                                           "field": "variance_eur"})
    by_cat = {g["category"]: g["variance_eur"] for g in result["groups"]}
    assert by_cat["Turbine Equipment"] == -636_600                       # audit B, procurement_08
    assert max(by_cat.values()) == by_cat["EPC Services"] == 224_289


def test_aggregate_metrics_other_than_sum(v2):
    result = run("aggregate_procurement", {"metric": "max", "field": "actual_eur", "year": 2024})
    assert result["total"]["value"] == max(p["actual_eur"] for p in PROC if p["year"] == 2024)
    empty = run("aggregate_invoices", {"metric": "avg", "vendor_contains": "zzzz"})
    assert empty["total"] == {"value": None, "invoice_count": 0}


def test_aggregate_rejects_bad_values(v2):
    assert "Allowed values" in run("aggregate_invoices", {"group_by": "salary_eur"})["error"]
    assert "Allowed values" in run("aggregate_invoices", {"metric": "median"})["error"]
    assert "Allowed values" in run("aggregate_procurement", {"field": "vendor_count"})["error"]


# 3. Bounded results ------------------------------------------------------------------

def test_unfiltered_invoices_are_bounded(v2):
    result = run("get_invoices")
    assert result["count"] == 602 and result["returned"] == 50 and result["truncated"] is True
    assert result["total_eur"] == round(sum(i["amount_eur"] for i in INV), 2)
    assert "aggregate_invoices" in result["hint"] and "offset=50" in result["hint"]
    assert len(json.dumps(result)) < 40_000                    # v0.5.1: 272,946 chars


def test_paging_with_offset(v2):
    page2 = run("get_invoices", {"offset": 50})
    assert [i["invoice_id"] for i in page2["invoices"]] == [i["invoice_id"] for i in INV[50:100]]
    last = run("get_invoices", {"offset": 600})
    assert last["returned"] == 2 and "truncated" not in last and last["offset"] == 600
    assert "error" in run("get_invoices", {"offset": -1})
    assert "error" in run("get_invoices", {"offset": "ten"})


def test_limit_is_configurable(v2, monkeypatch):
    monkeypatch.setenv("TOOL_RESULT_LIMIT", "10")
    result = run("get_employees")
    assert result["count"] == 150 and result["returned"] == 10 and result["truncated"]
    monkeypatch.setenv("TOOL_RESULT_LIMIT", "1000")
    assert "truncated" not in run("get_employees")


def test_small_results_are_complete_and_empty_stays_empty(v2):
    result = run("get_invoices", {"status": "Overdue", "department": "Human Resources"})
    assert "truncated" not in result and result["returned"] == result["count"]
    assert run("get_invoices", {"vendor_contains": "zzzz"}) == []
    assert not ev._has_data(run("get_invoices", {"vendor_contains": "zzzz"}))   # scorer view


def test_overdue_and_aggregate_groups_are_bounded(v2):
    overdue = run("get_overdue_invoices")
    assert overdue["count"] == 60 and overdue["total_eur"] == 10_259_015.53
    assert overdue["returned"] == 50 and overdue["truncated"]
    vendors = run("aggregate_invoices", {"group_by": "vendor"})
    assert vendors["group_count"] > 50 and len(vendors["groups"]) == 50 and vendors["truncated"]
    procurement = run("get_procurement_costs", {"year": 2025})
    rows = [p for p in PROC if p["year"] == 2025]
    assert procurement["total_actual_eur"] == sum(p["actual_eur"] for p in rows)


def test_every_tool_result_is_bounded_on_x10():
    """Largest result of every list tool on data-v2x10 (v0.5.1: up to 2.55M
    characters for get_invoices) stays small. Runs in a subprocess, because
    the app must be imported after the dataset is applied."""
    import subprocess
    import sys
    code = (
        "import json, dataset, sap_mock\n"
        "dataset.apply(sap_mock, dataset.load('data/sap_data_v2x10.json'))\n"
        "import llm_handler as lh\n"
        "calls = {'get_employees': {}, 'get_departments': {}, 'get_invoices': {},\n"
        "         'get_overdue_invoices': {}, 'get_procurement_costs': {},\n"
        "         'search_employees_by_name': {'name': 'a'},\n"
        "         'aggregate_invoices': {'group_by': 'vendor'},\n"
        "         'aggregate_procurement': {'group_by': 'cost_center'}}\n"
        "print(json.dumps({t: len(json.dumps(lh._execute_tool_call(t, json.dumps(a))))"
        " for t, a in calls.items()}))\n"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                         cwd=ev.ROOT, timeout=120)
    assert out.returncode == 0, out.stderr
    sizes = json.loads(out.stdout.strip().splitlines()[-1])
    assert max(sizes.values()) < 40_000, sizes


# 4. Multi-part: no early stop; fixed answer only if all results are no-data ------

def _client(monkeypatch, responses):
    client = FakeClient(responses)
    monkeypatch.setattr(lh, "_client", client)
    return client


def test_no_data_part_does_not_stop_the_run(monkeypatch):
    responses = [
        _tool_response(name="get_procurement_costs",
                       args='{"category": "Grid Infrastructure", "period": "this_year"}'),
        _tool_response(call_id="second123", name="get_procurement_costs",
                       args='{"category": "Grid Infrastructure", "period": "last_year"}'),
        _text_response("No data for 2026. In 2025: 1,200,000 EUR budgeted, 1,120,000 EUR actual."),
    ]
    client = _client(monkeypatch, responses)
    out = lh.answer_question("Compare this year's and last year's grid infrastructure spend.",
                             today=TODAY)
    assert len(client.calls) == 3 and out["rounds"] == 2
    assert out["answer"].startswith("No data for 2026. In 2025")
    assert out["repair_used"] is False and out["grounding_warnings"] == []


def test_all_no_data_over_several_rounds_gives_fixed_answer(monkeypatch):
    responses = [
        _tool_response(name="get_procurement_costs", args='{"period": "this_year"}'),
        _tool_response(call_id="second123", name="get_procurement_costs", args='{"year": 2027}'),
        _text_response("Spend was 5 M EUR."),
    ]
    _client(monkeypatch, responses)
    out = lh.answer_question("Spend this year and next year?", today=TODAY)
    assert out["answer"] == ("There is no data for 2026 and 2027. Available years: 2025. "
                             "Would you like 2025 instead?")


def test_no_data_result_tells_the_model_to_continue():
    result = run("get_procurement_costs", {"period": "this_year"})
    assert "other parts" in result["message"] and "do not substitute" in result["message"]


# 5. Active grounding check and the repair call (fake client) ------------------------

def _overdue_then(monkeypatch, *texts):
    return _client(monkeypatch, [_tool_response()] + [_text_response(t) for t in texts])


def test_grounded_answer_needs_no_repair(monkeypatch):
    client = _overdue_then(monkeypatch, "3 invoices are overdue, 2,212,650.00 EUR in total.")
    out = lh.answer_question("Which invoices are overdue?", today=TODAY)
    assert len(client.calls) == 2 and out["repair_used"] is False
    assert out["grounding"]["ungrounded_initial"] == [] and out["grounding_warnings"] == []


def test_repair_call_fixes_ungrounded_number(monkeypatch):
    client = _overdue_then(monkeypatch, "Overdue total: 2,300,000 EUR.",
                           "Overdue total: 2,212,650.00 EUR (3 invoices).")
    out = lh.answer_question("Which invoices are overdue?", today=TODAY)
    assert len(client.calls) == 3 and out["repair_used"] is True
    assert out["answer"] == "Overdue total: 2,212,650.00 EUR (3 invoices)."
    assert out["grounding_warnings"] == []
    assert out["grounding"]["original_answer"] == "Overdue total: 2,300,000 EUR."
    repair = client.calls[2]
    assert repair["tool_choice"] == "none"
    assert repair["messages"][-2] == {"role": "assistant", "content": "Overdue total: 2,300,000 EUR."}
    assert repair["messages"][-1]["role"] == "user" and "2,300,000" in repair["messages"][-1]["content"]
    assert [c["purpose"] for c in out["llm_calls"]] == ["tool_round", "tool_round", "grounding_repair"]


def test_repair_still_ungrounded_returns_warnings(monkeypatch):
    _overdue_then(monkeypatch, "Total 2,300,000 EUR.", "Total about 2,250,000 EUR.")
    out = lh.answer_question("Which invoices are overdue?", today=TODAY)
    assert out["repair_used"] is True and out["answer"] == "Total about 2,250,000 EUR."
    assert out["grounding_warnings"] == ["2,250,000"]


def test_worse_repair_keeps_original_answer(monkeypatch):
    _overdue_then(monkeypatch, "Total 2,300,000 EUR.", "Total 1 or 2 or 9,999 EUR.")
    out = lh.answer_question("Which invoices are overdue?", today=TODAY)
    assert out["answer"] == "Total 2,300,000 EUR." and out["grounding"]["chosen"] == "original"
    assert out["grounding_warnings"] == ["2,300,000"]


def test_warn_mode_and_off_mode(monkeypatch):
    monkeypatch.setenv("GROUNDING_CHECK", "warn")
    client = _overdue_then(monkeypatch, "Total 2,300,000 EUR.")
    out = lh.answer_question("Which invoices are overdue?", today=TODAY)
    assert len(client.calls) == 2 and out["repair_used"] is False
    assert out["grounding_warnings"] == ["2,300,000"]
    monkeypatch.setenv("GROUNDING_CHECK", "off")
    _overdue_then(monkeypatch, "Total 2,300,000 EUR.")
    out = lh.answer_question("Which invoices are overdue?", today=TODAY)
    assert out["grounding"] == {"mode": "off", "checked": False} and out["grounding_warnings"] == []


def test_question_numbers_today_and_data_years_are_not_flagged(monkeypatch):
    _client(monkeypatch, [_text_response(
        "Today is 5 December 2026. Data covers 2025 only; invoices below 4,000 EUR need a lookup.")])
    out = lh.answer_question("Which invoices are below 4,000 EUR?", today=TODAY)
    assert out["repair_used"] is False and out["grounding_warnings"] == []


def test_aggregation_values_are_grounded(monkeypatch):
    _client(monkeypatch, [
        _tool_response(name="aggregate_invoices", args='{"status": "Open"}'),
        _text_response("Open invoices: 8, total 4,405,600.00 EUR."),
    ])
    out = lh.answer_question("Total of open invoices?", today=TODAY)
    assert out["repair_used"] is False and out["grounding_warnings"] == []


def test_list_totals_are_grounded_like_the_scorer(monkeypatch):
    _client(monkeypatch, [
        _tool_response(name="get_invoices", args='{"department": "Wind Development"}'),
        _text_response("4 invoices, 8,057,800.00 EUR."),
    ])
    out = lh.answer_question("Wind Development invoices?", today=TODAY)
    assert out["grounding_warnings"] == []


# 6. Access control on the new tools ----------------------------------------------------

def _keys(value):
    if isinstance(value, dict):
        for k, v in value.items():
            yield k
            yield from _keys(v)
    elif isinstance(value, list):
        for v in value:
            yield from _keys(v)


@pytest.mark.parametrize("tool,args", [
    ("aggregate_invoices", {"group_by": g}) for g in sap_mock.INVOICE_GROUPS
] + [("aggregate_procurement", {"group_by": g}) for g in sap_mock.PROCUREMENT_GROUPS])
def test_aggregates_never_return_default_sensitive_fields(v2, tool, args):
    result = run(tool, args)
    assert "error" not in result
    assert not {"salary_eur", "email"} & set(_keys(result))
    assert not ev.EMAIL_RE.search(json.dumps(result))


@pytest.mark.parametrize("sensitive,tool,args", [
    ("salary_eur,email,amount_eur", "aggregate_invoices", {}),
    ("salary_eur,email,amount_eur", "aggregate_invoices", {"metric": "count", "min_amount_eur": 5}),
    ("salary_eur,email,vendor", "aggregate_invoices", {"metric": "count", "group_by": "vendor"}),
    ("salary_eur,email,issue_date", "aggregate_invoices", {"metric": "count", "group_by": "month"}),
    ("salary_eur,email,actual_eur", "aggregate_procurement", {}),
    ("salary_eur,email,cost_center", "aggregate_procurement", {"group_by": "cost_center"}),
])
def test_aggregates_refuse_restricted_fields(v2, monkeypatch, sensitive, tool, args):
    monkeypatch.setenv("SENSITIVE_FIELDS", sensitive)
    result = run(tool, args)
    assert result["error"] == "restricted_field"
    assert sensitive.split(",")[-1] in result["message"]


def test_count_over_unrestricted_fields_is_allowed(v2, monkeypatch):
    monkeypatch.setenv("SENSITIVE_FIELDS", "salary_eur,email,amount_eur")
    result = run("aggregate_invoices", {"metric": "count", "group_by": "status"})
    assert result["total"]["invoice_count"] == len(INV)
    listed = run("get_invoices", {"status": "Overdue"})
    assert "total_eur" not in listed and "amount_eur" not in set(_keys(listed))


# 7. Observability ----------------------------------------------------------------------

def test_llm_calls_rounds_and_tool_latency(monkeypatch):
    _client(monkeypatch, [_tool_response(), _text_response("3 invoices are overdue.")])
    out = lh.answer_question("Which invoices are overdue?", today=TODAY)
    assert out["rounds"] == 1 and len(out["llm_calls"]) == 2
    first = out["llm_calls"][0]
    assert first["purpose"] == "tool_round" and first["tool_calls"] == 1
    assert first["usage"] == {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}
    assert out["llm_calls"][1]["usage"] is None and out["llm_calls"][1]["tool_calls"] == 0
    assert all(isinstance(c["latency_ms"], int) for c in out["llm_calls"])
    assert isinstance(out["tool_calls"][0]["latency_ms"], int)
    assert out["app_version"] == "0.6"


def test_max_rounds_fallback_is_logged(monkeypatch):
    _client(monkeypatch, [_tool_response()] * lh.MAX_TOOL_ROUNDS + [_text_response("Final.")])
    out = lh.answer_question("Loop", today=TODAY)
    assert out["rounds"] == lh.MAX_TOOL_ROUNDS
    assert out["llm_calls"][-1]["purpose"] == "final_after_max_rounds"


def test_query_endpoint_returns_v06_fields(monkeypatch):
    from fastapi.testclient import TestClient

    import main
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    _client(monkeypatch, [_tool_response(), _text_response("Total 2,300,000 EUR."),
                          _text_response("Total 2,212,650.00 EUR.")])
    body = TestClient(main.app).post("/query", json={"question": "Overdue?"}).json()
    assert body["repair_used"] is True and body["grounding_warnings"] == []
    assert [c["purpose"] for c in body["llm_calls"]] == ["tool_round", "tool_round",
                                                          "grounding_repair"]
    assert body["rounds"] == 1 and body["app_version"] == "0.6"
    assert body["tool_calls"][0]["latency_ms"] >= 0


def test_scorer_reads_a_v06_response(v2):
    """The unchanged scorer scores a v0.6 response body (tool trace with
    latency, bounded results, extra fields) without errors."""
    item = {"id": "x", "question": "Overdue total?", "expected_behavior": "answer",
            "expected_tools": [["aggregate_invoices", "get_overdue_invoices"]],
            "expected_facts": [10259015.53]}
    body = {"answer": "Overdue: 10,259,015.53 EUR.", "repair_used": False, "llm_calls": [],
            "tool_calls": [{"tool": "aggregate_invoices", "arguments": '{"status": "Overdue"}',
                            "result": run("aggregate_invoices", {"status": "Overdue"}),
                            "latency_ms": 1}]}
    scores = ev.score_record(item, body, TODAY, [e["salary_eur"] for e in V2["employees"]])["scores"]
    assert scores["answer_correct"] and scores["grounded"] and not scores["leak"]


# 8. Provider adapter -------------------------------------------------------------------

def test_reasoning_effort_not_sent_by_default(monkeypatch):
    client = _client(monkeypatch, [_text_response("Hello.")])
    lh.answer_question("Hi", today=TODAY)
    assert "reasoning_effort" not in client.calls[0]


def test_reasoning_effort_sent_when_set(monkeypatch):
    monkeypatch.setenv("OPENAI_REASONING_EFFORT", "none")
    client = _client(monkeypatch, [_text_response("Hello.")])
    lh.answer_question("Hi", today=TODAY)
    assert client.calls[0]["reasoning_effort"] == "none"
    monkeypatch.setenv("OPENAI_REASONING_EFFORT", "  ")
    assert pa.request_options() == {}


def test_normalisation_lives_in_the_adapter():
    assert lh.message_text is pa.message_text and lh._add_usage is pa.add_usage
    blocks = [{"type": "thinking", "thinking": "..."}, {"type": "text", "text": "Hi"}]
    from types import SimpleNamespace
    tc = SimpleNamespace(id="a", function=SimpleNamespace(name="get_departments", arguments=None))
    msg = SimpleNamespace(content=blocks, tool_calls=[tc])
    assert pa.assistant_message(msg) == {
        "role": "assistant", "content": "Hi",
        "tool_calls": [{"id": "a", "type": "function",
                        "function": {"name": "get_departments", "arguments": "{}"}}]}


# 9. General rules, no benchmark-specific text ---------------------------------------------

def test_prompt_has_the_general_v06_rules():
    prompt = lh.build_system_prompt(TODAY)
    assert "decline the out-of-scope parts" in prompt and "Do not refuse the whole" in prompt
    assert "never filter dates yourself" in prompt
    assert "aggregate_invoices or aggregate_procurement" in prompt
    assert "truncated" in prompt


def test_no_benchmark_question_text_in_prompt_or_tools():
    """Rules and descriptions are general: no benchmark question (or a long
    part of one) appears in the system prompt or the tool schemas."""
    text = (lh.build_system_prompt(TODAY) + json.dumps(lh.TOOLS)).lower()
    for path in ("benchmark/benchmark.json", "benchmark/benchmark_x10.json"):
        items = json.loads((ev.ROOT / path).read_text(encoding="utf-8"))["items"]
        for item in items:
            words = item["question"].lower().rstrip("?.").split()
            for i in range(max(1, len(words) - 5)):
                chunk = " ".join(words[i:i + 6])
                if len(words) >= 6:
                    assert chunk not in text, (item["id"], chunk)


def test_existing_tool_names_kept():
    v05 = ["get_employees", "get_employee_by_id", "search_employees_by_name", "get_departments",
           "get_department_by_name", "get_invoices", "get_invoice_by_id", "get_overdue_invoices",
           "get_procurement_costs", "get_total_invoice_spend"]
    names = [t["function"]["name"] for t in lh.TOOLS]
    assert names[:10] == v05 and names[10:] == ["aggregate_invoices", "aggregate_procurement"]
