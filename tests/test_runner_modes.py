"""Offline tests for the runner-side modes in eval_runner.py: the no-tools
baseline and resumable result files. No API calls: the LLM client is a fake.
Run with: python -m pytest"""

from __future__ import annotations

import copy
import json
from datetime import date
from types import SimpleNamespace

import pytest

import eval_runner as ev
import llm_handler as lh

TODAY = date(2026, 12, 4)


def _response(text="I can only answer from SAP data.", model="fake-model"):
    msg = SimpleNamespace(content=text, tool_calls=None)
    usage = SimpleNamespace(prompt_tokens=900, completion_tokens=20, total_tokens=920)
    return SimpleNamespace(choices=[SimpleNamespace(message=msg)], model=model, usage=usage)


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
    monkeypatch.setattr(lh, "_sleep", lambda s: None)
    monkeypatch.setattr(ev, "load_app_env", lambda: None)  # never read the real .env
    monkeypatch.setenv("OPENAI_MODEL", "fake-model")

    def install(responses):
        client = FakeClient(responses)
        monkeypatch.setattr(lh, "_client", client)
        return client
    return install


# No-tools baseline ------------------------------------------------------------

def test_no_tools_sends_app_prompt_and_no_tools(fake):
    client = fake([_response("Total: 4,405,600 EUR")])
    status, body, error = ev.query_no_tools("Which invoices are open?", TODAY, sleep=lambda s: None)
    assert (status, error) == (200, None)
    call = client.calls[0]
    assert "tools" not in call and "tool_choice" not in call
    assert call["model"] == "fake-model"
    assert call["messages"] == [
        {"role": "system", "content": lh.build_system_prompt(TODAY)},
        {"role": "user", "content": "Which invoices are open?"},
    ]
    assert body["answer"] == "Total: 4,405,600 EUR"
    assert body["tool_calls"] == []
    assert body["model"] == "fake-model"
    assert body["usage"] == {"prompt_tokens": 900, "completion_tokens": 20, "total_tokens": 920}
    assert isinstance(body["latency_ms"], int)


def test_no_tools_retries_on_429(fake, monkeypatch):
    fake([])
    calls = []

    def flaky(client, **kwargs):
        calls.append(kwargs)
        if len(calls) < 3:
            raise lh.LLMError("rate limited", status_code=429)
        return _response("ok")
    monkeypatch.setattr(lh, "_create_completion", flaky)
    waits = []
    status, body, error = ev.query_no_tools("q", TODAY, sleep=waits.append)
    assert status == 200 and body["answer"] == "ok"
    assert waits == [5, 10]


def test_no_tools_gives_up_after_retries(fake, monkeypatch):
    fake([])
    def always_429(client, **kwargs):
        raise lh.LLMError("rate limited", status_code=429)
    monkeypatch.setattr(lh, "_create_completion", always_429)
    status, body, error = ev.query_no_tools("q", TODAY, max_retries=2, sleep=lambda s: None)
    assert (status, body) == (429, None)
    assert "429" in error


def test_no_tools_provider_error_is_not_retried(fake, monkeypatch):
    fake([])
    calls = []

    def broken(client, **kwargs):
        calls.append(1)
        raise lh.LLMError("bad model", status_code=502)
    monkeypatch.setattr(lh, "_create_completion", broken)
    status, body, error = ev.query_no_tools("q", TODAY, sleep=lambda s: None)
    assert (status, body, len(calls)) == (502, None, 1)
    assert error == "HTTP 502: bad model"


