"""Offline tests for v0.5: fixed no-data answer and number grounding.
No API calls. Run with: python -m pytest"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

import grounding
import llm_handler as lh
from test_hardening import FakeClient, _text_response, _tool_response

TODAY = date(2026, 12, 4)
EVIDENCE = Path(__file__).resolve().parent.parent / "docs" / "evidence"
NO_DATA_2026 = {"error": "no_data_for_year", "requested": 2026, "available": [2025]}
FIXED_2026 = "There is no data for 2026. Available years: 2025. Would you like 2025 instead?"


# 1. Fixed answer for all-no_data runs -----------------------------------------

def test_no_data_answer_text():
    assert lh.no_data_answer([NO_DATA_2026]) == FIXED_2026


def test_no_data_answer_several_years():
    results = [
        {"error": "no_data_for_year", "requested": 2026, "available": [2024, 2025]},
        {"error": "no_data_for_year", "requested": 2023, "available": [2024, 2025]},
    ]
    assert lh.no_data_answer(results) == (
        "There is no data for 2023 and 2026. Available years: 2024, 2025. "
        "Would you like 2025 instead?"
    )


def test_no_data_answer_without_available_years():
    result = {"error": "no_data_for_year", "requested": 2026, "available": []}
    assert lh.no_data_answer([result]) == "There is no data for 2026. No other years are available."


def _install(monkeypatch, responses):
    client = FakeClient(responses)
    monkeypatch.setattr(lh, "_client", client)
    return client


def test_all_no_data_gives_the_fixed_answer(monkeypatch):
    # v0.6: no early stop after the first round. The model answers (here with
    # an invented figure); because every tool result is no-data, the code
    # replaces it with the fixed answer.
    client = _install(monkeypatch, [
        _tool_response(name="get_procurement_costs",
                       args='{"category": "Turbine Equipment", "period": "this_year"}'),
        _text_response("Turbine spend this year was 7.4 M EUR."),
    ])
    out = lh.answer_question("How much did we spend on turbine equipment this year?", today=TODAY)
    assert out["answer"] == FIXED_2026
    assert len(client.calls) == 2
    trace = out["tool_calls"][0]
    assert trace["tool"] == "get_procurement_costs"
    assert {k: v for k, v in trace["result"].items() if k != "message"} == NO_DATA_2026
    assert out["usage"]["total_tokens"] == 15 and isinstance(out["latency_ms"], int)
    assert out["repair_used"] is False and out["grounding"]["code_written_answer"] is True


def test_mixed_results_still_use_the_llm(monkeypatch):
    first = _tool_response(name="get_procurement_costs", args='{"period": "this_year"}')
    second = _tool_response(call_id="xyz987abc", name="get_overdue_invoices", args="{}")
    first.choices[0].message.tool_calls += second.choices[0].message.tool_calls
    client = _install(monkeypatch, [first, _text_response("Model answer.")])
    out = lh.answer_question("Turbine spend this year and overdue invoices?", today=TODAY)
    assert out["answer"] == "Model answer."
    assert len(client.calls) == 2


def test_no_tool_calls_still_use_the_llm(monkeypatch):
    client = _install(monkeypatch, [_text_response("Which data do you mean?")])
    assert lh.answer_question("Show me the numbers", today=TODAY)["answer"] == "Which data do you mean?"
    assert len(client.calls) == 1


# 2. Number grounding --------------------------------------------------------

def test_v04_run4_hallucination_is_detected():
    """The real v0.4 run 4 answer: 12.4 M EUR with only a no_data result."""
    runs = json.loads((EVIDENCE / "v0.4_step2_period_param.json").read_text(encoding="utf-8"))
    run4 = runs[3]["body"]
    assert "12.4 M EUR" in run4["answer"]
    tool_results = [t["result"] for t in run4["tool_calls"]]
    assert grounding.find_ungrounded_numbers(run4["answer"], tool_results) == ["12.4 M"]


@pytest.mark.parametrize("run", [0, 1, 2, 4])
def test_v04_other_runs_are_grounded(run):
    body = json.loads((EVIDENCE / "v0.4_step2_period_param.json").read_text(encoding="utf-8"))[run]["body"]
    assert grounding.find_ungrounded_numbers(body["answer"], [t["result"] for t in body["tool_calls"]]) == []


def test_fixed_answer_is_grounded():
    assert grounding.find_ungrounded_numbers(FIXED_2026, [NO_DATA_2026]) == []


@pytest.mark.parametrize("text,tool_value", [
    ("1,234 EUR", 1234),              # US thousands
    ("1.234 EUR", 1234),              # German thousands
    ("1.234", 1.234),                 # same text read as a decimal
    ("2,212,650.00 EUR", 2_212_650),
    ("2.212.650,00 EUR", 2_212_650),
    ("8 500 000 EUR", 8_500_000),     # space thousands
    ("12.4 M EUR", 12_400_000),
    ("12,4 Mio. EUR", 12_400_000),
    ("7.4 M EUR", 7_445_500),         # rounded at the precision shown
    ("7.4 million", 7_445_500),
    ("250k", 250_000),
    ("1.2 bn", 1_200_000_000),
])
def test_formats_are_grounded(text, tool_value):
    assert grounding.find_ungrounded_numbers(f"Spend was {text}.", {"v": tool_value}) == []


@pytest.mark.parametrize("text,tool_value", [
    ("12.4 M EUR", 7_445_500),
    ("7.5 M EUR", 7_445_500),         # 7.4455 M does not round to 7.5
    ("1,235", 1234),
])
def test_wrong_numbers_are_ungrounded(text, tool_value):
    assert grounding.find_ungrounded_numbers(f"Spend was {text}.", {"v": tool_value}) == [text.split(" EUR")[0]]


def test_ids_dates_and_counts_from_tool_results_are_grounded():
    invoices = [{"invoice_id": "INV-2025-1003", "due_date": "2025-04-18", "amount_eur": 1_875_000.0},
                {"invoice_id": "INV-2025-2003", "due_date": "2025-04-29", "amount_eur": 276_450.0}]
    answer = "2 overdue invoices: INV-2025-1003 (1,875,000 EUR, due 2025-04-18) and INV-2025-2003."
    assert grounding.find_ungrounded_numbers(answer, invoices) == []


def test_allowed_numbers():
    answer = "As of 2026-12-04 there are 0 records."
    assert grounding.find_ungrounded_numbers(answer, [], allowed=[2026, 12, 4, 0]) == []


def test_numbers_inside_words_are_ignored():
    assert grounding.extract_numbers("Q1 E10002 mp3") == []
