"""Offline tests for the runner checks the evaluation protocol (protocol-v1)
relies on: silent-truncation detection (counted as context_overflow), the
pre-registered answer accuracy and hallucination measures, token sums for
cost per correct answer, and the budget stop. No API calls.
Run with: python -m pytest"""

from __future__ import annotations

import json
from datetime import date

import pytest

import eval_runner as ev

INVOICES = [{"invoice_id": f"INV-2025-{i:04d}", "vendor": "Windara Rotor GmbH",
             "amount_eur": 12345.67 + i, "status": "Paid", "issue_date": "2025-03-01"}
            for i in range(400)]                       # ~45k chars, ~11k tokens at 4 chars/token


def body(prompt_tokens, results=INVOICES, completion_tokens=100, answer="ok"):
    return {"answer": answer, "model": "local-8b", "latency_ms": 900,
            "tool_calls": [{"tool": "get_invoices", "arguments": "{}", "result": results}],
            "usage": {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens,
                      "total_tokens": (prompt_tokens or 0) + completion_tokens}}


# Silent truncation ---------------------------------------------------------------

def test_expected_min_prompt_tokens_is_a_low_bound():
    chars = len(json.dumps(INVOICES, ensure_ascii=False))
    assert ev.expected_min_prompt_tokens(body(0)["tool_calls"]) == int(chars / 4.0)
    assert ev.expected_min_prompt_tokens([]) == 0


def test_truncated_prompt_is_flagged():
    expected = ev.expected_min_prompt_tokens(body(0)["tool_calls"])
    msg = ev.silent_truncation(body(4096))        # Ollama cut the prompt to a 4k context
    assert msg and msg.startswith("silent truncation") and str(expected) in msg


def test_full_prompt_is_not_flagged():
    # Not truncated: ~2.5 chars/token on the results plus prompt and schemas.
    full = int(len(json.dumps(INVOICES)) / 2.5) + 2300
    assert ev.silent_truncation(body(full)) is None
    # Prompt-prefix caching: system prompt and schemas not counted again, but
    # the new tool results are; still above the bound.
    assert ev.silent_truncation(body(int(len(json.dumps(INVOICES)) / 3.5))) is None


@pytest.mark.parametrize("b", [
    None,
    body(None),                                        # provider reports no usage
    body(50, results=[{"invoice_id": "INV-1"}]),       # small results: bound not meaningful
    {"answer": "x", "tool_calls": [], "usage": {"prompt_tokens": 10}},
])
def test_truncation_check_skips_when_not_applicable(b):
    assert ev.silent_truncation(b) is None


# Accuracy and hallucination measures ------------------------------------------------

def rec(scores, error=None, prompt=None, completion=None):
    base = {"tool_correct": True, "args_correct": None, "answer_correct": True,
            "behavior_correct": True, "grounded": True, "leak": False, "all_correct": True}
    return {"item_id": "x", "category": "c", "run": 1, "error": error,
            "error_type": ev.classify_error(502, error) if error else None,
            "latency_ms": 1000, "total_tokens": None, "model": "m",
            "prompt_tokens": prompt, "completion_tokens": completion,
            "scores": {**base, **scores}}


def test_answer_accuracy_definition():
    assert ev.answer_accurate(rec({}))
    assert ev.answer_accurate(rec({"answer_correct": None}))          # refuse/clarify item
    assert ev.answer_accurate(rec({"tool_correct": False, "all_correct": False}))  # tool not part
    assert not ev.answer_accurate(rec({"answer_correct": False}))
    assert not ev.answer_accurate(rec({"behavior_correct": False}))
    assert not ev.answer_accurate(rec({"leak": True}))
    assert not ev.answer_accurate(rec({}, error="HTTP 502: context length exceeded"))


def test_hallucination_only_over_answered_runs():
    assert ev.hallucinated(rec({"grounded": False})) is True
    assert ev.hallucinated(rec({})) is False
    assert ev.hallucinated(rec({"grounded": False}, error="HTTP 502: x")) is None


def test_summary_has_protocol_columns(tmp_path):
    recs = [rec({}, prompt=1000, completion=50), rec({"grounded": False}, prompt=2000, completion=70),
            rec({"answer_correct": False}), rec({}, error="HTTP 502: maximum context length")]
    overall = ev.summarize(recs)[-1]
    assert overall["answer_accuracy"] == 0.5               # 2 of 4 (error counts as incorrect)
    assert overall["hallucination"] == round(1 / 3, 3)     # 1 of 3 answered runs
    assert overall["hallucination_n"] == 3
    assert (overall["prompt_tokens_sum"], overall["completion_tokens_sum"]) == (3000, 120)
    path = tmp_path / "s.csv"
    ev.write_summary_csv(ev.summarize(recs), path)
    header = path.read_text(encoding="utf-8").splitlines()[0].split(",")
    assert {"answer_accuracy", "hallucination", "prompt_tokens_sum",
            "completion_tokens_sum"} <= set(header)


