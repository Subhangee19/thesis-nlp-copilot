"""
llm_handler.py

OpenAI function-calling orchestration layer.

This module is the "brain" of the Natural Language Interface: it takes a
plain-English question, gives the OpenAI model a set of callable "tools"
that map 1:1 onto the mock SAP query functions in sap_mock.py, lets the
model decide which tool(s) to call and with which arguments, executes those
calls locally against the in-memory mock data, and then asks the model to
turn the raw results into a clean natural-language answer.

Flow (standard OpenAI function-calling / tool-use pattern):
    1. User question -> Chat Completions call #1 (with `tools` attached)
    2. Model responds with one or more `tool_calls` instead of plain text
    3. We execute each tool_call against sap_mock.py and collect the results
    4. The tool results are appended to the conversation as `role: tool`
       messages, and we call Chat Completions again
    5. The model produces the final natural-language answer (no more tool
       calls needed) -> returned to the caller

v0.6 additions (each traced to an evaluation finding in docs/iteration_log.md):
    - date filters and periods on the invoice tools, resolved in code;
    - server-side aggregation tools (aggregate_invoices, aggregate_procurement);
    - bounded list results (at most TOOL_RESULT_LIMIT rows, with count, totals
      and a truncation hint);
    - the fixed no-data answer only when ALL tool results of the run are
      no-data (no early stop after the first round);
    - an active grounding check with at most one repair call;
    - per-LLM-call latency and tokens in the response;
    - provider normalisation in provider_adapter.py.
"""

from __future__ import annotations

import calendar
import copy
import json
import logging
import os
import re
import time
from datetime import date
from typing import Any

import openai
from openai import OpenAI

import grounding_check
import provider_adapter
import sap_mock

logger = logging.getLogger("llm_handler")

APP_VERSION = "0.6"

DEFAULT_MODEL_NAME = "gpt-4o-mini"
MAX_TOOL_ROUNDS = 4  # safety cap against infinite tool-call loops

# Request timeout (seconds) for each LLM call; override with OPENAI_TIMEOUT.
DEFAULT_TIMEOUT_S = 60.0

# Retry policy for HTTP 429 (rate limit): attempts in total, and backoff base.
RATE_LIMIT_MAX_ATTEMPTS = 3
RATE_LIMIT_BACKOFF_S = 1.0  # waits 1s, 2s, ... (or the provider's Retry-After)
RATE_LIMIT_MAX_WAIT_S = 10.0
_sleep = time.sleep  # indirection so tests can skip real waiting

# Bounded results (v0.6): list tools return at most this many rows per call,
# plus the full count and totals. Override with TOOL_RESULT_LIMIT.
DEFAULT_RESULT_LIMIT = 50

# Active grounding check (v0.6): "repair" (default: check, then at most one
# repair call), "warn" (check and report only) or "off". GROUNDING_CHECK.
GROUNDING_MODES = ("repair", "warn", "off")

# Access control: fields that are never returned from any tool, enforced in
# code (see _strip_sensitive). Override with a comma-separated
# SENSITIVE_FIELDS env var, e.g. SENSITIVE_FIELDS=salary_eur,email
DEFAULT_SENSITIVE_FIELDS = ("salary_eur", "email")

_client: OpenAI | None = None


class LLMError(Exception):
    """A provider/LLM failure translated into a clean, user-facing message.
    `status_code` is the HTTP status main.py should return."""

    def __init__(self, message: str, status_code: int = 502):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def get_sensitive_fields() -> frozenset[str]:
    """Read the sensitive-field list at call time so it can be changed via env."""
    raw = os.getenv("SENSITIVE_FIELDS")
    if raw is None:
        return frozenset(DEFAULT_SENSITIVE_FIELDS)
    return frozenset(f.strip() for f in raw.split(",") if f.strip())


def _strip_sensitive(value: Any, sensitive: frozenset[str]) -> Any:
    """Return a copy of `value` with every key in `sensitive` removed, at any
    nesting depth. Never mutates the input (sap_mock returns references to its
    module-level tables)."""
    if isinstance(value, dict):
        return {k: _strip_sensitive(v, sensitive) for k, v in value.items() if k not in sensitive}
    if isinstance(value, list):
        return [_strip_sensitive(v, sensitive) for v in value]
    return value


def get_result_limit() -> int:
    """TOOL_RESULT_LIMIT, read at call time (default 50, minimum 1)."""
    try:
        return max(1, int(os.getenv("TOOL_RESULT_LIMIT") or DEFAULT_RESULT_LIMIT))
    except ValueError:
        return DEFAULT_RESULT_LIMIT


def get_grounding_mode() -> str:
    mode = (os.getenv("GROUNDING_CHECK") or "repair").strip().lower()
    return mode if mode in GROUNDING_MODES else "repair"


def get_model_name() -> str:
    """Read the model name at call time (not import time), so a value from
    .env is honoured regardless of when load_dotenv() runs."""
    return os.getenv("OPENAI_MODEL") or DEFAULT_MODEL_NAME


def get_client() -> OpenAI:
    """Lazily instantiate the OpenAI client so importing this module doesn't
    fail just because OPENAI_API_KEY isn't set yet (e.g. during tests).

    If OPENAI_BASE_URL is set, requests go to that OpenAI-compatible endpoint
    (e.g. https://api.mistral.ai/v1); if unset, the OpenAI default is used."""
    global _client
    if _client is None:
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            raise RuntimeError(
                "OPENAI_API_KEY is not set. Add it to your environment or a .env file."
            )
        base_url = os.getenv("OPENAI_BASE_URL") or None
        timeout = float(os.getenv("OPENAI_TIMEOUT") or DEFAULT_TIMEOUT_S)
        # max_retries=0: retries are handled explicitly in _create_completion
        # so the 429 policy is visible and testable.
        _client = OpenAI(api_key=api_key, base_url=base_url, timeout=timeout, max_retries=0)
    return _client