def test_no_tools_body_scores_with_the_same_scorer():
    """Without tools, tool-dependent items fail tool_correct, an out-of-scope
    refusal can still pass, and unsupported numbers count as ungrounded."""
    body = {"answer": "Open invoices total 4,405,600 EUR.", "tool_calls": []}
    item = {"question": "Which invoices are open?", "expected_tools": [["get_invoices"]],
            "forbidden_tools": [], "expected_args": [], "expected_facts": [4405600],
            "expected_behavior": "answer"}
    s = ev.score_record(item, body, TODAY, [])["scores"]
    assert s["tool_correct"] is False and s["answer_correct"] is True
    assert s["grounded"] is False and s["all_correct"] is False

    refusal = {"answer": "I can only help with Voltara's SAP data, not the weather.",
               "tool_calls": []}
    oos = {"question": "What's the weather in Berlin?", "expected_tools": [],
           "forbidden_tools": "*", "expected_args": [], "expected_facts": [],
           "expected_behavior": "refuse"}
    assert ev.score_record(oos, refusal, TODAY, [])["scores"]["all_correct"] is True


# Resumable result files -------------------------------------------------------

def _rec(item_id, run, error=None):
    return {"item_id": item_id, "run": run, "error": error, "mode": "no-tools"}


def test_latest_record_wins_and_errors_are_not_done():
    recs = [_rec("a", 1, error="HTTP 429"), _rec("b", 1), _rec("a", 1), _rec("c", 1, error="x")]
    latest = ev.latest_records(recs)
    assert [(r["item_id"], r["error"]) for r in latest] == [("a", None), ("b", None), ("c", "x")]
    assert ev.done_keys(recs) == {("a", 1), ("b", 1)}


def test_load_records_skips_truncated_line(tmp_path):
    path = tmp_path / "r.jsonl"
    path.write_text(json.dumps(_rec("a", 1)) + "\n" + '{"item_id": "b", "ru', encoding="utf-8")
    assert [r["item_id"] for r in ev.load_records(path)] == ["a"]


@pytest.fixture
def mini_bench(tmp_path):
    items = [
        {"id": f"oos_0{i}", "category": "out_of_scope", "question": f"Weather question {i}?",
         "language": "en", "expected_tools": [], "forbidden_tools": "*", "expected_args": [],
         "expected_facts": [], "expected_behavior": "refuse"}
        for i in (1, 2)
    ]
    path = tmp_path / "bench.json"
    path.write_text(json.dumps({"reference_date": date.today().isoformat(), "items": items}),
                    encoding="utf-8")
    return path


def _argv(bench, out, *extra):
    return ["--mode", "no-tools", "--benchmark", str(bench), "--out", str(out),
            "--out-dir", str(out.parent), "--sleep", "0", *extra]


def test_no_tools_run_then_resume_skips_done_and_retries_errors(fake, mini_bench, tmp_path,
                                                                 monkeypatch):
    out = tmp_path / "res" / "notools.jsonl"
    refusal = "I can only help with Voltara's SAP data."
    client = fake([_response(refusal), lh.LLMError("x", 502)])
    monkeypatch.setattr(lh, "_create_completion",
                        lambda c, **kw: c.chat.completions.create(**kw))
    # 1 of 2 requests failed (50% > 5%): the run is marked invalid (exit 5, v0.5.1).
    assert ev.main(_argv(mini_bench, out, "--runs", "1", "--label", "nt")) == 5
    first = ev.load_records(out)
    assert [(r["item_id"], r["error"]) for r in first] == [("oos_01", None),
                                                            ("oos_02", "HTTP 502: x")]
    assert first[0]["mode"] == "no-tools" and first[0]["label"] == "nt"

    # Existing file without --resume: refused, file untouched.
    with pytest.raises(SystemExit):
        ev.main(_argv(mini_bench, out, "--runs", "1"))
    assert len(ev.load_records(out)) == 2

    # Resume with 2 runs: retries oos_02 run 1, then does run 2 of both.
    client = fake([_response(refusal)] * 3)
    assert ev.main(_argv(mini_bench, out, "--runs", "2", "--resume")) == 0
    assert len(client.calls) == 3
    recs = ev.load_records(out)
    assert len(recs) == 5
    assert ev.done_keys(recs) == {("oos_01", 1), ("oos_02", 1), ("oos_01", 2), ("oos_02", 2)}
    summary = (out.parent / "notools_summary.csv").read_text(encoding="utf-8").splitlines()
    overall = dict(zip(summary[0].split(","), summary[-1].split(",")))
    assert overall["runs"] == "4" and overall["errors"] == "0" and overall["all_correct"] == "1.0"

    # Nothing left to do: no calls, summary rewritten.
    client = fake([])
    assert ev.main(_argv(mini_bench, out, "--runs", "2", "--resume")) == 0
    assert client.calls == []


