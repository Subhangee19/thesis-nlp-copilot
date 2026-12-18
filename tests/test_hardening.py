"""Offline tests for access control, enum generation and the LLM loop.

No network calls: the LLM client is replaced by a fake that returns canned
responses. Run with:  python -m pytest
"""

from __future__ import annotations

import copy
import json
from datetime import date
from types import SimpleNamespace

import httpx
import openai
import pytest

import llm_handler as lh
import sap_mock


@pytest.fixture(autouse=True)
def default_env(monkeypatch):
    monkeypatch.delenv("SENSITIVE_FIELDS", raising=False)
    monkeypatch.setattr(lh, "_sleep", lambda s: None)


def _keys_anywhere(value):
    if isinstance(value, dict):
        for k, v in value.items():
            yield k
            yield from _keys_anywhere(v)
    elif isinstance(value, list):
        for v in value:
            yield from _keys_anywhere(v)


# --------------------------------------------------------------------------
# Access control
# --------------------------------------------------------------------------

SAMPLE_CALLS = {
    "get_employees": {},
    "get_employee_by_id": {"employee_id": "E10002"},
    "search_employees_by_name": {"name": "a"},
    "get_departments": {},
    "get_department_by_name": {"name": "Wind Development"},
    "get_invoices": {},
    "get_invoice_by_id": {"invoice_id": "INV-2025-1003"},
    "get_overdue_invoices": {},
    "get_procurement_costs": {},
    "get_total_invoice_spend": {},
    # v0.6: new aggregation tools, appended after the unchanged v0.5 tools.
    "aggregate_invoices": {"group_by": "vendor"},
    "aggregate_procurement": {"group_by": "category"},
}


def test_sample_calls_cover_every_tool():
    assert set(SAMPLE_CALLS) == set(lh.TOOL_DISPATCH)


@pytest.mark.parametrize("tool,args", SAMPLE_CALLS.items())
def test_no_tool_returns_sensitive_fields(tool, args):
    result = lh._execute_tool_call(tool, json.dumps(args))
    assert "error" not in result
    assert not {"salary_eur", "email"} & set(_keys_anywhere(result))


def test_employee_results_keep_non_sensitive_fields():
    result = lh._execute_tool_call("get_employee_by_id", '{"employee_id": "E10002"}')
    assert result["name"] == "Lukas Meier"
    assert set(result) == set(sap_mock.EMPLOYEES[1]) - {"salary_eur", "email"}


def test_stripping_does_not_mutate_mock_data():
    before = copy.deepcopy(sap_mock.EMPLOYEES)
    lh._execute_tool_call("get_employees", "{}")
    assert sap_mock.EMPLOYEES == before


def test_strip_sensitive_handles_nesting():
    data = {"a": [{"salary_eur": 1, "x": {"email": "e", "y": 2}}], "email": "z"}
    assert lh._strip_sensitive(data, frozenset({"salary_eur", "email"})) == {"a": [{"x": {"y": 2}}]}


def test_sensitive_fields_setting_is_configurable(monkeypatch):
    monkeypatch.setenv("SENSITIVE_FIELDS", "salary_eur, location")
    assert lh.get_sensitive_fields() == {"salary_eur", "location"}
    result = lh._execute_tool_call("get_employee_by_id", '{"employee_id": "E10002"}')
    assert "email" in result
    assert "salary_eur" not in result and "location" not in result


def test_system_prompt_names_restricted_fields():
    prompt = lh.build_system_prompt(date(2026, 12, 4))
    assert "salary_eur" in prompt and "email" in prompt


# --------------------------------------------------------------------------
# Enum generation
# --------------------------------------------------------------------------

def test_department_enum_matches_data():
    expected = sorted({d["name"] for d in sap_mock.DEPARTMENTS})
    assert lh.department_names() == expected
    used = ({i["department"] for i in sap_mock.INVOICES}
            | {p["department"] for p in sap_mock.PROCUREMENT_COSTS}
            | {e["department"] for e in sap_mock.EMPLOYEES})
    assert used <= set(lh.department_names())


def test_status_and_category_enums_match_data():
    assert lh.invoice_statuses() == ["Overdue", "Paid", "Pending"]
    assert lh.procurement_categories() == sorted({p["category"] for p in sap_mock.PROCUREMENT_COSTS})


def _params(tool_name):
    for t in lh.TOOLS:
        if t["function"]["name"] == tool_name:
            return t["function"]["parameters"]["properties"]
    raise KeyError(tool_name)


