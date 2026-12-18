"""Offline tests for v0.5.1: response normalisation for reasoning models
(content returned as a list of blocks), and the runner's request-error
validity rule. No API calls. Run with: python -m pytest"""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import eval_runner as ev
import llm_handler as lh
from test_hardening import FakeClient, _text_response, _tool_response

TODAY = date(2026, 12, 5)

# Shape seen from mistral-large-4-0 on 2026-12-05 (results/server.log):
# a thinking block followed by the answer text.
LARGE_CONTENT = [
    {"type": "thinking", "thinking": [{"type": "text", "text": "The user asks for the head..."}]},
    {"type": "text", "text": "The head of Wind Development is Dr. Example Person."},
]


def _blocks_response(content):
    msg = SimpleNamespace(content=content, tool_calls=None)
    return SimpleNamespace(choices=[SimpleNamespace(message=msg)], model="mistral-large-4-0",
                           usage=None)


def _install(monkeypatch, responses):
    client = FakeClient(responses)
    monkeypatch.setattr(lh, "_client", client)
    return client


# 1. message_text ---------------------------------------------------------------

def test_plain_string_is_unchanged():
    text = "  8 invoices, 4,405,600 EUR.\n"
    assert lh.message_text(text) is text


def test_none_and_empty_become_empty_string():
    assert lh.message_text(None) == ""
    assert lh.message_text("") == ""
    assert lh.message_text([]) == ""


def test_thinking_is_dropped_and_text_kept():
    assert lh.message_text(LARGE_CONTENT) == "The head of Wind Development is Dr. Example Person."


def test_several_text_blocks_are_joined_in_order():
    content = [{"type": "text", "text": "Part one. "}, {"type": "thinking", "thinking": "x"},
               {"type": "text", "text": "Part two."}]
    assert lh.message_text(content) == "Part one. Part two."


def test_only_thinking_gives_empty_string():
    assert lh.message_text([{"type": "thinking", "thinking": "..."}]) == ""


def test_sdk_object_blocks_and_unknown_types():
    content = [SimpleNamespace(type="thinking", thinking="..."),
               SimpleNamespace(type="text", text="Answer."),
               SimpleNamespace(type="reference", reference_ids=[1]),
               {"type": "text", "text": None}]
    assert lh.message_text(content) == "Answer."


# 2. answer_question with a Large-style and a plain-string response --------------

def test_large_style_final_answer_is_a_string(monkeypatch):
    client = _install(monkeypatch, [_tool_response(name="get_department_head",
                                                   args='{"department": "Wind Development"}'),
                                    _blocks_response(LARGE_CONTENT)])
    out = lh.answer_question("Who is the head of Wind Development?", today=TODAY)
    assert out["answer"] == "The head of Wind Development is Dr. Example Person."
    assert isinstance(out["answer"], str)
    assert len(client.calls) == 2


def test_plain_string_final_answer_unchanged(monkeypatch):
    _install(monkeypatch, [_text_response("Which data do you mean?")])
    out = lh.answer_question("Show me the numbers", today=TODAY)
    assert out["answer"] == "Which data do you mean?"


def test_requests_are_unchanged(monkeypatch):
    """Normalisation touches only the answer: the requests sent (messages,
    tools, tool_choice, no extra parameters) are the same as in v0.5."""
    client = _install(monkeypatch, [_tool_response(), _blocks_response(LARGE_CONTENT)])
    lh.answer_question("Which invoices are overdue?", today=TODAY)
    for call in client.calls:
        assert set(call) == {"model", "messages", "tools", "tool_choice"}
        assert call["tool_choice"] == "auto"


def test_query_endpoint_returns_200_for_large_style_content(monkeypatch):
    from fastapi.testclient import TestClient

    import main
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")   # the worktree has no .env
    _install(monkeypatch, [_blocks_response(LARGE_CONTENT)])
    resp = TestClient(main.app).post("/query", json={"question": "Who heads Wind Development?"})
    assert resp.status_code == 200
    assert resp.json()["answer"] == "The head of Wind Development is Dr. Example Person."


def test_fallback_after_max_rounds_uses_text_blocks(monkeypatch):
    responses = [_tool_response()] * lh.MAX_TOOL_ROUNDS + [_blocks_response(LARGE_CONTENT)]
    _install(monkeypatch, responses)
    out = lh.answer_question("Which invoices are overdue?", today=TODAY)
    assert out["answer"] == "The head of Wind Development is Dr. Example Person."


def test_fallback_message_when_only_thinking(monkeypatch):
    responses = ([_tool_response()] * lh.MAX_TOOL_ROUNDS
                 + [_blocks_response([{"type": "thinking", "thinking": "..."}])])
    _install(monkeypatch, responses)
    out = lh.answer_question("Which invoices are overdue?", today=TODAY)
    assert out["answer"].startswith("I could not complete this request")


# 3. Runner: request-error validity rule ---------------------------------------

def _rec(item, error=None, error_type=None, model="m-1", cat="hr"):
    return {"item_id": item, "run": 1, "category": cat, "error": error,
            "error_type": error_type, "model": model if not error else None,
            "latency_ms": 10, "total_tokens": 5,
            "scores": {m: not error for m in ev.METRICS}}


def _recs(n_ok, n_err, error_type="other"):
    return ([_rec(f"ok{i}") for i in range(n_ok)]
            + [_rec(f"e{i}", "HTTP 500: Internal Server Error", error_type) for i in range(n_err)])


def test_run_with_mostly_http_500_is_invalid():
    """The v05_large case: 272 of 294 requests ended with HTTP 500."""
    rows = ev.summarize(_recs(22, 272), "m-1")
    overall = rows[-1]
    assert overall["valid"] == "no"
    assert overall["model_mismatch_runs"] == 0
    assert "request errors in 272 of 294 runs" in overall["invalid_reason"]
    assert all(r["valid"] == "no" for r in rows)          # the whole run, every row


def test_error_rate_at_threshold_is_valid_and_above_is_not():
    assert ev.summarize(_recs(95, 5), "m-1")[-1]["valid"] == "yes"     # exactly 5%
    assert ev.summarize(_recs(94, 6), "m-1")[-1]["valid"] == "no"      # 6%
    assert ev.summarize(_recs(94, 6), "m-1", max_error_rate=0.10)[-1]["valid"] == "yes"


def test_overflow_does_not_count_towards_error_rate():
    for et in ev.FINAL_ERROR_TYPES:
        overall = ev.summarize(_recs(80, 20, et), "m-1")[-1]
        assert overall["valid"] == "yes" and overall["request_error_rate"] == 0.0


def test_mismatch_and_errors_give_both_reasons():
    recs = _recs(5, 5) + [_rec("x", model="m-2")]
    overall = ev.summarize(recs, "m-1")[-1]
    assert overall["valid"] == "no"
    assert "model mismatch in 1 run(s)" in overall["invalid_reason"]
    assert "request errors in 5 of 11 runs" in overall["invalid_reason"]


def test_summary_csv_has_error_rate_and_reason(tmp_path):
    path = tmp_path / "s.csv"
    ev.write_summary_csv(ev.summarize(_recs(1, 1), "m-1"), path)
    header = path.read_text(encoding="utf-8").splitlines()[0].split(",")
    assert header[10:12] == ["request_error_rate", "invalid_reason"]
