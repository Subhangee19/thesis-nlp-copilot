"""deploy_app.py: public demo wrapper (offline; the LLM is never called)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import deploy_app as d  # noqa: E402

GOOD_ENV = {"OPENAI_API_KEY": "test-placeholder", "OPENAI_MODEL": d.EXPECTED_MODEL,
            "GROUNDING_CHECK": "repair"}
INFO = {"dataset": "data-v2", "sha256": d.EXPECTED_DATASET_SHA256, "departments": 9,
        "employees": 150, "invoices": 602, "procurement_costs": 396,
        "app_dir": "C:\\Users\\someone\\private\\Thesis"}


class Clock:
    def __init__(self, t: float = 1_765_000_000.0):   # 2025-12-06 05:46:40 UTC
        self.t = t

    def __call__(self) -> float:
        return self.t


@pytest.fixture
def dist(tmp_path):
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<!doctype html><title>demo</title>", encoding="utf-8")
    (tmp_path / "assets" / "app.js").write_text("console.log(1)", encoding="utf-8")
    return tmp_path


def make(dist, env=None, query=None, clock=None, info=INFO):
    calls = []

    def default_query(q):
        calls.append(q)
        return {"question": q, "answer": "ok", "tool_calls": []}

    app = d.create_app(env=GOOD_ENV if env is None else env,
                       backend=lambda: (query or default_query, info),
                       dist=dist, clock=clock or Clock())
    return TestClient(app), calls


def ask(c, q="What is the total amount of all overdue invoices?", ip="203.0.113.7"):
    return c.post("/api/query", json={"question": q}, headers={"X-Forwarded-For": ip})


# Configuration check ---------------------------------------------------------------------

def test_check_config_accepts_evaluated_setup():
    assert d.check_config(GOOD_ENV, d.EXPECTED_DATASET_SHA256) == []
    no_grounding = {k: v for k, v in GOOD_ENV.items() if k != "GROUNDING_CHECK"}
    assert d.check_config(no_grounding, d.EXPECTED_DATASET_SHA256) == []   # default repair


@pytest.mark.parametrize("change, word", [
    ({"OPENAI_API_KEY": ""}, "OPENAI_API_KEY"),
    ({"OPENAI_MODEL": "gpt-5.4-mini"}, "OPENAI_MODEL"),
    ({"OPENAI_MODEL": "mistral-small-2603"}, "OPENAI_MODEL"),
    ({"OPENAI_BASE_URL": "https://api.mistral.ai/v1"}, "OPENAI_BASE_URL"),
    ({"OPENAI_REASONING_EFFORT": "none"}, "OPENAI_REASONING_EFFORT"),
    ({"GROUNDING_CHECK": "warn"}, "GROUNDING_CHECK"),
    ({"GROUNDING_CHECK": "off"}, "GROUNDING_CHECK"),
    ({"RATE_LIMIT_PER_DAY": "0"}, "RATE_LIMIT_PER_DAY"),
    ({"RATE_LIMIT_PER_IP_HOUR": "many"}, "RATE_LIMIT_PER_IP_HOUR"),
])
def test_check_config_refuses(change, word):
    problems = d.check_config({**GOOD_ENV, **change}, d.EXPECTED_DATASET_SHA256)
    assert len(problems) == 1 and word in problems[0]


def test_check_config_refuses_other_dataset():
    assert any("data-v2" in p for p in d.check_config(GOOD_ENV, "0" * 64))
    assert any("data-v2" in p for p in d.check_config(GOOD_ENV, None))


def test_create_app_refuses_wrong_config(dist):
    with pytest.raises(RuntimeError, match="OPENAI_BASE_URL"):
        make(dist, env={**GOOD_ENV, "OPENAI_BASE_URL": "https://api.mistral.ai/v1"})


def test_create_app_refuses_missing_ui(tmp_path):
    with pytest.raises(RuntimeError, match="index.html"):
        make(tmp_path)


def test_limits_from_env(dist):
    c, _ = make(dist, env={**GOOD_ENV, "RATE_LIMIT_PER_IP_HOUR": "2", "RATE_LIMIT_PER_DAY": "5"})
    lim = c.app.state.limiter
    assert (lim.per_ip_hour, lim.per_day, lim.max_concurrent) == (2, 5, 3)


def test_default_limits(dist):
    c, _ = make(dist)
    lim = c.app.state.limiter
    assert (lim.per_ip_hour, lim.per_day, lim.max_concurrent) == (20, 200, 3)


# Limiter ---------------------------------------------------------------------------------

def test_per_ip_limit_and_rolling_hour():
    clock = Clock()
    lim = d.Limiter(clock=clock)
    for _ in range(20):
        assert lim.acquire("1.1.1.1") is None
        lim.release()
    status, msg, retry = lim.acquire("1.1.1.1")
    assert status == 429 and "20 questions per hour" in msg and retry == 3600
    assert lim.acquire("2.2.2.2") is None          # other clients are not affected
    lim.release()
    clock.t += 3600                                # the first questions leave the window
    assert lim.acquire("1.1.1.1") is None


def test_daily_cap_and_utc_reset():
    clock = Clock()
    lim = d.Limiter(per_ip_hour=1000, clock=clock)
    for i in range(200):
        assert lim.acquire(f"10.0.0.{i % 50}") is None
        lim.release()
    status, msg, retry = lim.acquire("192.0.2.1")
    assert status == 429 and "daily limit of 200" in msg and "00:00 UTC" in msg
    assert 0 < retry <= 86400
    clock.t += retry                                # next UTC day
    assert lim.acquire("192.0.2.1") is None


def test_refused_questions_are_not_counted():
    lim = d.Limiter(per_ip_hour=2, per_day=3, clock=Clock())
    assert lim.acquire("a") is None and lim.acquire("a") is None
    assert lim.acquire("a")[0] == 429
    assert lim.day_count == 2


def test_concurrency_cap():
    lim = d.Limiter(clock=Clock())
    for _ in range(3):
        assert lim.acquire("a") is None
    status, msg, _ = lim.acquire("b")
    assert status == 503 and "busy" in msg
    assert lim.day_count == 3                       # the busy refusal is not counted
    lim.release()
    assert lim.acquire("b") is None


# Endpoints -------------------------------------------------------------------------------

def test_query_passes_question_to_backend(dist):
    c, calls = make(dist)
    r = ask(c)
    assert r.status_code == 200 and r.json()["answer"] == "ok"
    assert calls == ["What is the total amount of all overdue invoices?"]
    assert c.app.state.limiter.in_flight == 0


def test_question_length(dist):
    c, calls = make(dist)
    assert ask(c, "x" * 500).status_code == 200
    r = ask(c, "x" * 501)
    assert r.status_code == 400 and "500 characters" in r.json()["detail"]
    assert len(calls) == 1 and c.app.state.limiter.day_count == 1


@pytest.mark.parametrize("body", [{}, {"question": ""}, {"question": "   "}, {"question": 5}, []])
def test_invalid_body(dist, body):
    c, calls = make(dist)
    assert c.post("/api/query", json=body).status_code == 422
    assert calls == []


def test_oversized_body(dist):
    c, calls = make(dist)
    r = c.post("/api/query", content=b'{"question": "' + b"x" * 20000 + b'"}',
               headers={"Content-Type": "application/json"})
    assert r.status_code == 413 and calls == []


def test_per_ip_limit_over_http(dist):
    c, calls = make(dist, env={**GOOD_ENV, "RATE_LIMIT_PER_IP_HOUR": "2"})
    assert ask(c).status_code == 200 and ask(c).status_code == 200
    r = ask(c)
    assert r.status_code == 429 and int(r.headers["Retry-After"]) > 0
    assert "per hour" in r.json()["detail"]
    assert ask(c, ip="198.51.100.9").status_code == 200
    assert len(calls) == 3


def test_daily_cap_over_http(dist):
    c, calls = make(dist, env={**GOOD_ENV, "RATE_LIMIT_PER_DAY": "2"})
    assert ask(c, ip="a").status_code == 200 and ask(c, ip="b").status_code == 200
    r = ask(c, ip="c")
    assert r.status_code == 429 and "daily limit" in r.json()["detail"]
    assert len(calls) == 2


def test_backend_http_error_is_passed_on_and_slot_released(dist):
    def failing(q):
        raise HTTPException(status_code=504, detail="The language model provider did not respond in time.")
    c, _ = make(dist, query=failing)
    r = ask(c)
    assert r.status_code == 504 and "did not respond" in r.json()["detail"]
    assert c.app.state.limiter.in_flight == 0


def test_concurrent_requests_over_http(dist):
    gate, started = threading.Event(), threading.Semaphore(0)

    def slow(q):
        started.release()
        gate.wait(10)
        return {"answer": "ok"}

    c, _ = make(dist, query=slow)
    results = []
    threads = [threading.Thread(target=lambda i=i: results.append(ask(c, ip=f"ip{i}").status_code))
               for i in range(3)]
    for t in threads:
        t.start()
    for _ in range(3):
        assert started.acquire(timeout=10)
    r = ask(c, ip="ip-extra")
    gate.set()
    for t in threads:
        t.join(10)
    assert r.status_code == 503 and "busy" in r.json()["detail"]
    assert sorted(results) == [200, 200, 200]


def test_client_ip_from_forwarded_header(dist):
    c, _ = make(dist, env={**GOOD_ENV, "RATE_LIMIT_PER_IP_HOUR": "1"})
    assert ask(c, ip="203.0.113.1, 10.0.0.1").status_code == 200
    assert ask(c, ip="203.0.113.1, 10.0.0.2").status_code == 429    # same first entry
    assert list(c.app.state.limiter.by_ip) == ["203.0.113.1"]


def test_dataset_is_filtered(dist):
    c, _ = make(dist)
    body = c.get("/api/dataset").json()
    assert body["sha256"] == d.EXPECTED_DATASET_SHA256 and body["invoices"] == 602
    assert "app_dir" not in body and "someone" not in json.dumps(body)


def test_health(dist):
    c, _ = make(dist)
    assert c.get("/api/health").json() == {"status": "ok"}


@pytest.mark.parametrize("method, path", [
    ("POST", "/query"), ("GET", "/docs"), ("GET", "/openapi.json"), ("GET", "/redoc"),
    ("GET", "/dataset"), ("GET", "/health"), ("GET", "/api/docs"), ("POST", "/api/other"),
])
def test_backend_routes_not_exposed(dist, method, path):
    c, calls = make(dist)
    r = c.request(method, path, json={"question": "x"} if method == "POST" else None)
    assert r.status_code in (404, 405) or "<title>demo</title>" in r.text   # SPA page at most
    assert "openapi" not in r.text.lower() and "app_dir" not in r.text
    assert calls == []


def test_static_ui_and_headers(dist):
    c, _ = make(dist)
    for path in ("/", "/some/page"):
        r = c.get(path)
        assert r.status_code == 200 and "<title>demo</title>" in r.text
        assert r.headers["Cache-Control"] == "no-store"
    r = c.get("/assets/app.js")
    assert r.status_code == 200 and "immutable" in r.headers["Cache-Control"]
    assert c.get("/assets/missing.js").status_code == 404
    assert c.head("/").status_code == 200           # uptime checkers often send HEAD
    assert c.get("/..%2f..%2fdeploy_app.py").status_code == 404
    h = c.get("/api/health").headers
    assert "default-src 'self'" in h["Content-Security-Policy"] and h["X-Frame-Options"] == "DENY"


# The real backend, in a fresh interpreter (sap_mock keeps data-v1 in this process) --------

REAL_CHECK = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
import deploy_app
from fastapi.testclient import TestClient
c = TestClient(deploy_app.create_app())
print(json.dumps({"dataset": c.get("/api/dataset").json(),
                  "health": c.get("/api/health").status_code,
                  "raw_query": c.post("/query", json={"question": "x"}).status_code,
                  "docs_swagger": "swagger" in c.get("/docs").text.lower(),
                  "openapi": c.get("/openapi.json").headers.get("content-type", "")}))
"""