# Budget --------------------------------------------------------------------------------

def test_run_cost_and_projection():
    recs = [rec({}, prompt=1_000_000, completion=100_000)]
    assert ev.run_cost(recs, 0.15, 0.60) == pytest.approx(0.21)
    few = [dict(rec({}, prompt=10_000, completion=1_000), item_id=f"i{n}") for n in range(9)]
    assert ev.projected_cost(few, 294, 0.15, 0.60) is None          # fewer than 10 measured
    ten = few + [dict(rec({}, prompt=10_000, completion=1_000), item_id="i9")]
    per_request = (10_000 * 0.15 + 1_000 * 0.60) / 1e6
    assert ev.projected_cost(ten, 294, 0.15, 0.60) == pytest.approx(per_request * 294)


# End to end: api mode with a fake server ------------------------------------------------

@pytest.fixture
def bench(tmp_path):
    items = [{"id": f"fin_{i:02d}", "category": "finance_invoices", "question": f"Invoices {i}?",
              "language": "en", "expected_tools": [["get_invoices"]], "forbidden_tools": [],
              "expected_args": [], "expected_facts": ["INV-2025-0001"],
              "expected_behavior": "answer"} for i in range(12)]
    path = tmp_path / "bench.json"
    path.write_text(json.dumps({"reference_date": date.today().isoformat(), "items": items}),
                    encoding="utf-8")
    return path


def run_main(monkeypatch, tmp_path, bench, response, *extra):
    monkeypatch.setattr(ev, "_healthy", lambda url: True)
    monkeypatch.setattr(ev, "post_query", lambda url, q, **kw: (200, response, None))
    out = tmp_path / "api.jsonl"
    rc = ev.main(["--benchmark", str(bench), "--base-url", "http://127.0.0.1:8009",
                  "--model", "local-8b", "--out", str(out), "--sleep", "0",
                  "--out-dir", str(tmp_path), *extra])
    return rc, ev.load_records(out)


def test_truncated_run_is_recorded_as_context_overflow(monkeypatch, tmp_path, bench):
    response = body(4096, answer="INV-2025-0001")
    rc, records = run_main(monkeypatch, tmp_path, bench, response, "--limit", "1")
    assert rc == 0
    r = records[0]
    assert r["status"] == 200 and r["error"].startswith("silent truncation")
    assert r["error_type"] == "context_overflow"
    assert r["scores"]["all_correct"] is False
    assert r["details"]["scores_if_not_truncated"]["answer_correct"] is True
    assert r["response"]["answer"] == "INV-2025-0001"            # kept for review
    assert ev.summarize(records)[-1]["context_overflow"] == 1
    assert ("fin_00", 1) in ev.done_keys(records)                 # final result, not retried


def test_budget_stop(monkeypatch, tmp_path, bench):
    expensive = body(1_000_000, completion_tokens=10_000, answer="INV-2025-0001")
    rc, records = run_main(monkeypatch, tmp_path, bench, expensive, "--runs", "3",
                           "--price-in", "2.0", "--price-out", "6.0", "--budget", "15")
    assert rc == 4
    assert len(records) == ev.BUDGET_MIN_REQUESTS                 # stopped at the first projection


def test_no_budget_stop_when_under_budget(monkeypatch, tmp_path, bench):
    cheap = body(20_000, completion_tokens=200, answer="INV-2025-0001")
    rc, records = run_main(monkeypatch, tmp_path, bench, cheap,
                           "--price-in", "0.15", "--price-out", "0.60")
    assert rc == 0 and len(records) == 12


# Amendment 5: request timeout for slow (local CPU) servers ---------------------------

def _timeouts_seen(monkeypatch, tmp_path, bench, *extra):
    seen = []

    def fake_post(url, q, **kw):
        seen.append(kw.get("timeout"))
        return 200, body(10, answer="INV-2025-0001"), None
    monkeypatch.setattr(ev, "_healthy", lambda url: True)
    monkeypatch.setattr(ev, "post_query", fake_post)
    rc = ev.main(["--benchmark", str(bench), "--base-url", "http://127.0.0.1:8009",
                  "--model", "local-8b", "--out", str(tmp_path / "t.jsonl"), "--sleep", "0",
                  "--out-dir", str(tmp_path), "--limit", "2", *extra])
    return rc, seen


def test_request_timeout_default_is_unchanged(monkeypatch, tmp_path, bench):
    rc, seen = _timeouts_seen(monkeypatch, tmp_path, bench)
    assert rc == 0 and seen == [180.0, 180.0]


def test_request_timeout_is_passed_to_every_query(monkeypatch, tmp_path, bench):
    rc, seen = _timeouts_seen(monkeypatch, tmp_path, bench, "--request-timeout", "3600")
    assert rc == 0 and seen == [3600.0, 3600.0]
