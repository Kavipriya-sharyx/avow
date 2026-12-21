"""Bearer token check, request size limit and access log, as one ASGI middleware.

It runs before the request body is read, so an unauthenticated caller cannot upload anything.
Auth behaves like the registry's admin API: 404 when no token is configured, 401 on a wrong
token, 429 after 5 failures from one address in 15 minutes.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import time

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse

from .config import Settings

log = logging.getLogger("speaker")

PUBLIC_PATHS = ("/health",)
MAX_FAILURES, WINDOW = 5, 900


class Gate:
    def __init__(self, app, settings: Settings):
        self.app = app
        self.settings = settings
        self.failures: dict = {}  # address -> (count, window end)

    def check(self, scope, headers: Headers):
        """None when allowed, else (status, error, detail)."""
        if scope["path"] in PUBLIC_PATHS:
            return None
        if not self.settings.token_sha256:
            return 404, "not_found", "no such route"
        ip = (scope.get("client") or ("unknown",))[0]
        now = time.monotonic()
        count, until = self.failures.get(ip, (0, 0.0))
        if until > now and count >= MAX_FAILURES:
            return 429, "too_many_requests", "too many failed attempts"
        scheme, _, token = headers.get("authorization", "").partition(" ")
        given = hashlib.sha256(token.strip().encode()).hexdigest()
        if scheme.lower() == "bearer" and hmac.compare_digest(given, self.settings.token_sha256):
            if scope["method"] == "POST":
                length = headers.get("content-length", "")
                if not length.isdigit():
                    return 411, "length_required", "send a Content-Length header"
                if int(length) > self.settings.max_request_mb * 1024 * 1024:
                    return 413, "too_large", f"the request is larger than {self.settings.max_request_mb} MB"
            return None
        self.failures[ip] = (count + 1, until) if until > now else (1, now + WINDOW)
        if len(self.failures) > 10_000:
            self.failures = {k: v for k, v in self.failures.items() if v[1] > now}
        return 401, "unauthorized", "missing or wrong bearer token"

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

        refused = self.check(scope, Headers(scope=scope))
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
                log.info("request method=%s route=%s status=%d ms=%d", scope["method"], route, status, (time.monotonic() - began) * 1000)
