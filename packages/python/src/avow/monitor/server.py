"""HTTP server for Avow Monitor (standard library only).

Guards:     POST /api/v1/sync            Authorization: Bearer <ingest token>
Dashboard:  GET  /                       sign in with the admin token
            GET  /api/v1/overview        totals for today, agents, latest alerts
            GET  /api/v1/receipts        ?agent=&outcome=&before=
            GET  /api/v1/receipts.csv    ?agent=&outcome=&from=&to=  (newest 50,000 rows at most)
            POST /api/v1/agents/stop     {"agent", "reason"}   (header X-Avow: 1)
            POST /api/v1/agents/resume   {"agent"}             (header X-Avow: 1)
            POST /api/v1/agents/recheck  {"agent"}             (header X-Avow: 1)
Health:     GET  /health
"""
from __future__ import annotations

import csv
import hashlib
import hmac
import io
import json
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, Optional, Tuple
from urllib.parse import parse_qs, urlsplit

from .core import Monitor, SyncError
from .page import DASHBOARD_HTML, LOGIN_HTML
from .store import as_json, day_start

MAX_BODY = 4 * 1024 * 1024
SESSION_SECONDS = 12 * 3600


def _digest(token: str) -> bytes:
    return hashlib.sha256(token.encode("utf-8")).digest()


OUTCOMES = ("done", "denied", "failed", "cancelled", "duplicate")


def _epoch(value: Optional[str]) -> Optional[int]:
    return int(value) if value and value.isdigit() else None


def _csv_cell(value: Any) -> str:
    text = "" if value is None else str(value)
    # A cell starting with one of these is a formula to Excel and Sheets (CSV injection).
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


# Most rows one CSV download returns (newest first). Use from= and to= to export older rows.
CSV_MAX_ROWS = 50_000


def receipts_csv(rows: List[Dict[str, Any]]) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["time", "agent", "action", "result", "code", "reason", "target", "seq"])
    for row in rows:
        writer.writerow([
            time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(row["at"])),
            _csv_cell(row.get("agent_name") or row.get("agent")),
            _csv_cell(row.get("action")),
            _csv_cell(row.get("outcome")),
            _csv_cell(row.get("code")),
            _csv_cell(row.get("reason")),
            _csv_cell(row.get("target")),
            row.get("seq"),
        ])
    return out.getvalue()


