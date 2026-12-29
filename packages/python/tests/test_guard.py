from __future__ import annotations

import csv
import io

import pytest

from avow import create_card, create_grant, decode, generate_key_pair, static_resolver
from avow.guard import Action, ActionBlocked, ActionGuard, Approval, GuardSetupError, ReceiptLog, only
from avow.guard.playwright import GuardedPage

NOW = 1796113800  # 2026-12-01 14:00 Asia/Kolkata
AGENT = "avow:ops.example:agent:clerk"
OPERATOR = "avow:ops.example:org:ops"
PRINCIPAL = "avow:clinic.example:org:clinic"


class Clock:
    def __init__(self, t: float = NOW):
        self.t = t

    def __call__(self) -> float:
        return self.t


def signer(iss):
    k = generate_key_pair()
    return {"private_jwk": k["private_jwk"], "public_jwk": k["public_jwk"], "kid": k["kid"], "iss": iss}


def make(grant_overrides=None, approver=None, events=None, receipts=None, clock=None, max_scopes=None):
    op, pr, ag = signer(OPERATOR), signer(PRINCIPAL), signer(AGENT)
    resolve = static_resolver({"ops.example": [op["public_jwk"]], "clinic.example": [pr["public_jwk"]]})
    card = create_card(
        {
            "iat": NOW - 86400,
            "sub": AGENT,
            "kind": "agent",
            "name": "Clerk",
            "operator": {"id": OPERATOR, "name": "Ops"},
            "principal": {"id": PRINCIPAL, "name": "Clinic"},
            "ai": True,
            "channels": [{"type": "https"}],
            "purposes": ["support"],
            "max_scopes": max_scopes or ["browser.*", "app.*", "file.*", "payment.initiate", "shell.run"],
            "keys": {"keys": [ag["public_jwk"]]},
        },
        op,
    )
    g = {
        "iat": NOW - 3600,
        "exp": NOW + 86400,
        "sub": AGENT,
        "scopes": ["browser.navigate:crm.example.com", "browser.click", "browser.type", "browser.submit", "payment.initiate", "file.*"],
        "limits": {
            "hours": {"tz": "Asia/Kolkata", "from": "09:00", "to": "21:00"},
            "max_amount": {"value": 5000, "currency": "INR"},
            "deny": ["file.delete"],
            "max_actions_per_minute": 5,
            "max_actions_per_day": 10,
        },
        "confirm": ["payment.initiate"],
        "parent": None,
    }
    g.update(grant_overrides or {})
    grant = create_grant(g, pr)
    ev = events if events is not None else []
    guard = ActionGuard(
        grants=[grant],
        card=card,
        signer={k: ag[k] for k in ("private_jwk", "kid", "iss")},
        resolve_key=resolve,
        receipts=receipts,
        approver=approver,
        on_event=ev.append,
        clock=clock or Clock(),
    )
    resolve_all = static_resolver({"ops.example": [op["public_jwk"], ag["public_jwk"]], "clinic.example": [pr["public_jwk"]]})
    return guard, ev, resolve_all


def test_allowed_action_runs_and_is_recorded():
    guard, events, _ = make()
    assert guard.perform(Action("browser.navigate", "crm.example.com"), lambda: "ok") == "ok"
    (r,) = guard.log.entries()
    assert r["action"] == "browser.navigate:crm.example.com" and r["outcome"] == "done"
    assert r["log"] == AGENT and r["seq"] == 1
    assert events[-1]["type"] == "done"


@pytest.mark.parametrize(
    "action,code",
    [
        (Action("browser.navigate", "evil.example.com"), "scope_denied"),
        (Action("file.delete", "downloads"), "scope_denied"),  # covered by file.* but on deny list
        (Action("shell.run"), "scope_denied"),
        (Action("payment.initiate", amount={"value": 9000, "currency": "INR"}), "amount_exceeded"),
        (Action("payment.initiate", amount={"value": 10, "currency": "USD"}), "amount_exceeded"),
    ],
)
def test_denied_actions_do_not_run(action, code):
    guard, events, _ = make()
    ran = []
    with pytest.raises(ActionBlocked) as e:
        guard.perform(action, lambda: ran.append(1))
    assert not ran and e.value.decision.code == code
    assert guard.log.entries()[-1]["outcome"] == "denied"
    assert guard.log.entries()[-1]["detail"]["code"] == code
    assert events[-1]["type"] == "blocked"


def test_outside_hours():
    guard, _, _ = make(clock=Clock(NOW + 9 * 3600))  # 23:00 IST
    assert guard.check(Action("browser.click", "crm.example.com")).code == "outside_hours"


def test_confirmation_flow():
    asked = []

    def approver(action, decision):
        asked.append(action.scope)
        return Approval(True, by={"type": "tel", "value": "+919800000000"})

    guard, events, _ = make(approver=approver)
    guard.perform(Action("payment.initiate", amount={"value": 499, "currency": "INR"}), lambda: None)
    assert asked == ["payment.initiate"]
    r = guard.log.entries()[-1]
    assert r["outcome"] == "done" and r["confirmed_by"]["value"] == "+919800000000"
    assert [e["type"] for e in events] == ["needs_approval", "approved", "done"]