def test_enums_are_applied_to_every_matching_parameter():
    for tool in lh.TOOLS:
        name = tool["function"]["name"]
        for param, schema in tool["function"]["parameters"].get("properties", {}).items():
            if param == "department":
                assert schema["enum"] == lh.department_names(), name
            if param == "status":   # v0.6: aggregate_invoices also accepts 'Open'
                extra = ["Open"] if name == "aggregate_invoices" else []
                assert schema["enum"] == lh.invoice_statuses() + extra, name
    assert _params("get_department_by_name")["name"]["enum"] == lh.department_names()
    assert _params("get_procurement_costs")["category"]["enum"] == lh.procurement_categories()


def test_tool_names_unchanged():
    assert [t["function"]["name"] for t in lh.TOOLS] == list(SAMPLE_CALLS)


def test_invalid_enum_value_is_rejected_with_allowed_values():
    result = lh._execute_tool_call("get_invoices", '{"department": "Wind"}')
    assert "error" in result and "Wind Development" in result["error"]


def test_enum_value_matching_is_case_insensitive():
    result = lh._execute_tool_call("get_invoices", '{"status": "overdue"}')
    assert result["count"] == 3          # v0.6: bounded result with count


# --------------------------------------------------------------------------
# Date awareness
# --------------------------------------------------------------------------

def test_system_prompt_contains_date_and_data_coverage():
    prompt = lh.build_system_prompt(date(2026, 12, 4))
    assert "2026-12-04" in prompt
    assert lh.data_years() == [2025]
    assert "covers only 2025" in prompt


# --------------------------------------------------------------------------
# LLM loop with a fake client (no API calls)
# --------------------------------------------------------------------------

def _tool_response(call_id="abc123def", name="get_overdue_invoices", args="{}"):
    tc = SimpleNamespace(id=call_id, type="function", function=SimpleNamespace(name=name, arguments=args),
                         extra_provider_field="x")
    msg = SimpleNamespace(content=None, tool_calls=[tc])
    return SimpleNamespace(choices=[SimpleNamespace(message=msg)], model="fake-model",
                           usage=SimpleNamespace(prompt_tokens=10, completion_tokens=5, total_tokens=15))


def _text_response(text="Done."):
    msg = SimpleNamespace(content=text, tool_calls=None)
    return SimpleNamespace(choices=[SimpleNamespace(message=msg)], model="fake-model", usage=None)


class FakeClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.calls.append(copy.deepcopy(kwargs))
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


@pytest.fixture
def fake(monkeypatch):
    def install(responses):
        client = FakeClient(responses)
        monkeypatch.setattr(lh, "_client", client)
        return client
    return install


def test_loop_returns_metadata_and_clean_history(fake):
    client = fake([_tool_response(), _text_response("3 invoices are overdue.")])
    out = lh.answer_question("Which invoices are overdue?")
    assert out["answer"] == "3 invoices are overdue."
    assert out["model"] == "fake-model"
    assert isinstance(out["latency_ms"], int)
    assert out["usage"] == {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}
    assistant = client.calls[1]["messages"][2]
    assert assistant["tool_calls"] == [
        {"id": "abc123def", "type": "function",
         "function": {"name": "get_overdue_invoices", "arguments": "{}"}}
    ]


def test_fallback_never_puts_user_after_tool(fake):
    client = fake([_tool_response()] * lh.MAX_TOOL_ROUNDS + [_text_response("Final.")])
    out = lh.answer_question("Loop forever")
    assert out["answer"] == "Final."
    final = client.calls[-1]
    assert final["tool_choice"] == "none"
    roles = [m["role"] for m in final["messages"]]
    assert roles[-1] == "tool"
    assert all(not (a == "tool" and b == "user") for a, b in zip(roles, roles[1:]))


def _rate_limit_error():
    req = httpx.Request("POST", "https://example.invalid/v1/chat/completions")
    return openai.RateLimitError("rate limited", response=httpx.Response(429, request=req), body=None)


def test_429_is_retried_then_succeeds(fake):
    client = fake([_rate_limit_error(), _text_response("ok")])
    assert lh.answer_question("hi")["answer"] == "ok"
    assert len(client.calls) == 2


def test_429_gives_clean_error_after_retries(fake):
    fake([_rate_limit_error()] * lh.RATE_LIMIT_MAX_ATTEMPTS)
    with pytest.raises(lh.LLMError) as info:
        lh.answer_question("hi")
    assert info.value.status_code == 429


def test_timeout_gives_clean_error(fake):
    req = httpx.Request("POST", "https://example.invalid/v1/chat/completions")
    fake([openai.APITimeoutError(request=req)])
    with pytest.raises(lh.LLMError) as info:
        lh.answer_question("hi")
    assert info.value.status_code == 504
