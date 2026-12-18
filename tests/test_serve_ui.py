"""ui/serve_ui.py: proxy allow-list, /dataset filtering, errors, port guard.

Offline: the backend is a fake opener, no sockets are opened.
"""
from __future__ import annotations

import io
import json
import sys
import urllib.error
from email.message import Message
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ui"))
import serve_ui  # noqa: E402

SHA = "f594f86ba607dd4481f7e3eb07a58975d0c843af8f2af865080db186eaa7ab05"
BACKEND = "http://127.0.0.1:8001"
LOCAL_PATH = "C:\\Users\\someone\\OneDrive - Company\\Thesis"


def _headers(ctype: str = "application/json") -> Message:
    m = Message()
    m["Content-Type"] = ctype
    return m


class FakeResponse:
    def __init__(self, status: int, payload: object):
        self.status = status
        self._data = json.dumps(payload).encode()
        self.headers = _headers()

    def read(self) -> bytes:
        return self._data

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeOpener:
    """Records requests and returns a canned response (or raises)."""

    def __init__(self, response=None, exc: Exception | None = None):
        self.response, self.exc, self.requests = response, exc, []

    def __call__(self, req, timeout=None):
        self.requests.append((req.get_method(), req.full_url, req.data, dict(req.header_items()), timeout))
        if self.exc:
            raise self.exc
        return self.response


def call(method, path, body=None, opener=None):
    status, data, ctype = serve_ui.api_response(method, path, body, BACKEND, 30, opener)
    return status, json.loads(data), ctype


def test_dataset_strips_app_dir_and_unknown_fields():
    opener = FakeOpener(FakeResponse(200, {
        "dataset": "data-v2", "sha256": SHA, "departments": 9, "employees": 150,
        "invoices": 602, "procurement_costs": 396, "app_dir": LOCAL_PATH, "extra": "x"}))
    status, body, ctype = call("GET", "/api/dataset", opener=opener)
    assert status == 200 and ctype == "application/json"
    assert body == {"dataset": "data-v2", "sha256": SHA, "departments": 9, "employees": 150,
                    "invoices": 602, "procurement_costs": 396}
    assert "Users" not in json.dumps(body)
    assert opener.requests[0][:2] == ("GET", BACKEND + "/dataset")


def test_dataset_with_invalid_fields_is_not_passed_on():
    opener = FakeOpener(FakeResponse(200, {"dataset": LOCAL_PATH, "sha256": SHA}))
    status, body, _ = call("GET", "/api/dataset", opener=opener)
    assert status == 502 and "Users" not in json.dumps(body)


def test_query_is_forwarded_unchanged():
    answer = {"question": "Q?", "answer": "A", "tool_calls": [], "model": "m", "latency_ms": 5}
    opener = FakeOpener(FakeResponse(200, answer))
    raw = json.dumps({"question": "Q?"}).encode()
    status, body, _ = call("POST", "/api/query", raw, opener)
    assert status == 200 and body == answer
    method, url, data, headers, timeout = opener.requests[0]
    assert (method, url, data, timeout) == ("POST", BACKEND + "/query", raw, 30)
    assert headers["Content-type"] == "application/json"


def test_health_is_forwarded():
    status, body, _ = call("GET", "/api/health", opener=FakeOpener(FakeResponse(200, {"status": "ok"})))
    assert status == 200 and body == {"status": "ok"}


@pytest.mark.parametrize("method,path", [
    ("GET", "/api/docs"), ("GET", "/api/openapi.json"), ("GET", "/api/query"),
    ("POST", "/api/health"), ("GET", "/api/../dataset"), ("GET", "/apix/health"),
])
def test_only_allowed_endpoints_reach_the_backend(method, path):
    opener = FakeOpener(FakeResponse(200, {}))
    status, _, _ = call(method, path, b"{}" if method == "POST" else None, opener)
    assert status == 404 and opener.requests == []


def test_backend_down_gives_502_with_detail():
    opener = FakeOpener(exc=urllib.error.URLError(ConnectionRefusedError()))
    status, body, _ = call("GET", "/api/health", opener=opener)
    assert status == 502 and body == {"detail": "The backend is not reachable."}


def test_backend_http_errors_pass_through():
    err = urllib.error.HTTPError(BACKEND + "/query", 504, "Gateway Timeout", _headers(),
                                 io.BytesIO(b'{"detail": "The language model provider timed out."}'))
    status, body, _ = call("POST", "/api/query", b'{"question": "Q?"}', FakeOpener(exc=err))
    assert status == 504 and body["detail"] == "The language model provider timed out."


def test_port_8000_is_refused_for_server_and_backend(tmp_path):
    (tmp_path / "index.html").write_text("<!doctype html>")
    with pytest.raises(SystemExit, match="8000"):
        serve_ui.main(["--port", "8000", "--dist", str(tmp_path)])
    with pytest.raises(SystemExit, match="8000"):
        serve_ui.main(["--backend", "http://127.0.0.1:8000", "--dist", str(tmp_path)])


def test_missing_build_is_reported(tmp_path):
    with pytest.raises(SystemExit, match="npm run build"):
        serve_ui.main(["--dist", str(tmp_path / "missing")])


def test_static_files_spa_fallback_and_no_traversal(tmp_path):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("index")
    (dist / "assets" / "app.js").write_text("js")
    (tmp_path / "secret.txt").write_text("secret")
    assert serve_ui.resolve_static(dist, "/").name == "index.html"
    assert serve_ui.resolve_static(dist, "/assets/app.js").name == "app.js"
    assert serve_ui.resolve_static(dist, "/some/route").name == "index.html"
    assert serve_ui.resolve_static(dist, "/assets/missing.js") is None
    assert serve_ui.resolve_static(dist, "/../secret.txt") is None
    assert serve_ui.resolve_static(dist, "/%2e%2e/secret.txt") is None
