"""Offline tests for the v0.3 changes (no API calls). Run with: python -m pytest"""

from __future__ import annotations

from datetime import date

import pytest

import llm_handler as lh
import sap_mock


@pytest.fixture(autouse=True)
def default_env(monkeypatch):
    monkeypatch.delenv("SENSITIVE_FIELDS", raising=False)


def _description(tool_name):
    for t in lh.TOOLS:
        if t["function"]["name"] == tool_name:
            return t["function"]["description"]
    raise KeyError(tool_name)


# 1. Year guard ---------------------------------------------------------------

def test_year_without_data_returns_no_data_for_year():
    result = lh._execute_tool_call("get_procurement_costs", '{"year": 2026}')
    result.pop("message")                # v0.6: guidance text added to the error
    assert result == {"error": "no_data_for_year", "requested": 2026, "available": [2025]}


def test_year_guard_applies_with_other_filters():
    result = lh._execute_tool_call(
        "get_procurement_costs", '{"category": "Turbine Equipment", "year": 2026}'
    )
    assert result["error"] == "no_data_for_year"


def test_year_with_data_passes_through():
    result = lh._execute_tool_call(
        "get_procurement_costs", '{"category": "Turbine Equipment", "year": 2025}'
    )
    rows = result["records"]             # v0.6: bounded result with count
    assert result["count"] == 1 and rows[0]["actual_eur"] == 7_445_500


def test_year_as_numeric_string_is_normalised():
    assert lh._execute_tool_call("get_procurement_costs", '{"year": "2026"}')["error"] == "no_data_for_year"
    assert lh._execute_tool_call("get_procurement_costs", '{"year": "2025"}')["count"] == 14


def test_no_year_argument_is_unaffected():
    result = lh._execute_tool_call("get_procurement_costs", "{}")
    assert result["count"] == len(sap_mock.PROCUREMENT_COSTS)


def test_prompt_requires_stating_no_data_for_year():
    prompt = lh.build_system_prompt(date(2026, 12, 4))
    assert "no_data_for_year" in prompt
    assert "never pick a year because it has data" in prompt.lower()


# 2. Overdue invoices total ---------------------------------------------------

def test_overdue_invoices_return_count_and_total():
    result = lh._execute_tool_call("get_overdue_invoices", "{}")
    assert result["count"] == 3
    assert result["total_eur"] == 2_212_650.00
    assert {i["invoice_id"] for i in result["invoices"]} == {
        "INV-2025-1003", "INV-2025-2003", "INV-2025-4002"
    }


def test_overdue_total_matches_invoice_amounts():
    result = sap_mock.get_overdue_invoices()
    assert result["total_eur"] == round(sum(i["amount_eur"] for i in result["invoices"]), 2)
    assert result["count"] == len(result["invoices"])


def test_overdue_description_mentions_total():
    assert "total_eur" in _description("get_overdue_invoices")


# 3. "Open" invoices definition -----------------------------------------------

@pytest.mark.parametrize("tool", ["get_invoices", "get_total_invoice_spend", "aggregate_invoices"])
def test_open_invoices_defined_as_pending_plus_overdue(tool):
    # v0.6: totals of open invoices come from aggregate_invoices(status='Open').
    desc = _description(tool).lower()
    assert "pending + overdue" in desc and "open" in desc


def test_open_invoices_definition_gives_8_invoices():
    pending = lh._execute_tool_call("get_total_invoice_spend", '{"status": "Pending"}')
    overdue = lh._execute_tool_call("get_total_invoice_spend", '{"status": "Overdue"}')
    assert pending["invoice_count"] + overdue["invoice_count"] == 8
    assert pending["total_amount_eur"] + overdue["total_amount_eur"] == 4_405_600.00


# 4. Salary refusal wording ---------------------------------------------------

def test_available_employee_fields_exclude_sensitive():
    fields = lh.available_employee_fields()
    for f in ["department", "role", "location", "hire date"]:
        assert f in fields
    assert "salary eur" not in fields and "email" not in fields


def test_prompt_lists_all_available_employee_fields():
    prompt = lh.build_system_prompt(date(2026, 12, 4))
    assert ("list all employee fields that are available: "
            "employee id, name, role, department, location, hire date.") in prompt


def test_available_fields_follow_sensitive_setting(monkeypatch):
    monkeypatch.setenv("SENSITIVE_FIELDS", "salary_eur,email,location")
    assert "location" not in lh.available_employee_fields()