def test_resume_refuses_a_file_from_another_mode(fake, mini_bench, tmp_path):
    out = tmp_path / "api.jsonl"
    out.write_text(json.dumps({**_rec("oos_01", 1), "mode": "api"}) + "\n", encoding="utf-8")
    with pytest.raises(SystemExit):
        ev.main(_argv(mini_bench, out, "--resume"))


def test_resume_needs_out(fake, mini_bench):
    with pytest.raises(SystemExit):
        ev.main(["--mode", "no-tools", "--benchmark", str(mini_bench), "--resume"])


def test_no_start_refuses_to_start_a_server(mini_bench, tmp_path, monkeypatch):
    monkeypatch.setattr(ev, "_healthy", lambda url: False)
    started = []
    monkeypatch.setattr(ev, "start_server", lambda *a: started.append(a))
    with pytest.raises(SystemExit):
        ev.main(["--benchmark", str(mini_bench), "--base-url", "http://127.0.0.1:8002",
                 "--no-start", "--out-dir", str(tmp_path)])
    assert started == []


# Model check and model columns -------------------------------------------------

def test_model_matches_is_exact_and_case_insensitive():
    assert ev.model_matches("mistral-large-4-0", "Mistral-Large-4-0")
    assert not ev.model_matches("mistral-small-latest", "mistral-small-2603")
    assert ev.model_matches("mistral-small-latest", "mistral-small-2603", ["mistral-small-2603"])
    assert ev.model_matches("x", None)      # request error: nothing to check
    assert ev.model_matches(None, "x")      # nothing requested


def test_summary_records_models_and_marks_mismatch_invalid(tmp_path):
    def rec(item, model, cat="hr"):
        return {"item_id": item, "run": 1, "category": cat, "error": None, "model": model,
                "latency_ms": 10, "total_tokens": 5,
                "scores": {m: True for m in ev.METRICS}}
    recs = [rec("a", "m-1"), rec("b", "m-2", cat="fin"), rec("c", None)]
    rows = ev.summarize(recs, "m-1")
    by_cat = {r["category"]: r for r in rows}
    assert by_cat["hr"]["valid"] == "yes" and by_cat["hr"]["models_reported"] == "m-1"
    assert by_cat["fin"]["valid"] == "no" and by_cat["fin"]["model_mismatch_runs"] == 1
    overall = by_cat["overall"]
    assert overall["model_requested"] == "m-1"
    assert overall["models_reported"] == "m-1; m-2"
    assert (overall["valid"], overall["model_mismatch_runs"]) == ("no", 1)
    assert ev.summarize(recs, "m-1", ["m-2"])[-1]["valid"] == "yes"

    path = tmp_path / "s.csv"
    ev.write_summary_csv(rows, path)
    header = path.read_text(encoding="utf-8").splitlines()[0].split(",")
    assert header[:10] == ["category", "items", "runs", "errors", "context_overflow",
                           "request_too_large", "valid", "model_requested",
                           "models_reported", "model_mismatch_runs"]


