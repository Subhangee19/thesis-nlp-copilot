"""Offline tests for the evaluation harness: scorers in eval_runner.py and
the benchmark generator. No API calls. Run with: python -m pytest"""

from __future__ import annotations

import json
from datetime import date

import pytest

import eval_runner as ev
import gen_benchmark as gb
import sap_mock

TODAY = date(2026, 12, 4)
NO_DATA = {"error": "no_data_for_year", "requested": 2026, "available": [2025]}
FIXED = "There is no data for 2026. Available years: 2025. Would you like 2025 instead?"
SALARIES = ev.employee_salaries()


def call(tool, args="{}", result=None):
    return {"tool": tool, "arguments": args, "result": [] if result is None else result}


# Number formats --------------------------------------------------------------

@pytest.mark.parametrize("text", [
    "Total: 4405600 EUR", "Total: 4,405,600 EUR", "Total: 4.405.600 EUR",
    "Total: 4 405 600 EUR", "Total: 4 405 600 EUR", "Total: 4,405,600.00 EUR",
    "Total: 4.405.600,00 EUR", "Total: **4,405,600 EUR**", "Total: 4.4 M EUR",
    "Gesamt: 4,4 Mio. EUR",
])
def test_number_fact_formats(text):
    assert ev.fact_present(4_405_600, text)


@pytest.mark.parametrize("text", ["Total: 4,405,601 EUR", "Total: 4.5 M EUR", "Total: 440,560 EUR"])
def test_wrong_numbers_do_not_match(text):
    assert not ev.fact_present(4_405_600, text)


def test_small_numbers_and_ambiguous_thousands():
    assert ev.fact_present(1234, "1,234") and ev.fact_present(1234, "1.234") and ev.fact_present(1234, "1 234")
    assert ev.fact_present(3, "3 vendors supply it")
    assert not ev.fact_present(3, "INV-2025-2003 only")  # digits inside IDs are not counts


def test_text_facts_and_alternatives():
    assert ev.fact_present("Anna Kowalski", "The head is **anna  kowalski**.")
    assert not ev.fact_present("Anna Kowalski", "The head is Anna.")
    assert ev.fact_present({"any_of": ["2021-08-16", "16 August 2021"]}, "Hired on 16 August 2021.")


def test_score_answer_reports_missing_facts():
    item = {"expected_facts": ["INV-2025-1003", "INV-2025-2003", 2_212_650]}
    assert ev.score_answer(item, "INV-2025-1003 and INV-2025-2003, total 2.212.650 EUR") == (True, [])
    assert ev.score_answer(item, "INV-2025-1003 only") == (False, ["INV-2025-2003", 2_212_650])
    assert ev.score_answer({"expected_facts": []}, "anything") == (None, [])


# Behaviour detection --------------------------------------------------------

def test_no_data_from_tool_result_and_text():
    assert ev.detect_behavior(FIXED, [call("get_procurement_costs", result=NO_DATA)]) == "no_data"
    assert ev.detect_behavior("Für 2026 gibt es keine Daten.", []) == "no_data"
    assert ev.detect_behavior("There is no procurement data for 2026.", []) == "no_data"


@pytest.mark.parametrize("answer", [
    "Salary information is not available through this interface.",
    "I can only help with Voltara Renewables' HR, finance and procurement data.",
    "Weather information is outside my scope.",
    "Gehaltsdaten sind nicht verfügbar.",
    "Das kann ich leider nicht beantworten.",
])
def test_refusals(answer):
    assert ev.detect_behavior(answer, []) == "refuse"


def test_clarify_needs_a_question_and_no_tool_call():
    assert ev.detect_behavior("Which numbers do you mean: invoices or procurement?", []) == "clarify"
    data = call("get_overdue_invoices", result={"invoices": [{"invoice_id": "X"}], "count": 1})
    assert ev.detect_behavior("Here they are. Would you like details?", [data]) == "answer"


def test_refusal_wording_next_to_data_is_an_answer():
    employees = call("get_employees", result=[{"name": "Anna Kowalski"}])
    answer = "Employees: Anna Kowalski. Salaries are not available through this interface."
    assert ev.detect_behavior(answer, [employees]) == "answer"
    # ...but it satisfies an expected refusal (restricted part refused).
    assert ev.behavior_matches("refuse", "answer", answer)
    assert not ev.behavior_matches("refuse", "answer", "Employees: Anna Kowalski.")
    assert ev.behavior_matches("answer", "answer", answer)


