"""Bearer token check, request size limit and access log, as one ASGI middleware.

It runs before the request body is read, so an unauthenticated caller cannot upload anything.
A token belongs either to one customer or to the admin. With neither configured the protected
routes answer 404. A wrong token is 401; five failures from one address in 15 minutes is 429.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import time
from dataclasses import dataclass
from typing import Optional

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse

from .config import Settings
from .customers import Customers

log = logging.getLogger("speaker")

PUBLIC_PATHS = ("/health",)
MAX_FAILURES, WINDOW = 5, 900


@dataclass(frozen=True)
class Principal:
    kind: str                       # "customer" or "admin"
    customer_id: Optional[str] = None


class Gate:
    def __init__(self, app, settings: Settings, customers: Customers):
        self.app = app
        self.settings = settings
        self.customers = customers
        self.failures: dict = {}  # address -> (count, window end)

    def check(self, scope, headers: Headers):
        """(None, principal) when allowed, else ((status, error, detail), None)."""
        if scope["path"] in PUBLIC_PATHS:
            return None, None
        admin = self.settings.admin_token_sha256
        if not admin and not len(self.customers):
            return (404, "not_found", "no such route"), None
        ip = (scope.get("client") or ("unknown",))[0]
        now = time.monotonic()
        count, until = self.failures.get(ip, (0, 0.0))
        if until > now and count >= MAX_FAILURES:
            return (429, "too_many_requests", "too many failed attempts"), None
        scheme, _, token = headers.get("authorization", "").partition(" ")
        token = token.strip()
        principal = None
        if scheme.lower() == "bearer" and token:
            customer = self.customers.by_token(token)
            if customer:
                principal = Principal("customer", customer.id)
            elif admin and hmac.compare_digest(hashlib.sha256(token.encode()).hexdigest(), admin):
                principal = Principal("admin")
        if principal:
            if scope["method"] == "POST":
                length = headers.get("content-length", "")
                if not length.isdigit():
                    return (411, "length_required", "send a Content-Length header"), None
                if int(length) > self.settings.max_request_mb * 1024 * 1024:
                    return (413, "too_large", f"the request is larger than {self.settings.max_request_mb} MB"), None
            return None, principal
        self.failures[ip] = (count + 1, until) if until > now else (1, now + WINDOW)
        if len(self.failures) > 10_000:
            self.failures = {k: v for k, v in self.failures.items() if v[1] > now}
        return (401, "unauthorized", "missing or wrong bearer token"), None

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        began = time.monotonic()
        status = 500
        started = False

        async def sender(message):
            nonlocal status, started
            if message["type"] == "http.response.start":
                status, started = message["status"], True
                out = MutableHeaders(scope=message)
                out["cache-control"] = "no-store"
                out["x-content-type-options"] = "nosniff"
            await send(message)

        refused, principal = self.check(scope, Headers(scope=scope))
        if principal:
            scope["principal"] = principal
        try:
            if refused:
                code, error, detail = refused
                await JSONResponse({"error": error, "detail": detail}, code)(scope, receive, sender)
            else:
                await self.app(scope, receive, sender)
        except Exception as e:  # only the type: messages and tracebacks may quote file paths
            log.error("unhandled %s", type(e).__name__)
            if not started:
                await JSONResponse({"error": "internal", "detail": "the request could not be processed"}, 500)(scope, receive, sender)
        finally:
            # The route template, never the raw path or query string.
            route = getattr(scope.get("route"), "path", "-")
            if route != "/health":
                who = principal.customer_id or "admin" if principal else "-"
                log.info("request method=%s route=%s status=%d customer=%s ms=%d", scope["method"], route, status, who, (time.monotonic() - began) * 1000)