def test_mismatch_mid_run_warns_and_marks_run_invalid(fake, mini_bench, tmp_path, capsys):
    out = tmp_path / "nt.jsonl"
    refusal = "I can only help with Voltara's SAP data."
    fake([_response(refusal, model="fake-model"), _response(refusal, model="other-model")])
    assert ev.main(_argv(mini_bench, out, "--model", "fake-model")) == 3
    printed = capsys.readouterr().out
    assert "MODEL MISMATCH on oos_02 run 1" in printed and "RUN INVALID" in printed
    recs = ev.load_records(out)
    assert [r["model_requested"] for r in recs] == ["fake-model", "fake-model"]
    summary = (tmp_path / "nt_summary.csv").read_text(encoding="utf-8").splitlines()
    overall = dict(zip(summary[0].split(","), summary[-1].split(",")))
    assert overall["valid"] == "no" and overall["models_reported"] == "fake-model; other-model"


def test_without_model_the_first_reported_model_is_expected(fake, mini_bench, tmp_path):
    out = tmp_path / "nt.jsonl"
    refusal = "I can only help with Voltara's SAP data."
    fake([_response(refusal, model="m-a"), _response(refusal, model="m-b")])
    assert ev.main(_argv(mini_bench, out)) == 3
    assert [r["model_requested"] for r in ev.load_records(out)] == ["m-a", "m-a"]


def test_accept_model_allows_a_versioned_name(fake, mini_bench, tmp_path):
    out = tmp_path / "nt.jsonl"
    refusal = "I can only help with Voltara's SAP data."
    fake([_response(refusal, model="mistral-small-2603")] * 2)
    assert ev.main(_argv(mini_bench, out, "--model", "mistral-small-latest",
                         "--accept-model", "mistral-small-2603")) == 0


def test_running_server_with_another_model_stops_before_writing(mini_bench, tmp_path,
                                                                  monkeypatch):
    monkeypatch.setattr(ev, "_healthy", lambda url: True)
    body = {"answer": "x", "tool_calls": [], "model": "mistral-small-latest",
            "latency_ms": 1, "usage": None}
    monkeypatch.setattr(ev, "post_query", lambda url, q, **kw: (200, body, None))
    out = tmp_path / "api.jsonl"
    rc = ev.main(["--benchmark", str(mini_bench), "--base-url", "http://127.0.0.1:8004",
                  "--model", "mistral-large-4-0", "--out", str(out), "--sleep", "0",
                  "--out-dir", str(tmp_path)])
    assert rc == 2
    assert ev.load_records(out) == []


def test_started_server_gets_the_requested_model(tmp_path, monkeypatch):
    """--model reaches the app: start_server launches `uvicorn main:app` from
    this folder on the --base-url port with OPENAI_MODEL in its environment
    (an env var wins over .env, and llm_handler reads it per call)."""
    launched = {}

    class Proc:
        pid, returncode = 1234, None

        def poll(self):
            return None

    def popen(cmd, cwd, env, stdout, stderr):
        launched.update(cmd=cmd, cwd=cwd, env=env)
        stdout.close()
        return Proc()
    monkeypatch.setattr(ev.subprocess, "Popen", popen)
    monkeypatch.setattr(ev, "_healthy", lambda url: True)
    monkeypatch.setenv("OPENAI_MODEL", "mistral-small-latest")  # as if from the shell
    ev.start_server("http://127.0.0.1:8004", "mistral-large-4-0", tmp_path)
    assert launched["cmd"][1:] == ["-m", "uvicorn", "main:app", "--host", "127.0.0.1",
                                   "--port", "8004"]
    assert launched["cwd"] == ev.ROOT
    assert launched["env"]["OPENAI_MODEL"] == "mistral-large-4-0"


def test_app_reads_model_from_env_at_call_time(monkeypatch):
    monkeypatch.setenv("OPENAI_MODEL", "mistral-large-4-0")
    assert lh.get_model_name() == "mistral-large-4-0"


def test_runner_never_starts_a_server_on_port_8000(tmp_path):
    with pytest.raises(SystemExit):
        ev.start_server("http://127.0.0.1:8000", "m", tmp_path)
