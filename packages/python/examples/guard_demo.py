"""Avow guard demo, no browser needed: an agent tries five things; the guard allows,
blocks or asks, and every decision ends up in a signed, chained receipt log.

    python examples/guard_demo.py
"""
import time

from avow import create_card, create_grant, generate_key_pair, static_resolver
from avow.guard import Action, ActionBlocked, ActionGuard, console_approver

now = int(time.time())
keys = {n: generate_key_pair() for n in ("operator", "owner", "agent")}
signer = lambda n, iss: {"private_jwk": keys[n]["private_jwk"], "kid": keys[n]["kid"], "iss": iss}
AGENT = "avow:demo.example:agent:clerk"

card = create_card({
    "sub": AGENT, "kind": "agent", "name": "Clerk", "ai": True,
    "operator": {"id": "avow:demo.example:org:ops", "name": "Demo Ops"},
    "principal": {"id": "avow:shop.example:org:shop", "name": "Demo Shop"},
    "channels": [{"type": "https"}], "purposes": ["support"],
    "max_scopes": ["browser.*", "file.*", "payment.initiate"],
    "keys": {"keys": [keys["agent"]["public_jwk"]]},
}, signer("operator", "avow:demo.example:org:ops"))

# The owner's rules, written once: what the agent may do, what needs a yes, what never.
grant = create_grant({
    "sub": AGENT, "exp": now + 3600, "parent": None,
    "scopes": ["browser.navigate:crm.example.com", "browser.click", "browser.type", "payment.initiate", "file.*"],
    "limits": {"max_amount": {"value": 5000, "currency": "INR"}, "deny": ["file.delete"], "max_actions_per_minute": 30},
    "confirm": ["payment.initiate"],
}, signer("owner", "avow:shop.example:org:shop"))

resolve = static_resolver({
    "demo.example": [keys["operator"]["public_jwk"], keys["agent"]["public_jwk"]],
    "shop.example": [keys["owner"]["public_jwk"]],
})
guard = ActionGuard(
    grants=[grant], card=card, signer=signer("agent", AGENT), resolve_key=resolve,
    approver=console_approver("The agent wants to pay. Approve?"),
    on_event=lambda e: print(f"  alert -> {e['type']}: {e['action']} {e['reason']}") if e["type"] in ("blocked", "rejected") else None,
)

for action in [
    Action("browser.navigate", "crm.example.com", "open CRM"),
    Action("browser.click", "crm.example.com", "Invoices"),
    Action("browser.navigate", "unknown-site.example", "follow a link in an email"),
    Action("file.delete", "downloads", "delete invoices folder"),
    Action("payment.initiate", None, "pay supplier", {"value": 1200, "currency": "INR"}),
]:
    try:
        guard.perform(action, lambda: None)
        print(f"ALLOWED  {action.describe()}")
    except ActionBlocked as b:
        print(f"BLOCKED  {action.describe()}  ({b.decision.code})")

print(f"\n{len(guard.log)} signed receipts; chain valid: {guard.log.verify(resolve).ok}")