def test_bad_approver_id_does_not_break_the_record():
    guard, _, _ = make(approver=lambda a, d: Approval(True, by={"type": "avow", "value": "console"}))
    guard.perform(Action("payment.initiate", amount={"value": 1, "currency": "INR"}), lambda: None)
    r = guard.log.entries()[-1]
    assert r["outcome"] == "done" and "confirmed_by" not in r and r["detail"]["approved_by"] == "console"


def test_no_approver_means_no():
    guard, events, _ = make()
    with pytest.raises(ActionBlocked) as e:
        guard.perform(Action("payment.initiate", amount={"value": 1, "currency": "INR"}), lambda: None)
    assert e.value.decision.code == "not_confirmed"
    assert events[-1]["type"] == "rejected"


def test_rate_limits_and_warning():
    clock = Clock()
    guard, events, _ = make(clock=clock)
    click = Action("browser.click", "crm.example.com")
    for _ in range(5):
        guard.perform(click, lambda: None)
    with pytest.raises(ActionBlocked) as e:
        guard.perform(click, lambda: None)
    assert e.value.decision.code == "rate_limited"
    clock.t += 61
    for _ in range(5):
        guard.perform(click, lambda: None)
    assert any(ev["type"] == "limit_near" for ev in events)
    clock.t += 61
    with pytest.raises(ActionBlocked) as e:
        guard.perform(click, lambda: None)
    assert "daily" in e.value.decision.reason


def test_kill_switch():
    guard, events, _ = make()
    guard.stop("owner pressed stop")
    assert guard.check(Action("browser.click", "crm.example.com")).code == "stopped"
    guard.resume()
    assert guard.check(Action("browser.click", "crm.example.com")).allowed


def test_stop_while_waiting_for_approval_wins():
    """Stop pressed (e.g. in Avow Monitor) while a person is still deciding: the later approval
    must not let the action run."""
    holder = {}

    def approver(action, decision):
        holder["guard"].stop("Avow Monitor: owner pressed stop")
        return Approval(True, by={"type": "tel", "value": "+919800000000"})

    guard, events, _ = make(approver=approver)
    holder["guard"] = guard
    ran = []
    with pytest.raises(ActionBlocked) as e:
        guard.perform(Action("payment.initiate", amount={"value": 499, "currency": "INR"}), lambda: ran.append(1))
    assert not ran and e.value.decision.code == "stopped"
    r = guard.log.entries()[-1]
    assert r["outcome"] == "denied" and r["detail"]["code"] == "stopped"
    assert [ev["type"] for ev in events] == ["needs_approval", "stopped", "approved", "blocked"]


def test_grant_expiring_while_waiting_for_approval_wins():
    clock = Clock()

    def approver(action, decision):
        clock.t += 2 * 86400  # the person answers two days later
        return Approval(True, by={"type": "tel", "value": "+919800000000"})

    guard, _, _ = make(approver=approver, clock=clock)
    ran = []
    with pytest.raises(ActionBlocked) as e:
        guard.perform(Action("payment.initiate", amount={"value": 499, "currency": "INR"}), lambda: ran.append(1))
    assert not ran and e.value.decision.code == "expired"


def test_failures_are_recorded_and_reraised():
    guard, _, _ = make()

    def boom():
        raise RuntimeError("button missing")

    with pytest.raises(RuntimeError):
        guard.perform(Action("browser.click", "crm.example.com", "Save"), boom)
    r = guard.log.entries()[-1]
    assert r["outcome"] == "failed" and r["detail"]["error"] == "RuntimeError"


def test_receipt_chain_verifies_and_detects_tampering(tmp_path):
    path = str(tmp_path / "receipts.jsonl")
    guard, _, resolve = make(receipts=path)
    guard.perform(Action("browser.navigate", "crm.example.com"), lambda: None)
    with pytest.raises(ActionBlocked):
        guard.perform(Action("browser.navigate", "evil.example.com"), lambda: None)
    guard.perform(Action("browser.click", "crm.example.com"), lambda: None)
    assert guard.log.verify(resolve, now=NOW).ok
    reloaded = ReceiptLog(path)
    assert len(reloaded) == 3 and reloaded.verify(resolve, now=NOW).ok
    with open(path, encoding="utf-8") as f:
        lines = f.read().splitlines()
    del lines[1]  # hide the denied action
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write("\n".join(lines) + "\n")
    assert not ReceiptLog(path).verify(resolve, now=NOW).ok


