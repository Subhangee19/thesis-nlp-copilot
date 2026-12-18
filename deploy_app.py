"""deploy_app.py

Public demo deployment (Render, one container): the evaluated app v0.6 on
data-v2 plus the built React UI, behind rate limits. The app modules are not
changed. This file builds the backend exactly as serve.py does and exposes a
new, minimal app with only:

    GET  /api/health    liveness (Render health check)
    GET  /api/dataset   dataset id, sha256 and counts (no local path)
    POST /api/query     -> main.query(), after the limits below
    GET  /*             frontend/dist (single-page fallback)

The backend's own routes (/query, /docs, /openapi.json, /dataset with
app_dir) and its permissive CORS are not reachable: main.app is never served.

Limits (in memory; they reset when the service restarts):
    - 20 questions per client IP per rolling hour   (RATE_LIMIT_PER_IP_HOUR)
    - 200 questions per UTC day, all clients         (RATE_LIMIT_PER_DAY)
    - 500 characters per question, 3 questions in flight at once

Configuration comes from environment variables only: no .env file is read.
Startup is refused unless the configuration is the evaluated one
(OPENAI_MODEL gpt-5.4-mini-2026-03-17, GROUNDING_CHECK repair, data-v2,
OPENAI_BASE_URL and OPENAI_REASONING_EFFORT unset, OPENAI_API_KEY set).

    uvicorn --factory deploy_app:create_app --host 0.0.0.0 --port 10000

The client IP is the first X-Forwarded-For entry (set by Render's proxy). A
client can spoof that entry and so get around the per-IP limit, but not the
daily cap. LOG_PROXY_HEADERS=1 logs the proxy headers of each question once
deployed, to check which entry the proxy sets.
"""
from __future__ import annotations

import json
import logging
import os
import sys
import time
from collections import deque
from collections.abc import Callable, Mapping
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, Response

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from ui.serve_ui import SECURITY_HEADERS, resolve_static, safe_dataset  # noqa: E402

logger = logging.getLogger("deploy_app")

EXPECTED_MODEL = "gpt-5.4-mini-2026-03-17"
EXPECTED_DATASET_SHA256 = "f594f86ba607dd4481f7e3eb07a58975d0c843af8f2af865080db186eaa7ab05"
DATA_PATH = HERE / "data" / "sap_data_v2.json"
DIST = HERE / "frontend" / "dist"

DEFAULT_PER_IP_HOUR = 20
DEFAULT_PER_DAY = 200
MAX_QUESTION_CHARS = 500
MAX_CONCURRENT = 3
MAX_BODY_BYTES = 16 * 1024
HOUR_S = 3600

PROXY_HEADERS = ("x-forwarded-for", "x-real-ip", "true-client-ip", "cf-connecting-ip")

QueryFn = Callable[[str], object]


# Configuration check ---------------------------------------------------------------------

def check_config(env: Mapping[str, str], dataset_sha256: str | None) -> list[str]:
    """Problems that make the deployment differ from the evaluated configuration."""
    problems = []
    if not (env.get("OPENAI_API_KEY") or "").strip():
        problems.append("OPENAI_API_KEY is not set.")
    if env.get("OPENAI_MODEL") != EXPECTED_MODEL:
        problems.append(f"OPENAI_MODEL must be {EXPECTED_MODEL}.")
    if (env.get("OPENAI_BASE_URL") or "").strip():
        problems.append("OPENAI_BASE_URL must be unset (OpenAI default endpoint).")
    if (env.get("OPENAI_REASONING_EFFORT") or "").strip():
        problems.append("OPENAI_REASONING_EFFORT must be unset.")
    grounding = env.get("GROUNDING_CHECK")
    if grounding is not None and grounding.strip().lower() != "repair":
        problems.append("GROUNDING_CHECK must be repair (or unset, default repair).")
    if dataset_sha256 != EXPECTED_DATASET_SHA256:
        problems.append("The dataset is not data-v2 (sha256 mismatch).")
    for name in ("RATE_LIMIT_PER_IP_HOUR", "RATE_LIMIT_PER_DAY"):
        raw = env.get(name)
        if raw is not None and not (raw.strip().isdigit() and int(raw) > 0):
            problems.append(f"{name} must be a positive integer.")
    return problems


def _limit(env: Mapping[str, str], name: str, default: int) -> int:
    raw = (env.get(name) or "").strip()
    return int(raw) if raw.isdigit() and int(raw) > 0 else default


# Limits ----------------------------------------------------------------------------------

