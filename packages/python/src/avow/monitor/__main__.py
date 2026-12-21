"""Run Avow Monitor.

    AVOW_MONITOR_ADMIN_TOKEN=...  AVOW_MONITOR_INGEST_TOKEN=...  avow-monitor --trust trust.json

Settings (environment):
  AVOW_MONITOR_ADMIN_TOKEN    password for the dashboard (16+ characters)          required
  AVOW_MONITOR_INGEST_TOKEN   key the guards use to send records (16+ characters)   required
  AVOW_MONITOR_SMTP_HOST / _PORT / _USER / _PASSWORD / _FROM / _TO (comma-separated)
  AVOW_MONITOR_SMTP_SECURITY  starttls (default), ssl or none
  AVOW_MONITOR_URL            the dashboard's address, put in alert emails
"""
from __future__ import annotations

import argparse
import json
import os
import sys

from .. import chain_resolvers, static_resolver, well_known_resolver
from .core import Monitor
from .mailer import Mailer
from .server import MonitorServer
from .store import MonitorStore


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="avow-monitor", description="Self-hosted dashboard for agents protected by avow.guard.")
    ap.add_argument("--db", default="avow-monitor.db", help="SQLite file (default: avow-monitor.db)")
    ap.add_argument("--host", default="127.0.0.1", help="address to listen on (default 127.0.0.1; put HTTPS in front to expose it)")
    ap.add_argument("--port", type=int, default=8790)
    ap.add_argument("--trust", help='JSON file of operator keys: {"ops.example": [jwk, ...]} or {"ops.example": {"keys": [...]}}')
    ap.add_argument("--well-known", action="store_true", help="also fetch operator keys from https://<domain>/.well-known/avow/jwks.json")
    ap.add_argument("--secure-cookies", action="store_true", help="mark the sign-in cookie Secure (use behind HTTPS)")
    a = ap.parse_args(argv)

    admin = os.environ.get("AVOW_MONITOR_ADMIN_TOKEN", "")
    ingest = os.environ.get("AVOW_MONITOR_INGEST_TOKEN", "")
    if len(admin) < 16 or len(ingest) < 16:
        print("Set AVOW_MONITOR_ADMIN_TOKEN and AVOW_MONITOR_INGEST_TOKEN (16+ characters each, different).", file=sys.stderr)
        return 2

    resolvers = []
    if a.trust:
        with open(a.trust, "r", encoding="utf-8") as f:
            resolvers.append(static_resolver(json.load(f)))
    if a.well_known or not a.trust:
        resolvers.append(well_known_resolver())
    resolve = chain_resolvers(*resolvers) if len(resolvers) > 1 else resolvers[0]

    store = MonitorStore(a.db)
    monitor = Monitor(store, resolve)
    mailer = None
    env = os.environ.get
    if env("AVOW_MONITOR_SMTP_HOST") and env("AVOW_MONITOR_SMTP_TO"):
        mailer = Mailer(
            store,
            host=env("AVOW_MONITOR_SMTP_HOST", ""),
            port=int(env("AVOW_MONITOR_SMTP_PORT", "587")),
            sender=env("AVOW_MONITOR_SMTP_FROM") or env("AVOW_MONITOR_SMTP_USER") or "avow-monitor@localhost",
            to=[x.strip() for x in env("AVOW_MONITOR_SMTP_TO", "").split(",") if x.strip()],
            username=env("AVOW_MONITOR_SMTP_USER"),
            password=env("AVOW_MONITOR_SMTP_PASSWORD"),
            security=env("AVOW_MONITOR_SMTP_SECURITY", "starttls"),
            dashboard_url=env("AVOW_MONITOR_URL"),
        )
        mailer.start()
    server = MonitorServer(monitor, admin_token=admin, ingest_token=ingest, secure_cookies=a.secure_cookies, mailer=mailer)
    httpd = server.serve(a.host, a.port)
    print(f"Avow Monitor on http://{a.host}:{a.port}  (email alerts {'on' if mailer else 'off'})", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
