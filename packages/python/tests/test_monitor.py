"""Avow Monitor end to end: a real HTTP server, guards connected with MonitorLink."""
from __future__ import annotations

import csv
import io
import json
import threading
import urllib.error
import urllib.request

import pytest

from avow import create_card, create_receipt, decode, generate_key_pair
from avow.guard import Action, ActionBlocked, MonitorLink
from avow.monitor import Mailer, Monitor, MonitorServer, MonitorStore
from avow.monitor.mailer import compose
from test_guard import NOW, make

ADMIN = "admin-token-0123456789"
INGEST = "ingest-token-0123456789"


class Clock:
    def __init__(self, t=NOW):
        self.t = t

    def __call__(self):
        return self.t


@pytest.fixture
def world(tmp_path):
    guard, events, resolve = make({"limits": {"max_actions_per_minute": 100}})
    store = MonitorStore(str(tmp_path / "m.db"))
    clock = Clock(NOW + 5)
    monitor = Monitor(store, resolve, clock=clock)
    server = MonitorServer(monitor, admin_token=ADMIN, ingest_token=INGEST)
    httpd = server.serve("127.0.0.1", 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    link = MonitorLink(guard, base, INGEST)
    yield {"guard": guard, "events": events, "monitor": monitor, "store": store, "base": base, "link": link, "resolve": resolve, "clock": clock}
    httpd.shutdown()


def call(base, path, body=None, cookie=None, headers=None, method=None):
    h = {"Content-Type": "application/json", **(headers or {})}
    if cookie:
        h["Cookie"] = cookie
    req = urllib.request.Request(base + path, data=None if body is None else json.dumps(body).encode(), headers=h, method=method or ("POST" if body is not None else "GET"))
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read() or b"{}"), r.headers
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}"), e.headers


def call_text(base, path, cookie=None):
    req = urllib.request.Request(base + path, headers={"Cookie": cookie} if cookie else {})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.read().decode("utf-8"), r.headers
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8"), e.headers


def login(base):
    status, _, headers = call(base, "/login", {"token": ADMIN})
    assert status == 200
    return headers["Set-Cookie"].split(";")[0]


def test_receipts_and_alerts_reach_the_dashboard(world):
    g, link, base = world["guard"], world["link"], world["base"]
    g.perform(Action("browser.navigate", "crm.example.com"), lambda: None)
    with pytest.raises(ActionBlocked):
        g.perform(Action("browser.navigate", "evil.example.com"), lambda: None)
    g.perform(Action("browser.click", "crm.example.com", "Save"), lambda: None)
    assert link.sync_once() and link.last_error is None

    c = login(base)
    status, d, _ = call(base, "/api/v1/overview", cookie=c)
    assert status == 200
    (a,) = d["agents"]
    assert (a["id"], a["done"], a["denied"], a["head_seq"], a["chain_ok"]) == ("avow:ops.example:agent:clerk", 2, 1, 3, 1)
    assert d["today"]["denied"] == 1
    assert [e["type"] for e in d["alerts"]] == ["blocked"]
    assert d["alerts"][0]["action"] == "browser.navigate:evil.example.com"

    _, r, _ = call(base, "/api/v1/receipts?outcome=denied", cookie=c)
    assert [x["action"] for x in r["receipts"]] == ["browser.navigate:evil.example.com"]

    # more actions later: only the new receipts are sent, and the chain continues
    g.perform(Action("browser.type", "crm.example.com"), lambda: None)
    assert link.sync_once()
    assert world["store"].agent("avow:ops.example:agent:clerk")["head_seq"] == 4
    _, chk, _ = call(base, "/api/v1/agents/recheck", {"agent": "avow:ops.example:agent:clerk"}, cookie=c, headers={"X-Avow": "1"})
    assert chk["ok"] and chk["receipts"] == 4


def test_stop_and_resume_from_the_dashboard(world):
    g, link, base = world["guard"], world["link"], world["base"]
    agent = "avow:ops.example:agent:clerk"
    link.sync_once()
    c = login(base)
    assert call(base, "/api/v1/agents/stop", {"agent": agent, "reason": "checking invoices"}, cookie=c, headers={"X-Avow": "1"})[0] == 200
    link.sync_once()
    assert g.stopped
    with pytest.raises(ActionBlocked) as e:
        g.perform(Action("browser.click", "crm.example.com"), lambda: None)
    assert e.value.decision.code == "stopped" and "checking invoices" in e.value.decision.reason
    link.sync_once()
    _, d, _ = call(base, "/api/v1/overview", cookie=c)
    assert d["agents"][0]["guard_stopped"] == 1 and d["agents"][0]["stop_reason"] == "checking invoices"
    assert "stopped" in [x["type"] for x in d["alerts"]]

    call(base, "/api/v1/agents/resume", {"agent": agent}, cookie=c, headers={"X-Avow": "1"})
    link.sync_once()
    assert not g.stopped
    g.perform(Action("browser.click", "crm.example.com"), lambda: None)


