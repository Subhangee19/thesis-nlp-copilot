"""Offline tests for request-error classification in eval_runner.py, in
particular provider context-length errors (context_overflow), which count as
incorrect and are reported separately. No API calls. Run with: python -m pytest"""

from __future__ import annotations

import pytest

import eval_runner as ev


def app_error(provider_status: int, message: str) -> str:
    """The runner's error text for a provider error passed through by the app
    (llm_handler: APIStatusError -> HTTP 502 with the provider's message)."""
    detail = (f'{{"detail":"The language model provider returned an error '
              f'(HTTP {provider_status}): {message}"}}')
    return f"HTTP 502: {detail}"[:300 + len("HTTP 502: ")]


@pytest.mark.parametrize("message", [
    # Mistral (vLLM-style wording)
    "Prompt contains 140213 tokens and 0 draft tokens, too large for model with 131072 "
    "maximum context length",
    # OpenAI
    "This model's maximum context length is 128000 tokens. However, your messages resulted "
    "in 141000 tokens. Please reduce the length of the messages.",
    "context_length_exceeded",
    # Groq
    "Please reduce the length of the messages or completion.",
    "The input exceeds the context window of this model",
])
def test_context_length_errors_are_context_overflow(message):
    assert ev.classify_error(502, app_error(400, message)) == "context_overflow"


def test_no_tools_mode_error_text_is_classified_too():
    # query_no_tools returns f"HTTP {status}: {LLMError.message}"
    err = ("HTTP 502: The language model provider returned an error (HTTP 400): "
           "This model's maximum context length is 131072 tokens.")
    assert ev.classify_error(502, err) == "context_overflow"


def test_groq_tokens_per_minute_limit_is_request_too_large():
    message = ("Request too large for model `openai/gpt-oss-120b` in organization `org_x` "
               "service tier `on_demand` on tokens per minute (TPM): Limit 8000, Requested 112000")
    assert ev.classify_error(502, app_error(413, message)) == "request_too_large"


@pytest.mark.parametrize("status,error,expected", [
    (None, None, None),
    (200, None, None),
    (429, "rate limited after retries", "rate_limited"),
    (504, 'HTTP 504: {"detail":"The language model provider did not respond in time."}', "timeout"),
    (0, "connection error: <urlopen error [WinError 10061]>", "connection"),
    (502, 'HTTP 502: {"detail":"The language model provider rejected the API key."}', "provider_error"),
    (500, 'HTTP 500: {"detail":"Internal error while processing the query."}', "other"),
])
def test_other_error_types(status, error, expected):
    assert ev.classify_error(status, error) == expected


def record(item, run, error=None, status=200, with_type=True):
    r = {"item_id": item, "category": "temporal", "run": run, "error": error, "status": status,
         "model": None if error else "m", "latency_ms": None, "total_tokens": None,
         **(ev.failed_record_scores() if error else {"scores": {
             m: True for m in ev.METRICS if m != "leak"} | {"leak": False}})}
    if with_type:
        r["error_type"] = ev.classify_error(status, error)
    return r


OVERFLOW = app_error(400, "too large for model with 131072 maximum context length")


def test_overflow_counts_as_incorrect_and_is_reported_separately():
    recs = [record("temporal_09", 1, OVERFLOW, 502), record("temporal_10", 1),
            record("temporal_11", 1, "rate limited after retries", 429)]
    overall = ev.summarize(recs)[-1]
    assert overall["errors"] == 2
    assert overall["context_overflow"] == 1 and overall["request_too_large"] == 0
    assert overall["all_correct"] == round(1 / 3, 3)      # overflow is a failure, not skipped
    assert overall["all_correct_n"] == 3


def test_older_records_without_error_type_are_classified():
    rec = record("temporal_09", 1, OVERFLOW, 502, with_type=False)
    assert "error_type" not in rec
    assert ev.summarize([rec])[-1]["context_overflow"] == 1


def test_resume_keeps_overflow_but_retries_transient_errors():
    recs = [record("a", 1, OVERFLOW, 502), record("b", 1, "rate limited after retries", 429),
            record("c", 1)]
    assert ev.done_keys(recs) == {("a", 1), ("c", 1)}
    assert ev.done_keys(recs, retry_overflow=True) == {("c", 1)}


def test_summary_csv_has_overflow_columns(tmp_path):
    path = tmp_path / "s.csv"
    ev.write_summary_csv(ev.summarize([record("a", 1, OVERFLOW, 502)]), path)
    header, overall = path.read_text(encoding="utf-8").splitlines()[0::2][:2]
    cols = header.split(",")
    assert "context_overflow" in cols and "request_too_large" in cols