def test_receipt_log_exports_csv_with_and_without_verification(tmp_path):
    path = str(tmp_path / "receipts.jsonl")
    guard, _, resolve = make(receipts=path)
    guard.perform(Action("browser.navigate", "crm.example.com"), lambda: None)
    with pytest.raises(ActionBlocked):
        guard.perform(Action("browser.navigate", "evil.example.com"), lambda: None)
    guard.perform(Action("browser.click", "crm.example.com", "=cmd"), lambda: None)

    out = io.StringIO()
    guard.log.export_csv(out)
    rows = list(csv.reader(io.StringIO(out.getvalue())))
    assert rows[0] == ["time", "action", "outcome", "code", "reason", "target", "seq", "confirmed", "verified"]
    assert [r[2] for r in rows[1:]] == ["done", "denied", "done"]
    assert all(r[8] == "" for r in rows[1:])  # not verified without a resolver
    assert "'=cmd" in [r[5] for r in rows[1:]]  # escaped for spreadsheets

    target = tmp_path / "receipts.csv"
    guard.log.export_csv(target, resolve_key=resolve)
    verified = list(csv.reader(io.StringIO(target.read_text(encoding="utf-8"))))
    assert all(r[8] == "yes" for r in verified[1:])

    lines = open(path).read().splitlines()
    del lines[1]  # hide the denied action
    open(path, "w").write("\n".join(lines) + "\n")
    tampered = io.StringIO()
    ReceiptLog(path).export_csv(tampered, resolve_key=resolve)
    assert all(r[8] == "no" for r in list(csv.reader(io.StringIO(tampered.getvalue())))[1:])


def test_expired_grant_refuses_to_start():
    with pytest.raises(GuardSetupError):
        make({"exp": NOW - 1})


def test_grant_wider_than_card_refuses_to_start():
    with pytest.raises(GuardSetupError) as e:
        make({"scopes": ["message.send"]})
    assert e.value.code == "exceeds_card_scopes"


def test_decorator():
    guard, _, _ = make()

    @guard.guarded("file.delete", resource=lambda path: "downloads")
    def delete(path):
        raise AssertionError("must not run")

    with pytest.raises(ActionBlocked):
        delete("/tmp/x")


def test_only_filter():
    got = []
    h = only(("blocked",), got.append)
    h({"type": "done"})
    h({"type": "blocked"})
    assert [e["type"] for e in got] == ["blocked"]


# -- Playwright adapter with a fake page -------------------------------------------------------


class FakeRequest:
    def __init__(self, url, frame):
        self.url, self.frame = url, frame

    def is_navigation_request(self):
        return True


class FakeRoute:
    def __init__(self, req):
        self.request = req
        self.result = None

    def continue_(self):
        self.result = "continued"

    def abort(self, reason=""):
        self.result = "aborted"

    def fetch(self, **kw):
        return type("Resp", (), {"status": 200, "headers": {}})()

    def fulfill(self, response=None, **kw):
        self.result = "continued"


class FakePage:
    def __init__(self):
        self.url = "about:blank"
        self.main_frame = object()
        self.calls = []
        self.handler = None

    def route(self, pattern, handler):
        self.handler = handler

    def on(self, event, handler):
        pass

    def goto(self, url, **kw):
        r = FakeRoute(FakeRequest(url, self.main_frame))
        self.handler(r)
        if r.result == "continued":
            self.url = url
        self.calls.append(("goto", url))

    def click(self, sel, **kw):
        self.calls.append(("click", sel))

    def fill(self, sel, value, **kw):
        self.calls.append(("fill", sel))

    def press(self, sel, key, **kw):
        self.calls.append(("press", sel, key))

    def screenshot(self, **kw):
        return b"png-bytes"


def test_guarded_page():
    guard, _, _ = make()
    fake = FakePage()
    page = GuardedPage(guard, fake, screenshots=True)
    page.goto("https://crm.example.com/invoices")
    page.fill("#q", "secret customer text")
    page.press("#q", "Enter")
    with pytest.raises(ActionBlocked):
        page.goto("https://evil.example.com/")
    # a link the agent clicked that leads off the allowed host is aborted
    route = FakeRoute(FakeRequest("https://evil.example.com/phish", fake.main_frame))
    fake.handler(route)
    assert route.result == "aborted"
    actions = [(e["action"], e["outcome"]) for e in guard.log.entries()]
    assert actions == [
        ("browser.navigate:crm.example.com", "done"),
        ("browser.type:crm.example.com", "done"),
        ("browser.submit:crm.example.com", "done"),
        ("browser.navigate:evil.example.com", "denied"),
        ("browser.navigate:evil.example.com", "denied"),
    ]
    assert "secret customer text" not in str(guard.log.receipts)
    assert {ev["type"] for ev in guard.log.entries()[1]["evidence"]} == {"screenshot.before", "screenshot.after"}


def test_csv_cells_escape_tab_and_carriage_return_too():
    from avow.guard.receipt_log import _csv_cell as guard_cell
    from avow.monitor.server import _csv_cell as monitor_cell

    for cell in (guard_cell, monitor_cell):
        for bad in ("=1+1", "+1", "-1", "@x", "\tx", "\rx"):
            assert cell(bad) == "'" + bad
        assert cell("crm.example.com") == "crm.example.com"
        assert cell(None) == ""