def test_a_local_stop_is_not_undone_by_the_monitor(world):
    g, link = world["guard"], world["link"]
    g.stop("owner pressed stop on the laptop")
    link.sync_once()
    assert g.stopped


def test_missing_or_changed_receipts_are_refused_and_alerted_once(world):
    g, link, store, monitor = world["guard"], world["link"], world["store"], world["monitor"]
    agent = "avow:ops.example:agent:clerk"
    for _ in range(3):
        g.perform(Action("browser.click", "crm.example.com"), lambda: None)
    link.sync_once()
    assert store.agent(agent)["head_seq"] == 3
    for _ in range(2):
        g.perform(Action("browser.click", "crm.example.com"), lambda: None)
    r4, r5 = g.log.receipts[3], g.log.receipts[4]
    body = {"card": g.card_jws, "receipts": [r5]}  # receipt 4 hidden
    for _ in range(3):  # retries do not repeat the alert
        with pytest.raises(Exception) as e:
            monitor.sync(body)
        assert e.value.code == "seq_gap"
    assert [x["type"] for x in store.events()].count("chain_broken") == 1
    assert store.agent(agent)["chain_ok"] == 0

    # a receipt the monitor already has, changed: refused
    signer = {k: v for k, v in g._signer.items()}
    forged = create_receipt({"action": "browser.click:crm.example.com", "outcome": "done", "log": agent, "seq": 2,
                             "prev": decode(g.log.receipts[1])["payload"]["prev"]}, signer)
    with pytest.raises(Exception) as e:
        monitor.sync({"card": g.card_jws, "receipts": [forged]})
    assert e.value.code == "receipt_changed"
    assert store.agent(agent)["head_seq"] == 3  # nothing stored


def test_receipts_from_another_log_or_unknown_signer_are_refused(world):
    g, monitor = world["guard"], world["monitor"]
    k = generate_key_pair()
    rogue = {"private_jwk": k["private_jwk"], "kid": k["kid"], "iss": "avow:ops.example:agent:clerk"}
    r = create_receipt({"action": "browser.click", "outcome": "done", "log": "avow:ops.example:agent:clerk", "seq": 1}, rogue)
    with pytest.raises(Exception) as e:
        monitor.sync({"card": g.card_jws, "receipts": [r]})
    assert e.value.code in ("unknown_key", "bad_signature")
    fake_card = create_card({"sub": "avow:ops.example:agent:x", "kind": "agent", "name": "X", "ai": True, "principal": {"id": "avow:x.example:org:x"},
                             "channels": [{"type": "https"}], "purposes": ["support"], "max_scopes": ["browser.*"], "keys": {"keys": [k["public_jwk"]]}},
                            {"private_jwk": k["private_jwk"], "kid": k["kid"], "iss": "avow:ops.example:org:ops"})
    with pytest.raises(Exception) as e:
        monitor.sync({"card": fake_card})
    assert e.value.status == 401


def test_auth(world):
    base = world["base"]
    assert call(base, "/api/v1/sync", {"card": "x"})[0] == 401
    assert call(base, "/api/v1/sync", {"card": "x"}, headers={"Authorization": f"Bearer {ADMIN}"})[0] == 401
    assert call(base, "/api/v1/overview")[0] == 401
    c = login(base)
    assert call(base, "/api/v1/agents/stop", {"agent": "x"}, cookie=c)[0] == 403  # no X-Avow header
    assert call(base, "/logout", {}, cookie=c)[0] == 200
    assert call(base, "/api/v1/overview", cookie=c)[0] == 401
    for _ in range(5):
        assert call(base, "/login", {"token": "wrong"})[0] == 401
    assert call(base, "/login", {"token": ADMIN})[0] == 429
    status, _, h = call(base, "/health")
    assert status == 200
    with urllib.request.urlopen(base + "/") as r:
        page = r.read().decode()
        assert "Admin token" in page and "frame-ancestors 'none'" in r.headers["Content-Security-Policy"]


def test_tokens_must_be_long_and_different(world):
    with pytest.raises(ValueError):
        MonitorServer(world["monitor"], admin_token="short", ingest_token=INGEST)
    with pytest.raises(ValueError):
        MonitorServer(world["monitor"], admin_token=INGEST, ingest_token=INGEST)


def test_offline_monitor_keeps_receipts_for_later(world):
    g = world["guard"]
    link = MonitorLink(g, "http://127.0.0.1:9", INGEST, timeout=1)
    g.perform(Action("browser.click", "crm.example.com"), lambda: None)
    assert not link.sync_once() and link.last_error
    good = MonitorLink(g, world["base"], INGEST)
    assert good.sync_once()
    assert world["store"].agent("avow:ops.example:agent:clerk")["head_seq"] == 1