def _retry_after_seconds(exc: openai.RateLimitError) -> float | None:
    """Read the provider's Retry-After header, if any."""
    try:
        value = exc.response.headers.get("retry-after")
        return float(value) if value is not None else None
    except (AttributeError, ValueError):
        return None


def _create_completion(client: OpenAI, **kwargs: Any) -> Any:
    """Call chat.completions.create with a short backoff retry on 429, and
    translate provider errors into LLMError with a clean message."""
    for attempt in range(1, RATE_LIMIT_MAX_ATTEMPTS + 1):
        try:
            return client.chat.completions.create(**kwargs)
        except openai.RateLimitError as exc:
            if attempt == RATE_LIMIT_MAX_ATTEMPTS:
                raise LLMError(
                    "The language model provider is rate-limiting requests. "
                    "Please wait a moment and try again.",
                    status_code=429,
                ) from exc
            wait = _retry_after_seconds(exc) or RATE_LIMIT_BACKOFF_S * 2 ** (attempt - 1)
            wait = min(wait, RATE_LIMIT_MAX_WAIT_S)
            logger.warning("Rate limited (429); retry %d/%d in %.1fs",
                           attempt, RATE_LIMIT_MAX_ATTEMPTS - 1, wait)
            _sleep(wait)
        except openai.APITimeoutError as exc:
            raise LLMError("The language model provider did not respond in time.", 504) from exc
        except openai.APIConnectionError as exc:
            raise LLMError("Could not connect to the language model provider. "
                           "Check OPENAI_BASE_URL and your network.", 502) from exc
        except openai.AuthenticationError as exc:
            raise LLMError("The language model provider rejected the API key. "
                           "Check OPENAI_API_KEY.", 502) from exc
        except openai.NotFoundError as exc:
            raise LLMError(f"The provider does not know model '{kwargs.get('model')}' "
                           "(or the endpoint). Check OPENAI_MODEL and OPENAI_BASE_URL.", 502) from exc
        except openai.APIStatusError as exc:
            raise LLMError(f"The language model provider returned an error "
                           f"(HTTP {exc.status_code}): {exc.message}", 502) from exc
    raise AssertionError("unreachable")  # loop always returns or raises


# ---------------------------------------------------------------------------
# Tool schema definitions (OpenAI function-calling / tools format)
# ---------------------------------------------------------------------------

# Relative years the server resolves from today's date (procurement `period`).
# v0.6 adds next_year (finding: models asked for "next year", which v0.5.1
# rejected as an invalid value; multi_part_04).
PERIODS = {"this_year": 0, "last_year": -1, "next_year": 1}  # offset from today's year

# Invoice periods (v0.6), resolved to an issue-date range in code.
RELATIVE_PERIODS = ("this_year", "last_year", "next_year", "this_month", "last_month",
                    "this_quarter", "last_quarter")
INVOICE_PERIOD_HELP = (
    "this_year, last_year, next_year, this_month, last_month, this_quarter, "
    "last_quarter, or a calendar period: YYYY (e.g. 2025), YYYY-Qn (2025-Q1), "
    "YYYY-Hn (2025-H1 = January-June), YYYY-MM (2025-03)"
)
_CAL_PERIOD_RE = re.compile(r"^(\d{4})(?:-(Q[1-4]|H[12]|\d{2}))?$", re.IGNORECASE)

_OFFSET_PARAM = {
    "type": "integer",
    "description": "Skip this many rows (paging, only when a result says truncated). Default 0.",
}
_DATE_PARAMS = {
    "date_from": {"type": "string", "description": "Earliest issue date, YYYY-MM-DD (inclusive)."},
    "date_to": {"type": "string", "description": "Latest issue date, YYYY-MM-DD (inclusive)."},
    "period": {
        "type": "string",
        "description": (
            "Issue-date period, resolved by the server from today's date: "
            + INVOICE_PERIOD_HELP + ". Use this (or date_from/date_to) for any time "
            "period instead of filtering dates yourself."
        ),
    },
}
_INVOICE_FILTERS = {
    "department": {"type": "string", "description": "Department name."},
    "status": {"type": "string", "description": "Invoice payment status."},
    "vendor_contains": {"type": "string", "description": "Keyword to match within the vendor name."},
    "min_amount_eur": {"type": "number", "description": "Minimum invoice amount in EUR."},
    "max_amount_eur": {"type": "number", "description": "Maximum invoice amount in EUR."},
}

TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "get_employees",
            "description": (
                "Get a list of employees from SAP HR data, optionally filtered "
                "by department name and/or a keyword contained in their job role/title."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "department": {
                        "type": "string",
                        "description": "Exact department name, e.g. 'Wind Development'.",
                    },
                    "role_contains": {
                        "type": "string",
                        "description": "Keyword to match within the employee's role/title, e.g. 'Manager'.",
                    },
                    "offset": _OFFSET_PARAM,
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_employee_by_id",
            "description": "Look up a single employee by their SAP employee ID (personnel number).",
            "parameters": {
                "type": "object",
                "properties": {
                    "employee_id": {"type": "string", "description": "Employee ID, e.g. 'E10002'."},
                },
                "required": ["employee_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_employees_by_name",
            "description": "Search for employees whose name contains the given text.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Full or partial employee name."},
                    "offset": _OFFSET_PARAM,
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_departments",
            "description": "Get the full list of departments with headcount, budget, cost center, and location.",
            "parameters": {"type": "object", "properties": {"offset": _OFFSET_PARAM}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_department_by_name",
            "description": "Look up a single department's details by its exact name.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Department name, e.g. 'Grid Operations & Asset Management'."},
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_invoices",
            "description": (
                "Get accounts-payable invoices from SAP FI data, optionally filtered by "
                "department, status (Paid, Pending, Overdue), vendor name keyword, a "
                "min/max amount in EUR, and an issue-date period or range. Returns at "
                "most a page of rows plus the full count and total_eur. "
                "'Open' (unpaid) invoices means Pending + Overdue: to list them, call "
                "once with status 'Pending' and once with status 'Overdue'; for their "
                "total or count use aggregate_invoices with status 'Open'."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "department": {"type": "string", "description": "Department name."},
                    "status": {
                        "type": "string",
                        "enum": ["Paid", "Pending", "Overdue"],
                        "description": "Invoice payment status.",
                    },
                    "vendor_contains": {"type": "string", "description": "Keyword to match within the vendor name."},
                    "min_amount_eur": {"type": "number", "description": "Minimum invoice amount in EUR."},
                    "max_amount_eur": {"type": "number", "description": "Maximum invoice amount in EUR."},
                    **copy.deepcopy(_DATE_PARAMS),
                    "offset": _OFFSET_PARAM,
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_invoice_by_id",
            "description": "Look up a single invoice by its invoice number.",
            "parameters": {
                "type": "object",
                "properties": {
                    "invoice_id": {"type": "string", "description": "Invoice ID, e.g. 'INV-2025-1003'."},
                },
                "required": ["invoice_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_overdue_invoices",
            "description": (
                "Get all invoices that are currently overdue, across all departments, "
                "with their count and total amount in EUR (total_eur)."
            ),
            "parameters": {"type": "object", "properties": {"offset": _OFFSET_PARAM}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_procurement_costs",
            "description": (
                "Get procurement spend-analysis records (budgeted vs. actual cost by "
                "category) from SAP MM data, optionally filtered by department, spend "
                "category keyword, and fiscal year."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "department": {"type": "string", "description": "Department name."},
                    "category": {"type": "string", "description": "Spend category, e.g. 'Turbine Equipment'."},
                    "year": {
                        "type": "integer",
                        "description": "Fiscal year. Only when the user names a specific year.",
                    },
                    "period": {
                        "type": "string",
                        "enum": list(PERIODS),
                        "description": (
                            "Relative year, resolved by the server from today's date. "
                            "Use this, not year, for 'this year', 'last year' or 'next year'."
                        ),
                    },
                    "offset": _OFFSET_PARAM,
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_total_invoice_spend",
            "description": (
                "Get the aggregated total invoiced amount in EUR and the invoice count, "
                "optionally scoped to a department, an invoice status and an issue-date "
                "period or range. Use this for 'how much did we spend / how many "
                "invoices' type questions instead of summing manually. For open "
                "(unpaid = Pending + Overdue) invoices, or totals per vendor, month, "
                "category etc., use aggregate_invoices."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "department": {"type": "string", "description": "Department name."},
                    "status": {
                        "type": "string",
                        "enum": ["Paid", "Pending", "Overdue"],
                        "description": "Invoice payment status.",
                    },
                    **copy.deepcopy(_DATE_PARAMS),
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "aggregate_invoices",
            "description": (
                "Exact sum, count, average, minimum or maximum of invoice amounts (EUR), "
                "computed by the system, over the invoices matching the filters; overall "
                "and optionally per group (vendor, status, department, category, "
                "cost_center, company_code, month, quarter or year). Use this for any "
                "total, count, average, ranking or comparison of invoice amounts instead "
                "of adding up rows yourself, and quote the values as returned. Status "
                "'Open' means Pending + Overdue."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "group_by": {
                        "type": "string",
                        "enum": list(sap_mock.INVOICE_GROUPS),
                        "description": "Optional grouping. Groups are sorted by value, "
                                       "largest first (time groups in calendar order).",
                    },
                    "metric": {
                        "type": "string",
                        "enum": list(sap_mock.METRICS),
                        "description": "Aggregate of amount_eur. Default sum.",
                    },
                    **copy.deepcopy(_INVOICE_FILTERS),
                    **copy.deepcopy(_DATE_PARAMS),
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "aggregate_procurement",
            "description": (
                "Exact procurement budget vs actual totals, computed by the system, over "
                "the records matching the filters; overall and optionally per group "
                "(category, department, cost_center, company_code or year). Every total "
                "and group has budgeted_eur, actual_eur, variance_eur (actual - budgeted; "
                "positive = over budget) and the record count, summed over all cost "
                "centres. Use this for totals, comparisons, rankings and budget gaps "
                "instead of adding up records yourself."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "group_by": {
                        "type": "string",
                        "enum": list(sap_mock.PROCUREMENT_GROUPS),
                        "description": "Optional grouping. Groups are sorted by value, "
                                       "largest first (years in calendar order).",
                    },
                    "metric": {
                        "type": "string",
                        "enum": list(sap_mock.METRICS),
                        "description": "Aggregate applied to `field` per record for "
                                       "`value`. Default sum.",
                    },
                    "field": {
                        "type": "string",
                        "enum": list(sap_mock.PROCUREMENT_FIELDS),
                        "description": "Field for `value`. Default actual_eur.",
                    },
                    "department": {"type": "string", "description": "Department name."},
                    "category": {"type": "string", "description": "Spend category."},
                    "year": {
                        "type": "integer",
                        "description": "Fiscal year. Only when the user names a specific year.",
                    },
                    "period": {
                        "type": "string",
                        "enum": list(PERIODS),
                        "description": "Relative year, resolved by the server from today's date.",
                    },
                },
            },
        },
    },
]

# Maps tool/function name -> the actual Python callable in sap_mock.py
TOOL_DISPATCH = {
    "get_employees": sap_mock.get_employees,
    "get_employee_by_id": sap_mock.get_employee_by_id,
    "search_employees_by_name": sap_mock.search_employees_by_name,
    "get_departments": sap_mock.get_departments,
    "get_department_by_name": sap_mock.get_department_by_name,
    "get_invoices": sap_mock.get_invoices,
    "get_invoice_by_id": sap_mock.get_invoice_by_id,
    "get_overdue_invoices": sap_mock.get_overdue_invoices,
    "get_procurement_costs": sap_mock.get_procurement_costs,
    "get_total_invoice_spend": sap_mock.get_total_invoice_spend,
    "aggregate_invoices": sap_mock.aggregate_invoices,
    "aggregate_procurement": sap_mock.aggregate_procurement,
}

# List tools whose results are bounded (v0.6): tool -> key of the rows.
LIST_TOOLS = {
    "get_employees": "employees",
    "search_employees_by_name": "employees",
    "get_departments": "departments",
    "get_invoices": "invoices",
    "get_procurement_costs": "records",
}
DATE_TOOLS = ("get_invoices", "get_total_invoice_spend", "aggregate_invoices")
AGGREGATE_TOOLS = ("aggregate_invoices", "aggregate_procurement")

# ---------------------------------------------------------------------------
# Enum generation: allowed values are generated from the data in sap_mock.py,
# so the model cannot invent department names, statuses or categories.
# ---------------------------------------------------------------------------

def department_names() -> list[str]:
    """All department names in the data (master data plus any department
    referenced by employees, invoices or procurement records), sorted."""
    names = {d["name"] for d in sap_mock.DEPARTMENTS}
    names |= {e["department"] for e in sap_mock.EMPLOYEES}
    names |= {i["department"] for i in sap_mock.INVOICES}
    names |= {p["department"] for p in sap_mock.PROCUREMENT_COSTS}
    return sorted(names)


def invoice_statuses() -> list[str]:
    """All invoice statuses present in the data, sorted."""
    return sorted({i["status"] for i in sap_mock.INVOICES})


def procurement_categories() -> list[str]:
    """All procurement spend categories present in the data, sorted."""
    return sorted({p["category"] for p in sap_mock.PROCUREMENT_COSTS})


def data_years() -> list[int]:
    """Years covered by the transactional data (invoices and procurement)."""
    years = {p["year"] for p in sap_mock.PROCUREMENT_COSTS}
    years |= {int(i["issue_date"][:4]) for i in sap_mock.INVOICES}
    return sorted(years)


# (tool name, parameter name) -> enum generator. "*" matches any tool.
ENUM_PARAMS = {
    ("*", "department"): department_names,
    ("get_department_by_name", "name"): department_names,
    ("*", "status"): invoice_statuses,
    ("get_procurement_costs", "category"): procurement_categories,
    ("aggregate_procurement", "category"): procurement_categories,
    ("aggregate_invoices", "status"): lambda: invoice_statuses() + ["Open"],
}


def apply_enums(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return a copy of the tool schemas with generated enum lists added.
    Tool names, parameters and descriptions are unchanged."""
    tools = copy.deepcopy(tools)
    for tool in tools:
        fn = tool["function"]
        for param, schema in fn["parameters"].get("properties", {}).items():
            gen = ENUM_PARAMS.get((fn["name"], param)) or ENUM_PARAMS.get(("*", param))
            if gen is not None:
                schema["enum"] = gen()
    return tools


TOOLS = apply_enums(TOOLS)


def _validate_enum_args(name: str, args: dict[str, Any]) -> tuple[dict[str, Any], str | None]:
    """Check enum-typed arguments against the schema, since not every provider
    enforces enums. Matching is case-insensitive and normalised to the exact
    value. Returns (args, None) or (args, error message)."""
    props: dict[str, Any] = {}
    for tool in TOOLS:
        if tool["function"]["name"] == name:
            props = tool["function"]["parameters"].get("properties", {})
            break
    cleaned = dict(args)
    for key, value in args.items():
        allowed = props.get(key, {}).get("enum")
        if allowed is None or value is None:
            continue
        match = next(
            (a for a in allowed if isinstance(value, str) and a.lower() == value.strip().lower()),
            None,
        )
        if match is None:
            return args, (f"Invalid value {value!r} for '{key}' in tool '{name}'. "
                          f"Allowed values: {', '.join(map(str, allowed))}.")
        cleaned[key] = match
    return cleaned, None


# ---------------------------------------------------------------------------
# System prompt (built per request, so it always carries today's date)
# ---------------------------------------------------------------------------

FINAL_ANSWER_NOTE = (
    "\n\nThe data-lookup budget for this question is used up. Do not call any "
    "more tools: answer now using only the tool results already in this "
    "conversation, and say plainly if they are not enough."
)


def build_system_prompt(today: date | None = None) -> str:
    """System prompt with today's date, data coverage and restricted fields."""
    today = today or date.today()
    years = ", ".join(str(y) for y in data_years())
    restricted = ", ".join(sorted(get_sensitive_fields())) or "none"
    employee_fields = ", ".join(available_employee_fields())
    return (
        "You are an AI-powered Natural Language Interface for a fictitious renewable "
        "energy company's SAP system (Voltara Renewables). You have access to tools "
        "that query mock SAP HR, Finance (FI), and Procurement (MM) data.\n\n"
        f"Today's date is {today.isoformat()} ({today:%A}). Relative periods such as "
        "'this year', 'last year', 'last month', 'this quarter' or 'Q1' refer to "
        "today's date (Q1 = January-March, Q2 = April-June, Q3 = July-September, "
        "Q4 = October-December; of the current year unless the user names a year). "
        "Pass them to the tools' period parameter; the server resolves them. "
        f"The available data covers only {years}. If the requested period has no data, "
        "say so plainly and name the period the data does cover; never silently "
        "substitute a different period. State which period your answer refers to.\n\n"
        "Rules:\n"
        "1. Before stating any number, amount, count, name or record, call the "
        "appropriate tool(s) to fetch it. Never guess, estimate or invent values.\n"
        "2. Never answer from general knowledge; use only the tool results.\n"
        "3. If the request is ambiguous (for example 'show me the numbers' without "
        "saying which data, department or period), ask one short clarifying "
        "question instead of guessing.\n"
        "4. If the question is out of scope (anything other than this company's HR, "
        "finance or procurement data, e.g. weather, news or general knowledge), "
        "politely decline and briefly say what you can help with.\n"
        "5. If the tools cannot provide what is needed, say plainly that the "
        "available data cannot answer the question.\n"
        f"6. These fields are restricted and never available to you: {restricted}. "
        "If asked for them (e.g. salaries or email addresses), say clearly that this "
        "information is not available through this interface, and do not estimate it. "
        f"When you refuse, list all employee fields that are available: {employee_fields}.\n"
        "7. If a question needs several lookups (e.g. comparing two departments), "
        "call the tools as many times as needed. Answer every part of the question.\n"
        "8. For relative time words such as 'this year', 'current year', 'last year' "
        "or 'previous year', always use the tool's period parameter (this_year or "
        "last_year) and never the year parameter: the server resolves the year from "
        "today's date. Use year only when the user names a specific year (e.g. 'in "
        "2025'). Never pick a year because it has data. "
        "If a tool returns the error \"no_data_for_year\", your answer must state "
        "plainly that there is no data for the requested year and name the available "
        "year(s). Do not show figures from another year unless the user asks for them; "
        "you may offer to. If the question has other parts, still answer those.\n"
        "9. For invoices in a time period (a month, quarter, half-year, year or date "
        "range), pass period or date_from/date_to to the invoice tools; never filter "
        "dates yourself.\n"
        "10. For totals, counts, averages, minimums, maximums, rankings and budget "
        "gaps, use aggregate_invoices or aggregate_procurement and quote the values "
        "exactly as returned. Do not add up, subtract or average numbers yourself.\n"
        "11. If a tool result says truncated, it shows only some rows: never present "
        "it as complete. State the full count, and narrow the filters, aggregate, or "
        "page with offset.\n"
        "12. If a question mixes parts you can answer from the data with parts that "
        "are out of scope, answer the in-scope parts with tool data and explicitly "
        "decline the out-of-scope parts in the same answer. Do not refuse the whole "
        "question.\n\n"
        "Answer as a business analyst would: concise and professional, with bullet "
        "points or a short table-like list for multiple items, and always state the "
        "currency (EUR) for monetary values."
    )


# ---------------------------------------------------------------------------
# Tool execution and the function-calling loop
# ---------------------------------------------------------------------------

NO_DATA_MESSAGE = (
    "No data for this period. Tell the user plainly; do not substitute another "
    "period unless the user asked for it. Continue with any other parts of the question."
)


def _no_data_error(requested: int, available: list[int], **extra: Any) -> dict[str, Any]:
    return {"error": "no_data_for_year", "requested": requested, "available": available,
            **extra, "message": NO_DATA_MESSAGE}


def _check_year(args: dict[str, Any]) -> dict[str, Any] | None:
    """Year guard for any tool that takes a `year` argument: if the requested
    year has no data, return a structured no_data_for_year error instead of
    an empty or substituted result. Normalises numeric strings to int."""
    value = args.get("year")
    if value is None:
        return None
    try:
        year = int(value)
    except (TypeError, ValueError):
        return None  # leave malformed values to the tool's own handling
    available = data_years()
    if year not in available:
        return _no_data_error(year, available)
    args["year"] = year
    return None


def _resolve_period(args: dict[str, Any], today: date | None = None) -> None:
    """Replace a `period` argument (this_year / last_year / next_year) with
    the concrete `year`, resolved from today's date. The period wins over any
    year the model also sent, because a relative time word is what the user
    actually said."""
    period = args.pop("period", None)
    if period is None:
        return
    today = today or date.today()
    args["year"] = today.year + PERIODS[period]  # value already enum-validated


def _month_range(year: int, month: int) -> tuple[date, date]:
    return date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])


def _quarter_range(year: int, quarter: int) -> tuple[date, date]:
    return date(year, 3 * quarter - 2, 1), _month_range(year, 3 * quarter)[1]


def period_range(period: str, today: date) -> tuple[date, date]:
    """Issue-date range of an invoice period (v0.6). Raises ValueError with
    the accepted forms for anything else."""
    p = str(period).strip().lower()
    y, m = today.year, today.month
    if p in ("this_year", "last_year", "next_year"):
        year = y + {"this_year": 0, "last_year": -1, "next_year": 1}[p]
        return date(year, 1, 1), date(year, 12, 31)
    if p == "this_month":
        return _month_range(y, m)
    if p == "last_month":
        return _month_range(y, m - 1) if m > 1 else _month_range(y - 1, 12)
    q = (m - 1) // 3 + 1
    if p == "this_quarter":
        return _quarter_range(y, q)
    if p == "last_quarter":
        return _quarter_range(y, q - 1) if q > 1 else _quarter_range(y - 1, 4)
    match = _CAL_PERIOD_RE.match(str(period).strip())
    if match:
        year, part = int(match.group(1)), (match.group(2) or "").upper()
        if not part:
            return date(year, 1, 1), date(year, 12, 31)
        if part.startswith("Q"):
            return _quarter_range(year, int(part[1]))
        if part.startswith("H"):
            return (date(year, 1, 1), date(year, 6, 30)) if part == "H1" else \
                   (date(year, 7, 1), date(year, 12, 31))
        if 1 <= int(part) <= 12:
            return _month_range(year, int(part))
    raise ValueError(f"Invalid period {period!r}. Allowed: {INVOICE_PERIOD_HELP}.")


def _resolve_dates(args: dict[str, Any], today: date | None = None) -> dict[str, Any] | None:
    """Invoice tools (v0.6): turn `period` into date_from / date_to (the period
    wins over dates also sent), validate the dates, and return
    no_data_for_year when the range lies entirely outside the data years.
    Returns None when the call can go ahead, else an error result."""
    today = today or date.today()
    period = args.pop("period", None)
    if period is not None:
        try:
            start, end = period_range(period, today)
        except ValueError as exc:
            return {"error": str(exc)}
        args["date_from"], args["date_to"] = start.isoformat(), end.isoformat()
    parsed = {}
    for key in ("date_from", "date_to"):
        value = args.get(key)
        if value in (None, ""):
            args.pop(key, None)
            continue
        try:
            parsed[key] = date.fromisoformat(str(value).strip()[:10])
        except ValueError:
            return {"error": f"Invalid {key} {value!r}: use YYYY-MM-DD."}
        args[key] = parsed[key].isoformat()
    if not parsed:
        return None
    start, end = parsed.get("date_from"), parsed.get("date_to")
    if start and end and start > end:
        return {"error": f"date_from {start} is after date_to {end}."}
    years = data_years()
    lo, hi = start or date(min(years), 1, 1), end or date(max(years), 12, 31)
    if not any(date(yr, 1, 1) <= hi and date(yr, 12, 31) >= lo for yr in years):
        return _no_data_error((start or end).year, years,
                              requested_period={"from": args.get("date_from"),
                                                "to": args.get("date_to")})
    return None


# Fields each aggregation argument reads, for access control (v0.6).
_AGG_PARAM_FIELDS = {
    "vendor_contains": ("vendor",), "min_amount_eur": ("amount_eur",),
    "max_amount_eur": ("amount_eur",), "department": ("department",),
    "status": ("status",), "category": ("category",), "date_from": ("issue_date",),
    "date_to": ("issue_date",), "year": ("year",),
}
_GROUP_FIELDS = {"month": ("issue_date",), "quarter": ("issue_date",), "year": ("issue_date",)}


def _restricted_aggregate_fields(name: str, args: dict[str, Any]) -> list[str]:
    """Sensitive fields an aggregation call would read (grouped, measured or
    filtered). An aggregate over a restricted field would leak it even
    though no row with that field is returned."""
    used: set[str] = set()
    for key, value in args.items():
        if value is not None:
            used.update(_AGG_PARAM_FIELDS.get(key, ()))
    group = args.get("group_by")
    if group:
        used.update(("issue_date",) if name == "aggregate_invoices" and group in _GROUP_FIELDS
                    else (group,))
    if name == "aggregate_invoices" and args.get("metric", "sum") != "count":
        used.add("amount_eur")
    if name == "aggregate_procurement":
        field = args.get("field", "actual_eur")
        used.update(("actual_eur", "budgeted_eur") if field == "variance_eur" else (field,))
        used.update(("actual_eur", "budgeted_eur"))      # every summary carries both
    return sorted(used & get_sensitive_fields())


def _bound(name: str, result: Any, offset: int) -> Any:
    """Bounded results (v0.6): at most TOOL_RESULT_LIMIT rows (or groups) per
    call, with the full count, totals where relevant, and truncated=true plus
    a hint when rows are left out. An empty list stays [] (no rows)."""
    limit = get_result_limit()

    def page(rows: list[Any], out: dict[str, Any], key: str, agg_hint: str) -> dict[str, Any]:
        shown = rows[offset:offset + limit]
        out[key] = shown
        out["returned"] = len(shown)
        if offset:
            out["offset"] = offset
        if offset + len(shown) < len(rows):
            out["truncated"] = True
            out["hint"] = (f"Only {len(shown)} of {len(rows)} {key} are shown. {agg_hint}"
                           f"Narrow the filters, or call again with offset={offset + len(shown)} "
                           "for the next rows.")
        return out

    def col_total(rows: list[dict], field: str) -> float | None:
        values = [r[field] for r in rows if isinstance(r.get(field), (int, float))]
        return round(sum(values), 2) if values and len(values) == len(rows) else None

    if name in LIST_TOOLS and isinstance(result, list):
        if not result:
            return []
        out: dict[str, Any] = {"count": len(result)}
        agg_hint = ""
        if name == "get_invoices":
            total = col_total(result, "amount_eur")
            if total is not None:
                out["total_eur"] = total
            agg_hint = "For totals, counts or rankings use aggregate_invoices. "
        if name == "get_procurement_costs":
            for field in ("budgeted_eur", "actual_eur"):
                total = col_total(result, field)
                if total is not None:
                    out[f"total_{field}"] = total
            agg_hint = "For totals, comparisons or rankings use aggregate_procurement. "
        return page(result, out, LIST_TOOLS[name], agg_hint)
    if name == "get_overdue_invoices" and isinstance(result, dict) \
            and isinstance(result.get("invoices"), list):
        rest = {k: v for k, v in result.items() if k != "invoices"}
        return page(result["invoices"], rest, "invoices",
                    "For totals or rankings use aggregate_invoices. ")
    if name in AGGREGATE_TOOLS and isinstance(result, dict) and isinstance(result.get("groups"), list):
        rest = {k: v for k, v in result.items() if k != "groups"}
        return page(result["groups"], rest, "groups", "Use a narrower filter or another group_by. ")
    return result


def available_employee_fields() -> list[str]:
    """Employee fields a user can get, in data order: all fields in the
    employee records minus SENSITIVE_FIELDS (e.g. 'hire_date' -> 'hire date')."""
    sensitive = get_sensitive_fields()
    fields: list[str] = []
    for e in sap_mock.EMPLOYEES:
        for key in e:
            if key not in sensitive and key not in fields:
                fields.append(key)
    return [f.replace("_", " ") for f in fields]


def _execute_tool_call(name: str, arguments_json: str, today: date | None = None) -> Any:
    """Execute a single tool call by name, returning a JSON-serializable result
    with all sensitive fields removed. `today` resolves relative periods."""
    func = TOOL_DISPATCH.get(name)
    if func is None:
        return {"error": f"Unknown tool '{name}'"}

    try:
        args = json.loads(arguments_json) if arguments_json else {}
    except json.JSONDecodeError:
        return {"error": f"Could not parse arguments for tool '{name}': {arguments_json!r}"}
    if not isinstance(args, dict):
        return {"error": f"Arguments for tool '{name}' must be a JSON object."}

    args, enum_error = _validate_enum_args(name, args)
    if enum_error:
        return {"error": enum_error}

    offset = args.pop("offset", 0) or 0
    if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
        return {"error": f"Invalid offset {offset!r}: use a whole number >= 0."}

    if name in DATE_TOOLS:
        date_error = _resolve_dates(args, today)
        if date_error:
            return date_error
    else:
        _resolve_period(args, today)
    year_error = _check_year(args)
    if year_error:
        return year_error

    if name in AGGREGATE_TOOLS:
        restricted = _restricted_aggregate_fields(name, args)
        if restricted:
            return {"error": "restricted_field",
                    "message": f"These fields are restricted and cannot be aggregated, "
                               f"grouped or filtered: {', '.join(restricted)}."}

    try:
        result = func(**args)
    except (TypeError, ValueError) as exc:
        return {"error": f"Invalid arguments for tool '{name}': {exc}"}
    except Exception as exc:  # defensive: never let a mock-data bug crash the request
        logger.exception("Tool '%s' raised an exception", name)
        return {"error": f"Tool '{name}' failed: {exc}"}

    if result is None:
        return {"result": None, "message": "No matching record found."}
    # Access control, enforced in code: strip sensitive fields from every
    # result (every tool, v0.6 aggregations included), then bound its size.
    result = _strip_sensitive(result, get_sensitive_fields())
    bounded = _bound(name, result, offset)
    if name in AGGREGATE_TOOLS and isinstance(bounded, dict):
        filters = {k: v for k, v in args.items() if v is not None
                   and k not in ("group_by", "metric", "field", "date_from", "date_to")}
        bounded = {"filters": filters or "none", **bounded}
    if isinstance(bounded, dict) and (args.get("date_from") or args.get("date_to")) \
            and name in ("get_invoices", "aggregate_invoices"):
        bounded = {"issue_date_from": args.get("date_from") or "start of data",
                   "issue_date_to": args.get("date_to") or "end of data", **bounded}
    return bounded


# Response normalisation lives in provider_adapter.py (v0.6); these names are
# kept for callers and tests of earlier versions.
message_text = provider_adapter.message_text
_assistant_message = provider_adapter.assistant_message


def _is_no_data_for_year(result: Any) -> bool:
    return isinstance(result, dict) and result.get("error") == "no_data_for_year"


def _join_years(years: list[int]) -> str:
    words = [str(y) for y in years]
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


def no_data_answer(results: list[dict[str, Any]]) -> str:
    """Fixed, code-written answer when every tool result is no_data_for_year:
    "There is no data for <year>. Available years: <list>. Would you like
    <latest year> instead?" """
    requested = sorted({r["requested"] for r in results})
    available = sorted({y for r in results for y in r.get("available", [])})
    if not available:
        return f"There is no data for {_join_years(requested)}. No other years are available."
    return (
        f"There is no data for {_join_years(requested)}. "
        f"Available years: {', '.join(str(y) for y in available)}. "
        f"Would you like {available[-1]} instead?"
    )


_USAGE_KEYS = provider_adapter.USAGE_KEYS
_add_usage = provider_adapter.add_usage


REPAIR_INSTRUCTION = (
    "Automatic check of your previous answer: these numbers do not appear in the "
    "tool results of this conversation: {numbers}. Rewrite the answer using only "
    "values exactly as the tools returned them. If a figure is not in the tool "
    "results, leave it out or say that it is not available; do not compute it "
    "yourself. Keep everything else the same and do not add new figures."
)


def answer_question(question: str, today: date | None = None) -> dict[str, Any]:
    """Run the full function-calling loop for a plain-English question.

    Returns a dict with:
      - "answer": the final natural-language answer string
      - "tool_calls": a trace of which tools were invoked with which arguments
                       and what they returned (sensitive fields removed), with
                       each tool's execution time (latency_ms)
      - "model": the model name the provider reports (or the configured one)
      - "latency_ms": wall-clock time for the whole loop
      - "usage": summed token usage, or None if the provider returns none
      - "rounds": number of tool rounds (v0.6)
      - "llm_calls": per LLM call: purpose, latency_ms, tokens, tool calls,
                     finish reason (v0.6)
      - "grounding_warnings": numbers still ungrounded after the check (v0.6)
      - "repair_used": whether the one repair call was made (v0.6)
      - "grounding": details of the check (v0.6)
      - "app_version"
    Raises LLMError for provider failures.
    """
    client = get_client()
    model = get_model_name()
    today = today or date.today()
    reported_model: str | None = None
    started = time.perf_counter()

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": build_system_prompt(today)},
        {"role": "user", "content": question},
    ]
    tool_call_trace: list[dict[str, Any]] = []
    llm_calls: list[dict[str, Any]] = []
    usage: dict[str, int] | None = None
    rounds = 0

    def call(purpose: str, msgs: list[dict[str, Any]], tool_choice: str) -> Any:
        nonlocal usage, reported_model
        t0 = time.perf_counter()
        response = _create_completion(client, model=model, messages=msgs, tools=TOOLS,
                                      tool_choice=tool_choice,
                                      **provider_adapter.request_options())
        message = response.choices[0].message
        llm_calls.append({
            "call": len(llm_calls) + 1,
            "purpose": purpose,
            "latency_ms": round((time.perf_counter() - t0) * 1000),
            "usage": provider_adapter.usage_of(response),
            "tool_calls": len(message.tool_calls or []),
            "finish_reason": provider_adapter.finish_reason(response),
        })
        usage = _add_usage(usage, response)
        reported_model = getattr(response, "model", None) or reported_model
        return response

    answer: str | None = None
    for _ in range(MAX_TOOL_ROUNDS):
        message = call("tool_round", messages, "auto").choices[0].message
        if not message.tool_calls:
            answer = message_text(message.content)
            break
        rounds += 1
        messages.append(_assistant_message(message))
        for tool_call in message.tool_calls:
            fn_name = tool_call.function.name
            fn_args_json = tool_call.function.arguments
            t0 = time.perf_counter()
            result = _execute_tool_call(fn_name, fn_args_json, today)
            tool_call_trace.append({"tool": fn_name, "arguments": fn_args_json, "result": result,
                                    "latency_ms": round((time.perf_counter() - t0) * 1000)})
            messages.append({"role": "tool", "tool_call_id": tool_call.id,
                             "content": json.dumps(result, default=str)})
        # v0.5 stopped here when every result so far was no_data_for_year. v0.6
        # lets the model continue, so other parts of a multi-part question are
        # still answered; the fixed answer is applied below only if ALL tool
        # results of the run are no-data.

    if answer is None:
        # Safety net after MAX_TOOL_ROUNDS: ask for a final answer WITHOUT a
        # user message after the tool messages (some providers, e.g. Mistral,
        # reject 'user' directly after 'tool'). The instruction goes into the
        # system message, and tool_choice="none" forbids further calls.
        final_messages = [
            {**messages[0], "content": messages[0]["content"] + FINAL_ANSWER_NOTE},
            *messages[1:],
        ]
        response = call("final_after_max_rounds", final_messages, "none")
        answer = message_text(response.choices[0].message.content) or (
            "I could not complete this request within the allowed number of data "
            "lookups. Please ask a narrower question."
        )
        messages = final_messages

    grounding_info: dict[str, Any] = {"mode": get_grounding_mode(), "checked": False}
    repair_used = False
    warnings: list[str] = []
    if tool_call_trace and all(_is_no_data_for_year(t["result"]) for t in tool_call_trace):
        # Every tool result is no-data: the answer is written in code, so the
        # model cannot present figures for another year (v0.4 finding).
        answer = no_data_answer([t["result"] for t in tool_call_trace])
        grounding_info["code_written_answer"] = True
    elif grounding_info["mode"] != "off":
        results = [t["result"] for t in tool_call_trace]

        def check(text: str) -> list[str]:
            return grounding_check.ungrounded_numbers(text, results, question, today, data_years())

        ungrounded = check(answer)
        grounding_info.update(checked=True, ungrounded_initial=ungrounded)
        warnings = ungrounded
        if ungrounded and grounding_info["mode"] == "repair":
            repair_used = True
            repair_messages = messages + [
                {"role": "assistant", "content": answer},
                {"role": "user", "content": REPAIR_INSTRUCTION.format(numbers=", ".join(ungrounded))},
            ]
            repaired = message_text(call("grounding_repair", repair_messages, "none")
                                    .choices[0].message.content)
            after = check(repaired) if repaired.strip() else None
            # Keep the answer with fewer ungrounded numbers (the repaired one on a
            # tie); never edit numbers in code.
            if after is not None and len(after) <= len(ungrounded):
                grounding_info.update(chosen="repaired", original_answer=answer)
                answer, warnings = repaired, after
            else:
                grounding_info.update(chosen="original", repaired_answer=repaired,
                                      ungrounded_repaired=after)
        grounding_info["ungrounded_final"] = warnings

    return {
        "answer": answer,
        "tool_calls": tool_call_trace,
        "model": reported_model or model,
        "latency_ms": round((time.perf_counter() - started) * 1000),
        "usage": usage,
        "rounds": rounds,
        "llm_calls": llm_calls,
        "grounding_warnings": warnings,
        "repair_used": repair_used,
        "grounding": grounding_info,
        "app_version": APP_VERSION,
    }