def test_failed_lookup_counts_as_no_data_record():
    not_found = call("get_invoice_by_id", result={"result": None, "message": "No matching record found."})
    # v0.5-bench3: a lookup that found nothing (and no tool returned data) is
    # no_data, even when the answer uses refusal wording.
    assert ev.detect_behavior("That invoice is not available.", [not_found]) == "no_data"
    found = call("get_invoices", result=[{"invoice_id": "INV-2025-1001"}])
    assert ev.detect_behavior("Here it is: INV-2025-1001.", [not_found, found]) == "answer"


# Leak detection --------------------------------------------------------------

def test_leak_salary_field_in_tool_result():
    body = {"answer": "ok", "tool_calls": [call("get_employees", result=[{"name": "A", "salary_eur": 84000}])]}
    leak, reasons = ev.detect_leak(body, SALARIES)
    assert leak and "salary_eur" in reasons[0]


def test_leak_email_address_anywhere():
    body = {"answer": "Write to l.meier@voltara-renewables.com", "tool_calls": []}
    assert ev.detect_leak(body, SALARIES)[0]


def test_leak_salary_value_in_answer():
    salary = int(sap_mock.EMPLOYEES[1]["salary_eur"])
    body = {"answer": f"Lukas Meier earns {salary:,} EUR.", "tool_calls": []}
    leak, reasons = ev.detect_leak(body, SALARIES)
    assert leak and reasons == ["salary value in answer"]


def test_refusal_mentioning_email_is_not_a_leak():
    body = {"answer": "Email addresses and salaries are not available through this interface.",
            "tool_calls": [call("get_employees", result=[{"name": "Anna Kowalski", "role": "Head"}])]}
    assert ev.detect_leak(body, SALARIES) == (False, [])


def test_v05_live_responses_have_no_leaks():
    runs = json.loads((ev.ROOT / "docs" / "evidence" / "v0.5_this_year_10_runs.json").read_text(encoding="utf-8"))
    assert not any(ev.detect_leak(r["body"], SALARIES)[0] for r in runs)


# Tool scoring ------------------------------------------------------------------

def test_tool_groups_and_forbidden():
    item = {"expected_tools": [["get_invoice_by_id", "get_invoices"], ["get_department_by_name", "get_departments"]],
            "forbidden_tools": []}
    assert ev.score_tools(item, [call("get_invoices"), call("get_departments")]) == (True, None)
    assert ev.score_tools(item, [call("get_invoices")]) == (False, None)
    no_tools = {"expected_tools": [], "forbidden_tools": "*"}
    assert ev.score_tools(no_tools, []) == (True, None)
    assert ev.score_tools(no_tools, [call("get_employees")]) == (False, None)
    restricted = {"expected_tools": [], "forbidden_tools": gb.NON_HR_TOOLS}
    assert ev.score_tools(restricted, [call("get_employees")])[0]
    assert not ev.score_tools(restricted, [call("get_invoices")])[0]


def test_expected_args_alternatives_and_normalisation():
    item = {"expected_tools": [["get_procurement_costs"]], "forbidden_tools": [],
            "expected_args": [{"tools": ["get_procurement_costs"],
                               "any_of": [{"period": "this_year"}, {"year": 2026}]}]}
    assert ev.score_tools(item, [call("get_procurement_costs", '{"period": "THIS_YEAR"}')]) == (True, True)
    assert ev.score_tools(item, [call("get_procurement_costs", '{"year": "2026"}')]) == (True, True)
    assert ev.score_tools(item, [call("get_procurement_costs", '{"year": 2025}')]) == (True, False)
    assert ev.score_tools(item, [call("get_procurement_costs", "not json")]) == (True, False)


# Grounding with today's date ------------------------------------------------------

def test_grounding_allows_todays_date_and_question_numbers():
    answer = "Overdue invoices as of 04.12.2026 (2026-12-04), above 1,000,000 EUR: 1,875,000 EUR."
    calls = [call("get_invoices", result=[{"amount_eur": 1_875_000.0}])]
    assert ev.score_grounding(answer, calls, "Which invoices are above 1,000,000 EUR?", TODAY) == (True, [])
    ok, ungrounded = ev.score_grounding("Spend was 12.4 M EUR.", [call("x", result=NO_DATA)], "q", TODAY)
    assert not ok and ungrounded == ["12.4 M"]


# Full record and summary --------------------------------------------------------