class Limiter:
    """Per-IP rolling hour, global UTC day and in-flight cap. Used from the event loop only."""

    def __init__(self, per_ip_hour: int = DEFAULT_PER_IP_HOUR, per_day: int = DEFAULT_PER_DAY,
                 max_concurrent: int = MAX_CONCURRENT, clock: Callable[[], float] = time.time):
        self.per_ip_hour, self.per_day, self.max_concurrent = per_ip_hour, per_day, max_concurrent
        self.clock = clock
        self.by_ip: dict[str, deque[float]] = {}
        self.day: str | None = None
        self.day_count = 0
        self.in_flight = 0

    def _today(self, now: float) -> str:
        return datetime.fromtimestamp(now, tz=timezone.utc).strftime("%Y-%m-%d")

    def acquire(self, ip: str) -> tuple[int, str, int] | None:
        """Admit one question, or return (status, message, retry_after_s)."""
        now = self.clock()
        today = self._today(now)
        if today != self.day:
            self.day, self.day_count = today, 0
        if self.day_count >= self.per_day:
            midnight = datetime.fromtimestamp(now, tz=timezone.utc).replace(
                hour=0, minute=0, second=0, microsecond=0).timestamp() + 86400
            return (429, f"The demo's daily limit of {self.per_day} questions has been reached. "
                         "It resets at 00:00 UTC.", max(1, int(midnight - now)))
        hits = self.by_ip.get(ip)
        if hits is not None:
            while hits and hits[0] <= now - HOUR_S:
                hits.popleft()
            if not hits:
                del self.by_ip[ip]
                hits = None
        if hits is not None and len(hits) >= self.per_ip_hour:
            wait = max(1, int(hits[0] + HOUR_S - now))
            return (429, f"You have reached the limit of {self.per_ip_hour} questions per hour. "
                         f"Please try again in {max(1, -(-wait // 60))} min.", wait)
        if self.in_flight >= self.max_concurrent:
            return (503, "The demo is busy answering other questions. Please try again in a moment.", 5)
        self.by_ip.setdefault(ip, deque()).append(now)
        self.day_count += 1
        self.in_flight += 1
        return None

    def release(self) -> None:
        self.in_flight = max(0, self.in_flight - 1)


def client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    first = forwarded.split(",")[0].strip()
    if first:
        return first
    return request.client.host if request.client else "unknown"


# Backend ---------------------------------------------------------------------------------

def load_backend() -> tuple[QueryFn, dict]:
    """Build the evaluated app as serve.py does (data-v2) and return (query, dataset info).

    main.py calls load_dotenv() at import; it is disabled here so that the
    deployment reads its configuration from real environment variables only.
    """
    import dotenv
    dotenv.load_dotenv = lambda *a, **k: False          # before main is imported
    import serve
    _, info = serve.build_app(HERE, DATA_PATH)
    import main

    def query(question: str) -> object:
        return main.query(main.QueryRequest(question=question))

    return query, info


# App -------------------------------------------------------------------------------------

def _error(status: int, detail: str, retry_after: int | None = None) -> JSONResponse:
    headers = {"Retry-After": str(retry_after)} if retry_after else None
    return JSONResponse({"detail": detail}, status_code=status, headers=headers)


def create_app(env: Mapping[str, str] | None = None,
               backend: Callable[[], tuple[QueryFn, dict]] = load_backend,
               dist: Path = DIST, clock: Callable[[], float] = time.time) -> FastAPI:
    env = os.environ if env is None else env
    query_fn, info = backend()
    problems = check_config(env, info.get("sha256") if isinstance(info, dict) else None)
    if problems:
        raise RuntimeError("Refusing to start: the configuration differs from the evaluated one: "
                           + " ".join(problems))
    if not (dist / "index.html").is_file():
        raise RuntimeError(f"{dist / 'index.html'} not found: build the UI (npm run build) first.")
    public_dataset = safe_dataset(info)
    limiter = Limiter(_limit(env, "RATE_LIMIT_PER_IP_HOUR", DEFAULT_PER_IP_HOUR),
                      _limit(env, "RATE_LIMIT_PER_DAY", DEFAULT_PER_DAY), clock=clock)
    log_proxy = (env.get("LOG_PROXY_HEADERS") or "") == "1"

    app = FastAPI(title="SAP NL interface demo", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.limiter = limiter

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        for k, v in SECURITY_HEADERS.items():
            response.headers.setdefault(k, v)
        if not request.url.path.startswith("/assets/"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    @app.get("/api/health")
    def api_health():
        return {"status": "ok"}

    @app.get("/api/dataset")
    def api_dataset():
        return public_dataset

    @app.post("/api/query")
    async def api_query(request: Request):
        try:
            length = int(request.headers.get("content-length", "0"))
        except ValueError:
            length = -1
        if length < 0 or length > MAX_BODY_BYTES:
            return _error(413, "Request too large.")
        body = await request.body()
        if len(body) > MAX_BODY_BYTES:
            return _error(413, "Request too large.")
        try:
            question = json.loads(body).get("question")
        except (ValueError, AttributeError, UnicodeDecodeError):
            question = None
        if not isinstance(question, str) or not question.strip():
            return _error(422, "The question is empty or not valid.")
        if len(question) > MAX_QUESTION_CHARS:
            return _error(400, f"Questions are limited to {MAX_QUESTION_CHARS} characters.")

        ip = client_ip(request)
        if log_proxy:
            logger.info("proxy headers: %s", {h: request.headers.get(h) for h in PROXY_HEADERS})
        refused = limiter.acquire(ip)
        if refused:
            return _error(*refused)
        try:
            result = await run_in_threadpool(query_fn, question)
        except HTTPException as exc:
            return _error(exc.status_code, str(exc.detail))
        finally:
            limiter.release()
        return result

    @app.api_route("/api/{rest:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
    def api_not_found(rest: str):
        return _error(404, "Not found.")

    @app.api_route("/{path:path}", methods=["GET", "HEAD"])
    def static(path: str):
        f = resolve_static(dist, "/" + path)
        if f is None:
            return Response("Not found", status_code=404, media_type="text/plain")
        headers = {"Cache-Control": "public, max-age=31536000, immutable"} if path.startswith("assets/") else None
        return FileResponse(f, headers=headers)

    return app
