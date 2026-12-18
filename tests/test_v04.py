"""Offline tests for the v0.4 changes: the `period` parameter (no API calls).
Run with: python -m pytest"""

from __future__ import annotations

from datetime import date

import pytest

import llm_handler as lh
from test_hardening import FakeClient, _text_response, _tool_response

TODAY = date(2026, 12, 4)


def _year_tools():
    return [t for t in lh.TOOLS if "year" in t["function"]["parameters"].get("properties", {})]


# Schema ------------------------------------------------------------------------

def test_every_tool_with_year_has_period_enum():
    tools = _year_tools()
    assert tools, "expected at least one tool with a year parameter"
    for t in tools:
        period = t["function"]["parameters"]["properties"]["period"]
        # v0.6: next_year added (models asked for it; v0.5.1 rejected it).
        assert period["enum"] == ["this_year", "last_year", "next_year"], t["function"]["name"]


def test_no_year_description_has_an_example_year():
    for t in _year_tools():
        desc = t["function"]["parameters"]["properties"]["year"]["description"]
        assert not any(ch.isdigit() for ch in desc), desc


# Resolution --------------------------------------------------------------------

def test_this_year_without_data_returns_no_data_for_year():
    result = lh._execute_tool_call(
        "get_procurement_costs", '{"category": "Turbine Equipment", "period": "this_year"}', TODAY
    )
    result.pop("message")                # v0.6: guidance text added to the error
    assert result == {"error": "no_data_for_year", "requested": 2026, "available": [2025]}


def test_last_year_resolves_to_data_year():
    result = lh._execute_tool_call(
        "get_procurement_costs", '{"category": "Turbine Equipment", "period": "last_year"}', TODAY
    )
    rows = result["records"]             # v0.6: bounded result with count
    assert result["count"] == 1 and rows[0]["year"] == 2025 and rows[0]["actual_eur"] == 7_445_500


def test_this_year_with_data_returns_data():
    result = lh._execute_tool_call("get_procurement_costs", '{"period": "this_year"}', date(2025, 6, 1))
    assert result["count"] == 14 and all(r["year"] == 2025 for r in result["records"])


def test_period_wins_over_year():
    result = lh._execute_tool_call(
        "get_procurement_costs", '{"year": 2025, "period": "this_year"}', TODAY
    )
    assert result["error"] == "no_data_for_year" and result["requested"] == 2026


def test_invalid_period_is_rejected():
    result = lh._execute_tool_call("get_procurement_costs", '{"period": "next_quarter"}', TODAY)
    assert "error" in result and "this_year" in result["error"]


def test_period_is_case_insensitive():
    result = lh._execute_tool_call("get_procurement_costs", '{"period": "THIS_YEAR"}', TODAY)
    assert result["error"] == "no_data_for_year"


def test_explicit_year_still_works():
    result = lh._execute_tool_call("get_procurement_costs", '{"year": 2025}', TODAY)
    assert result["count"] == 14


def test_default_today_is_used_when_not_given():
    result = lh._execute_tool_call("get_procurement_costs", '{"period": "this_year"}')
    expected_year = date.today().year
    if expected_year in lh.data_years():
        assert "count" in result
    else:
        assert result["requested"] == expected_year


# Prompt --------------------------------------------------------------------------

def test_prompt_requires_period_for_relative_words():
    prompt = lh.build_system_prompt(TODAY)
    assert "always use the tool's period parameter" in prompt
    assert "never the year parameter" in prompt


# Loop: answer_question passes its date to the tools ------------------------------

def test_answer_question_resolves_period_with_its_date(monkeypatch):
    client = FakeClient([
        _tool_response(name="get_procurement_costs",
                       args='{"category": "Turbine Equipment", "period": "this_year"}'),
        _text_response("No 2026 data."),
    ])
    monkeypatch.setattr(lh, "_client", client)
    out = lh.answer_question("How much did we spend on turbine equipment this year?", today=TODAY)
    result = dict(out["tool_calls"][0]["result"])
    result.pop("message")
    assert result == {"error": "no_data_for_year", "requested": 2026, "available": [2025]}
    # v0.6: the model gets its next round (no early stop); since every tool
    # result is still no-data, the answer is the fixed one written in code.
    assert len(client.calls) == 2
    assert out["answer"].startswith("There is no data for 2026.")