def _clean_env(**extra):
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("OPENAI_") and k not in ("GROUNDING_CHECK", "SENSITIVE_FIELDS",
                                                         "TOOL_RESULT_LIMIT", "RATE_LIMIT_PER_IP_HOUR",
                                                         "RATE_LIMIT_PER_DAY")}
    env.update(extra)
    return env


@pytest.mark.skipif(not (d.DIST / "index.html").is_file(), reason="frontend/dist not built")
def test_real_backend_builds_on_data_v2(tmp_path):
    script = tmp_path / "check.py"
    script.write_text(REAL_CHECK, encoding="utf-8")
    out = subprocess.run([sys.executable, str(script), str(ROOT)], capture_output=True, text=True,
                         cwd=tmp_path, timeout=120, env=_clean_env(**GOOD_ENV))
    assert out.returncode == 0, out.stderr
    got = json.loads(out.stdout.strip().splitlines()[-1])
    assert got["dataset"]["sha256"] == d.EXPECTED_DATASET_SHA256
    assert got["dataset"]["dataset"] == "data-v2" and "app_dir" not in got["dataset"]
    assert got["health"] == 200 and got["raw_query"] == 405
    assert got["docs_swagger"] is False and "json" not in got["openapi"]   # UI page, not the API schema


def test_real_backend_ignores_dotenv_and_refuses_wrong_env(tmp_path):
    """No .env is read: without OPENAI_* in the environment, startup is refused."""
    script = tmp_path / "check.py"
    script.write_text(REAL_CHECK, encoding="utf-8")
    out = subprocess.run([sys.executable, str(script), str(ROOT)], capture_output=True, text=True,
                         cwd=tmp_path, timeout=120, env=_clean_env())
    assert out.returncode != 0
    assert "Refusing to start" in out.stderr and "OPENAI_MODEL" in out.stderr
