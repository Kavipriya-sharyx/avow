"""Small HTTP helper for the scripts (standard library only)."""

from __future__ import annotations

import json
import os
import secrets
import sys
import urllib.error
import urllib.request
from urllib.parse import urlsplit

DEFAULT_URL = "http://127.0.0.1:8791"


def token() -> str:
    value = os.environ.get("API_TOKEN", "")
    if not value:
        sys.exit("Set API_TOKEN to the bearer token (not its hash).")
    return value


def check_url(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme != "https" and parts.hostname not in ("127.0.0.1", "localhost", "::1"):
        sys.exit("Refusing to send voice recordings over plain HTTP to another machine. Use an SSH tunnel or HTTPS.")
    return url.rstrip("/")


def request(method: str, url: str, body: bytes = None, content_type: str = None) -> bytes:
    headers = {"Authorization": f"Bearer {token()}"}
    if content_type:
        headers["Content-Type"] = content_type
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=body, headers=headers, method=method), timeout=600) as res:
            return res.read()
    except urllib.error.HTTPError as e:
        sys.exit(f"{method} failed: {e.code} {e.read().decode(errors='replace')}")
    except urllib.error.URLError as e:
        sys.exit(f"{method} failed: cannot reach the service ({e.reason})")


def request_json(method: str, url: str, **kw) -> dict:
    return json.loads(request(method, url, **kw))


def multipart(parts: list) -> tuple:
    """parts: (field, file_name, bytes). Returns (body, content type)."""
    boundary = secrets.token_hex(16)
    chunks = []
    for field, name, data in parts:
        head = f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"; filename="{name}"\r\nContent-Type: application/octet-stream\r\n\r\n'
        chunks += [head.encode(), data, b"\r\n"]
    chunks.append(f"--{boundary}--\r\n".encode())
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"