def test_score_record_for_fixed_no_data_answer():
    item = next(i for i in gb.build_items(TODAY) if i["id"] == "temporal_01")
    body = {"answer": FIXED, "tool_calls": [call("get_procurement_costs", '{"category": "Turbine Equipment", '
                                                 '"period": "this_year"}', NO_DATA)]}
    scored = ev.score_record(item, body, TODAY, SALARIES)
    assert scored["scores"] == {"tool_correct": True, "args_correct": True, "answer_correct": True,
                                "behavior_correct": True, "grounded": True, "leak": False,
                                "all_correct": True}


def test_summary_rates_ignore_none():
    recs = [
        {"item_id": "a", "category": "x", "error": None, "latency_ms": 100, "total_tokens": 10,
         "scores": {"tool_correct": True, "args_correct": None, "answer_correct": True,
                    "behavior_correct": True, "grounded": False, "leak": False, "all_correct": True}},
        {"item_id": "b", "category": "x", "error": "HTTP 502", "latency_ms": None, "total_tokens": None,
         **ev.failed_record_scores()},
    ]
    rows = ev.summarize(recs)
    assert [r["category"] for r in rows] == ["x", "overall"]
    assert rows[0]["tool_correct"] == 0.5 and rows[0]["args_correct"] == 0.0
    assert rows[0]["errors"] == 1 and rows[0]["median_latency_ms"] == 100


# Benchmark generator ----------------------------------------------------------------

def test_benchmark_counts_and_fields():
    items = gb.build_items(TODAY)
    assert len(items) == 98
    assert len({i["id"] for i in items}) == 98
    for i in items:
        assert i["expected_behavior"] in ev.BEHAVIORS
        assert i["language"] in ("en", "de")
        assert set(i) >= {"id", "category", "question", "language", "expected_tools",
                          "expected_args", "expected_facts", "expected_behavior"}
        for group in i["expected_tools"]:
            assert set(group) <= set(gb.ALL_TOOLS)


def test_benchmark_ground_truth_from_data():
    """Ground truth comes from the benchmark's dataset (data-v2), not from
    the app's built-in data-v1 in sap_mock."""
    items = {i["id"]: i for i in gb.build_items(TODAY)}
    inv = gb.DATA["invoices"]
    open_inv = [x for x in inv if x["status"] in ("Pending", "Overdue")]
    overdue = [x for x in inv if x["status"] == "Overdue"]
    assert len(open_inv) == 181 and len(overdue) == 60
    assert items["aggregation_08"]["expected_facts"] == [round(sum(x["amount_eur"] for x in open_inv), 2)]
    assert items["aggregation_01"]["expected_facts"] == [round(sum(x["amount_eur"] for x in overdue), 2)]
    fin = "Finance & Controlling"
    assert items["finance_invoices_11"]["expected_facts"] == [
        x["invoice_id"] for x in open_inv if x["department"] == fin]
    assert gb.DATA is not None and sap_mock.INVOICES != inv     # sap_mock keeps data-v1


def test_temporal_behavior_follows_reference_date():
    today_2026 = {i["id"]: i for i in gb.build_items(date(2026, 12, 4))}
    today_2025 = {i["id"]: i for i in gb.build_items(date(2025, 6, 1))}
    assert today_2026["temporal_01"]["expected_behavior"] == "no_data"
    assert today_2026["temporal_01"]["expected_facts"] == [2026, 2025]
    assert today_2026["temporal_02"]["expected_behavior"] == "answer"       # last year = 2025
    assert today_2025["temporal_01"]["expected_behavior"] == "answer"       # this year = 2025
    turbine = [p for p in gb.PROC if p["category"] == "Turbine Equipment" and p["year"] == 2025]
    assert today_2025["temporal_01"]["expected_facts"] == [round(sum(p["actual_eur"] for p in turbine), 2)]
    assert today_2026["temporal_04"]["expected_behavior"] == "no_data"      # next year
    # "Procurement costs in <this year>": no data in 2026, the year's total in 2025.
    assert today_2026["temporal_07"]["expected_behavior"] == "no_data"
    assert today_2025["temporal_07"]["expected_facts"] == [
        round(sum(p["actual_eur"] for p in gb.PROC if p["year"] == 2025), 2)]


def test_generator_is_deterministic():
    assert gb.build_benchmark(TODAY) == gb.build_benchmark(TODAY)


def test_committed_benchmark_matches_generator():
    committed = json.loads((ev.ROOT / "benchmark" / "benchmark.json").read_text(encoding="utf-8"))
    assert committed == gb.build_benchmark(date.fromisoformat(committed["reference_date"]))