class MonitorServer:
    def __init__(self, monitor: Monitor, *, admin_token: str, ingest_token: str, secure_cookies: bool = False, mailer: Any = None):
        if len(admin_token) < 16 or len(ingest_token) < 16:
            raise ValueError("admin and ingest tokens must be at least 16 characters")
        if hmac.compare_digest(admin_token, ingest_token):
            raise ValueError("use different tokens for the dashboard and for guards")
        self.monitor = monitor
        self._admin = _digest(admin_token)
        self._ingest = _digest(ingest_token)
        self.secure_cookies = secure_cookies
        self.mailer = mailer
        self._sessions: Dict[str, float] = {}
        self._failures: Dict[str, Tuple[int, float]] = {}
        self._lock = threading.Lock()

    # -- auth helpers ----------------------------------------------------------------------

    def new_session(self) -> str:
        sid = secrets.token_urlsafe(32)
        with self._lock:
            now = time.time()
            self._sessions = {k: v for k, v in self._sessions.items() if v > now}
            self._sessions[sid] = now + SESSION_SECONDS
        return sid

    def session_ok(self, sid: Optional[str]) -> bool:
        if not sid:
            return False
        with self._lock:
            exp = self._sessions.get(sid)
            return bool(exp and exp > time.time())

    def end_session(self, sid: Optional[str]) -> None:
        with self._lock:
            self._sessions.pop(sid or "", None)

    def login_blocked(self, ip: str) -> bool:
        with self._lock:
            n, until = self._failures.get(ip, (0, 0.0))
            return n >= 5 and until > time.time()

    def login_failed(self, ip: str) -> None:
        with self._lock:
            n, until = self._failures.get(ip, (0, 0.0))
            if until <= time.time():
                n = 0
            self._failures[ip] = (n + 1, time.time() + 900)

    def check_admin(self, token: str) -> bool:
        return hmac.compare_digest(_digest(token), self._admin)

    def check_ingest(self, token: str) -> bool:
        return hmac.compare_digest(_digest(token), self._ingest)

    # -- serving ---------------------------------------------------------------------------

    def handler(self):
        srv = self

        class Handler(BaseHTTPRequestHandler):
            server_version = "AvowMonitor"
            sys_version = ""

            def log_message(self, fmt: str, *args: Any) -> None:  # quiet by default
                pass

            # helpers
            def _send(self, status: int, body: bytes, ctype: str = "application/json", headers: Optional[Dict[str, str]] = None) -> None:
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("X-Frame-Options", "DENY")
                if ctype.startswith("text/html"):
                    self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; img-src 'self' data:; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(body)

            def _json(self, status: int, obj: Any, headers: Optional[Dict[str, str]] = None) -> None:
                self._send(status, as_json(obj), "application/json; charset=utf-8", headers)

            def _body(self) -> Optional[Dict[str, Any]]:
                n = int(self.headers.get("Content-Length") or 0)
                if n > MAX_BODY:
                    self._json(413, {"error": "too_large"})
                    return None
                try:
                    data = json.loads(self.rfile.read(n) or b"{}")
                except ValueError:
                    self._json(400, {"error": "bad_json"})
                    return None
                if not isinstance(data, dict):
                    self._json(400, {"error": "bad_json"})
                    return None
                return data

            def _cookie(self) -> Optional[str]:
                for part in (self.headers.get("Cookie") or "").split(";"):
                    k, _, v = part.strip().partition("=")
                    if k == "avow_monitor":
                        return v
                return None

            def _ip(self) -> str:
                return self.client_address[0]

            def _admin(self, state_changing: bool = False) -> bool:
                if not srv.session_ok(self._cookie()):
                    self._json(401, {"error": "sign_in"})
                    return False
                if state_changing and self.headers.get("X-Avow") != "1":
                    self._json(403, {"error": "missing_header"})
                    return False
                return True

            # routes
            def do_HEAD(self) -> None:
                self.do_GET()

            def do_GET(self) -> None:
                url = urlsplit(self.path)
                q = {k: v[0] for k, v in parse_qs(url.query).items()}
                if url.path == "/health":
                    return self._json(200, {"ok": True})
                if url.path == "/":
                    page = DASHBOARD_HTML if srv.session_ok(self._cookie()) else LOGIN_HTML
                    return self._send(200, page.encode("utf-8"), "text/html; charset=utf-8")
                if url.path == "/api/v1/overview":
                    if not self._admin():
                        return
                    m = srv.monitor
                    since = day_start(m.clock())
                    mail = None
                    if srv.mailer is not None:
                        mail = {"to": srv.mailer.to, "last_error": srv.mailer.last_error}
                    return self._json(200, {
                        "now": int(m.clock()),
                        "today": m.store.totals(since),
                        "agents": m.store.agents(since),
                        "alerts": m.store.events(limit=30),
                        "email": mail,
                    })
                if url.path == "/api/v1/receipts":
                    if not self._admin():
                        return
                    before = int(q["before"]) if q.get("before", "").isdigit() else None
                    outcome = q.get("outcome") if q.get("outcome") in OUTCOMES else None
                    return self._json(200, {"receipts": srv.monitor.store.receipts(agent=q.get("agent") or None, outcome=outcome, before=before, limit=100)})
                if url.path == "/api/v1/receipts.csv":
                    if not self._admin():
                        return
                    # Capped so one click cannot load a huge database into memory: newest rows first,
                    # one extra row fetched to tell whether the export was cut short.
                    cap = CSV_MAX_ROWS
                    rows = srv.monitor.store.receipts(
                        agent=q.get("agent") or None,
                        outcome=q.get("outcome") if q.get("outcome") in OUTCOMES else None,
                        limit=cap + 1,
                        max_limit=cap + 1,
                        since=_epoch(q.get("from")),
                        until=_epoch(q.get("to")),
                    )
                    truncated = len(rows) > cap
                    headers = {"Content-Disposition": 'attachment; filename="receipts.csv"'}
                    if truncated:
                        rows = rows[:cap]
                        headers["X-Avow-Truncated"] = f"newest {cap} rows; narrow the dates with from= and to= for the rest"
                    return self._send(200, receipts_csv(rows).encode("utf-8"), "text/csv; charset=utf-8", headers)
                return self._json(404, {"error": "not_found"})

            def do_POST(self) -> None:
                path = urlsplit(self.path).path
                if path == "/api/v1/sync":
                    auth = self.headers.get("Authorization") or ""
                    if not (auth.startswith("Bearer ") and srv.check_ingest(auth[7:].strip())):
                        return self._json(401, {"error": "bad_token"})
                    body = self._body()
                    if body is None:
                        return
                    try:
                        return self._json(200, srv.monitor.sync(body))
                    except SyncError as e:
                        return self._json(e.status, {"error": e.code, "detail": e.detail})
                if path == "/login":
                    ip = self._ip()
                    if srv.login_blocked(ip):
                        return self._json(429, {"error": "too_many_attempts"})
                    body = self._body()
                    if body is None:
                        return
                    if not srv.check_admin(str(body.get("token") or "")):
                        srv.login_failed(ip)
                        return self._json(401, {"error": "wrong_token"})
                    sid = srv.new_session()
                    cookie = f"avow_monitor={sid}; Path=/; HttpOnly; SameSite=Strict; Max-Age={SESSION_SECONDS}" + ("; Secure" if srv.secure_cookies else "")
                    return self._json(200, {"ok": True}, {"Set-Cookie": cookie})
                if path == "/logout":
                    srv.end_session(self._cookie())
                    return self._json(200, {"ok": True}, {"Set-Cookie": "avow_monitor=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict"})
                if path in ("/api/v1/agents/stop", "/api/v1/agents/resume", "/api/v1/agents/recheck"):
                    if not self._admin(state_changing=True):
                        return
                    body = self._body()
                    if body is None:
                        return
                    agent = str(body.get("agent") or "")
                    m = srv.monitor
                    if path.endswith("/recheck"):
                        return self._json(200, m.recheck(agent))
                    ok = m.stop(agent, str(body.get("reason") or "")) if path.endswith("/stop") else m.resume(agent)
                    return self._json(200 if ok else 404, {"ok": ok})
                return self._json(404, {"error": "not_found"})

        return Handler

    def serve(self, host: str = "127.0.0.1", port: int = 8790) -> ThreadingHTTPServer:
        httpd = ThreadingHTTPServer((host, port), self.handler())
        httpd.daemon_threads = True
        return httpd