def test_mailer_batches_and_sends_urgent_at_once(world):
    g, link, store = world["guard"], world["link"], world["store"]
    sent = []
    clock = Clock(1000)
    m = Mailer(store, host="smtp.example", port=587, sender="monitor@example.com", to=["owner@example.com"], send=sent.append, clock=clock, quiet_seconds=300, dashboard_url="https://monitor.example")
    with pytest.raises(ActionBlocked):
        g.perform(Action("shell.run"), lambda: None)
    link.sync_once()
    assert m.tick() == 1 and len(sent) == 1
    assert "Blocked" in sent[0]["Subject"] and "shell.run" in sent[0].get_content() and "https://monitor.example" in sent[0].get_content()
    assert m.tick() == 0  # nothing new
    with pytest.raises(ActionBlocked):
        g.perform(Action("shell.run"), lambda: None)
    link.sync_once()
    clock.t += 10
    assert m.tick() == 0  # not urgent, inside the quiet period
    g.stop("panic")  # urgent
    link.sync_once()
    assert m.tick() == 2 and len(sent) == 2
    assert "urgent" in sent[1]["Subject"]


def test_mailer_keeps_alerts_when_sending_fails(world):
    g, link, store = world["guard"], world["link"], world["store"]

    def boom(msg):
        raise OSError("smtp down")

    m = Mailer(store, host="smtp.example", port=587, sender="a@example.com", to=["b@example.com"], send=boom)
    with pytest.raises(ActionBlocked):
        g.perform(Action("shell.run"), lambda: None)
    link.sync_once()
    assert m.tick() == 0 and "smtp down" in m.last_error
    assert len(store.unemailed(["blocked"])) == 1


def test_compose_single():
    msg = compose([{"type": "bypassed", "agent": "a", "agent_name": "Clerk", "at": NOW, "action": "browser.navigate:x", "target": "http://x/", "reason": "r"}])
    assert msg["Subject"].startswith("[Avow] Went around the guard: Clerk")


def test_receipts_csv_export_is_filtered_and_escaped(world):
    g, link, base = world["guard"], world["link"], world["base"]
    g.perform(Action("browser.navigate", "crm.example.com"), lambda: None)
    with pytest.raises(ActionBlocked):
        g.perform(Action("browser.navigate", "evil.example.com"), lambda: None)
    g.perform(Action("browser.click", "crm.example.com", "=cmd|calc"), lambda: None)
    assert link.sync_once() and link.last_error is None

    assert call_text(base, "/api/v1/receipts.csv")[0] == 401

    c = login(base)
    status, body, headers = call_text(base, "/api/v1/receipts.csv", cookie=c)
    assert status == 200
    assert headers["Content-Type"].startswith("text/csv")
    assert "attachment" in headers["Content-Disposition"]
    rows = list(csv.reader(io.StringIO(body)))
    assert rows[0] == ["time", "agent", "action", "result", "code", "reason", "target", "seq"]
    assert len(rows) == 4
    # A cell that starts with "=" is prefixed so Excel and Sheets read it as text.
    assert "'=cmd|calc" in [r[6] for r in rows[1:]]

    _, denied, _ = call_text(base, "/api/v1/receipts.csv?outcome=denied", cookie=c)
    assert [r[3] for r in list(csv.reader(io.StringIO(denied)))[1:]] == ["denied"]

    for window in ("from=9999999999", "to=1"):
        _, empty, _ = call_text(base, f"/api/v1/receipts.csv?{window}", cookie=c)
        assert len(list(csv.reader(io.StringIO(empty)))) == 1


def test_receipts_csv_export_is_capped(world, monkeypatch):
    import avow.monitor.server as server_mod

    g, link, base = world["guard"], world["link"], world["base"]
    for _ in range(3):
        g.perform(Action("browser.navigate", "crm.example.com"), lambda: None)
    assert link.sync_once() and link.last_error is None
    c = login(base)

    monkeypatch.setattr(server_mod, "CSV_MAX_ROWS", 2)
    _, body, headers = call_text(base, "/api/v1/receipts.csv", cookie=c)
    assert len(list(csv.reader(io.StringIO(body)))) == 1 + 2
    assert "newest 2 rows" in headers["X-Avow-Truncated"]

    monkeypatch.setattr(server_mod, "CSV_MAX_ROWS", 3)
    _, body, headers = call_text(base, "/api/v1/receipts.csv", cookie=c)
    assert len(list(csv.reader(io.StringIO(body)))) == 1 + 3
    assert headers.get("X-Avow-Truncated") is None
