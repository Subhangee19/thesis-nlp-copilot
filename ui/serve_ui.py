"""Serve the built demo UI and proxy /api/* to the backend (standard library only).

The evaluated backend is not changed: this server only forwards three
endpoints and filters GET /dataset so that no local path (app_dir) reaches
the browser.

    cd frontend && npm ci && npm run build && cd ..
    python serve.py --data data/sap_data_v2.json --port 8001      # backend
    python ui/serve_ui.py                                         # http://127.0.0.1:8030

Options: --port (default 8030), --host (default 127.0.0.1), --backend
(default http://127.0.0.1:8001), --dist (default frontend/dist), --timeout.
Port 8000 is refused, for this server and for the backend URL.
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import re
import sys
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DIST = ROOT / "frontend" / "dist"
DEFAULT_BACKEND = "http://127.0.0.1:8001"
RESERVED_PORT = 8000
MAX_BODY = 64 * 1024

# The only endpoints the browser may reach (method, backend path).
ALLOWED = {("GET", "/health"), ("GET", "/dataset"), ("POST", "/query")}
SAFE_DATASET_COUNTS = ("departments", "employees", "invoices", "procurement_costs")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_DATASET_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'"
    ),
}

Opener = Callable[..., object]


def check_port(port: int, what: str = "port") -> None:
    if port == RESERVED_PORT:
        raise SystemExit(f"{what} {RESERVED_PORT} is reserved for the developer's own server; use 8001 or higher.")


def safe_dataset(raw: object) -> dict | None:
    """Allow-list of GET /dataset fields: dataset id, sha256 and counts. Drops app_dir."""
    if not isinstance(raw, dict):
        return None
    ds, sha = raw.get("dataset"), raw.get("sha256")
    if not (isinstance(ds, str) and _DATASET_ID.match(ds)):
        return None
    if not (isinstance(sha, str) and _SHA256.match(sha)):
        return None
    out: dict = {"dataset": ds, "sha256": sha}
    for key in SAFE_DATASET_COUNTS:
        v = raw.get(key)
        out[key] = v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None
    return out


def _json(status: int, payload: object) -> tuple[int, bytes, str]:
    return status, json.dumps(payload).encode("utf-8"), "application/json"


def forward(method: str, path: str, body: bytes | None, backend: str, timeout: float,
            opener: Opener = urllib.request.urlopen) -> tuple[int, bytes, str]:
    """Send one request to the backend; map connection problems to 502."""
    req = urllib.request.Request(backend.rstrip("/") + path, data=body, method=method)
    if body is not None:
        req.add_header("Content-Type", "application/json")
    req.add_header("Accept", "application/json")
    try:
        with opener(req, timeout=timeout) as resp:
            return resp.status, resp.read(), resp.headers.get_content_type()
    except urllib.error.HTTPError as e:
        ctype = e.headers.get_content_type() if e.headers else "application/json"
        return e.code, e.read(), ctype
    except (urllib.error.URLError, TimeoutError, OSError):
        return _json(502, {"detail": "The backend is not reachable."})


def api_response(method: str, api_path: str, body: bytes | None, backend: str, timeout: float,
                 opener: Opener = urllib.request.urlopen) -> tuple[int, bytes, str]:
    """Handle one /api/* request: allow-list, forward, filter /dataset."""
    path = urlsplit(api_path).path
    if not path.startswith("/api/"):
        return _json(404, {"detail": "Not found."})
    path = path[len("/api"):]
    if (method, path) not in ALLOWED:
        return _json(404, {"detail": "Not found."})
    status, data, ctype = forward(method, path, body if method == "POST" else None, backend, timeout, opener)
    if path == "/dataset" and status == 200:
        try:
            safe = safe_dataset(json.loads(data))
        except (ValueError, UnicodeDecodeError):
            safe = None
        if safe is None:
            return _json(502, {"detail": "The backend returned no dataset information."})
        return _json(200, safe)
    return status, data, ctype


def resolve_static(dist: Path, url_path: str) -> Path | None:
    """Map a URL path to a file inside dist; unknown non-asset paths get index.html (SPA)."""
    rel = unquote(urlsplit(url_path).path).lstrip("/")
    dist = dist.resolve()
    candidate = (dist / rel).resolve() if rel else dist / "index.html"
    try:
        candidate.relative_to(dist)
    except ValueError:
        return None  # path traversal
    if candidate.is_file():
        return candidate
    if rel.startswith("assets/") or "." in Path(rel).name:
        return None  # missing asset: real 404
    index = dist / "index.html"
    return index if index.is_file() else None


def make_handler(dist: Path, backend: str, timeout: float) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        server_version = "serve_ui"
        sys_version = ""

        def _send(self, status: int, data: bytes, ctype: str, head: bool = False) -> None:
            self.send_response(status)
            self.send_header("Content-Type", f"{ctype}; charset=utf-8" if ctype.startswith(("text/", "application/json", "application/javascript")) else ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store" if not self.path.startswith("/assets/") else "public, max-age=31536000, immutable")
            for k, v in SECURITY_HEADERS.items():
                self.send_header(k, v)
            self.end_headers()
            if not head:
                self.wfile.write(data)

        def _static(self, head: bool = False) -> None:
            f = resolve_static(dist, self.path)
            if f is None:
                self._send(404, b"Not found", "text/plain", head)
                return
            ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
            self._send(200, f.read_bytes(), ctype, head)

        def do_GET(self) -> None:  # noqa: N802
            if self.path.startswith("/api/"):
                self._send(*api_response("GET", self.path, None, backend, timeout))
            else:
                self._static()

        def do_HEAD(self) -> None:  # noqa: N802
            self._static(head=True)

        def do_POST(self) -> None:  # noqa: N802
            if not self.path.startswith("/api/"):
                self._send(*_json(405, {"detail": "Method not allowed."}))
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                length = -1
            if length < 0 or length > MAX_BODY:
                self._send(*_json(413, {"detail": "Request too large."}))
                return
            body = self.rfile.read(length) if length else b""
            self._send(*api_response("POST", self.path, body, backend, timeout))

        def log_message(self, fmt: str, *args: object) -> None:
            # Request line and status only; bodies (questions) are not logged.
            sys.stderr.write(f"{self.address_string()} - {fmt % args}\n")

    return Handler


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Serve the demo UI and proxy /api/* to the backend.")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8030)
    ap.add_argument("--backend", default=DEFAULT_BACKEND)
    ap.add_argument("--dist", type=Path, default=DEFAULT_DIST)
    ap.add_argument("--timeout", type=float, default=300.0, help="seconds per backend request")
    args = ap.parse_args(argv)

    check_port(args.port)
    backend_port = urlsplit(args.backend).port
    if backend_port is not None:
        check_port(backend_port, "backend port")
    if not (args.dist / "index.html").is_file():
        raise SystemExit(f"{args.dist / 'index.html'} not found: run `npm ci && npm run build` in frontend/ first.")

    server = ThreadingHTTPServer((args.host, args.port), make_handler(args.dist, args.backend, args.timeout))
    print(f"Demo UI on http://{args.host}:{args.port}  (backend {args.backend})", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
