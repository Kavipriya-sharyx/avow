"""Avow Monitor demo: starts a monitor and two guarded agents on this computer.

    python examples/monitor_demo.py
    then open http://127.0.0.1:8790 and sign in with the admin token it prints.

Press Stop on an agent in the dashboard: within a few seconds its next actions are blocked.
"""
import random
import secrets
import threading
import time

from avow import create_card, create_grant, generate_key_pair, static_resolver
from avow.guard import Action, ActionBlocked, ActionGuard, Approval, MonitorLink
from avow.monitor import Monitor, MonitorServer, MonitorStore

admin, ingest = secrets.token_urlsafe(18), secrets.token_urlsafe(18)
now = int(time.time())
op = generate_key_pair()
OP = "avow:demo.example:org:ops"
owner = generate_key_pair()
OWNER = "avow:shop.example:org:shop"
trusted = {"demo.example": [op["public_jwk"]], "shop.example": [owner["public_jwk"]]}
resolve = static_resolver(trusted)

monitor = Monitor(MonitorStore("avow-monitor-demo.db"), resolve)
httpd = MonitorServer(monitor, admin_token=admin, ingest_token=ingest).serve("127.0.0.1", 8790)
threading.Thread(target=httpd.serve_forever, daemon=True).start()
print(f"Avow Monitor: http://127.0.0.1:8790   admin token: {admin}")


def agent(name, scopes, deny, confirm):
    k = generate_key_pair()
    sub = f"avow:demo.example:agent:{name.lower()}"
    card = create_card({"sub": sub, "kind": "agent", "name": name, "ai": True, "principal": {"id": OWNER},
                        "channels": [{"type": "https"}], "purposes": ["support"],
                        "max_scopes": ["browser.*", "file.*", "payment.initiate", "app.*"], "keys": {"keys": [k["public_jwk"]]}},
                       {"private_jwk": op["private_jwk"], "kid": op["kid"], "iss": OP})
    grant = create_grant({"sub": sub, "exp": now + 86400, "scopes": scopes,
                          "limits": {"deny": deny, "max_amount": {"value": 5000, "currency": "INR"}, "max_actions_per_minute": 40},
                          "confirm": confirm}, {"private_jwk": owner["private_jwk"], "kid": owner["kid"], "iss": OWNER})
    g = ActionGuard(grants=[grant], card=card, signer={"private_jwk": k["private_jwk"], "kid": k["kid"], "iss": sub},
                    resolve_key=static_resolver({**trusted, "demo.example": [op["public_jwk"], k["public_jwk"]]}),
                    approver=lambda a, d: Approval(random.random() < 0.6, by={"type": "avow", "value": OWNER}))
    MonitorLink(g, "http://127.0.0.1:8790", ingest, interval=3).start()
    return g


clerk = agent("Clerk", ["browser.navigate:crm.example.com", "browser.click", "browser.type", "payment.initiate"], ["file.delete"], ["payment.initiate"])
filer = agent("Filer", ["file.*", "app.open:com.microsoft.Excel", "app.input"], ["file.delete:finance"], [])
plan = {
    clerk: [Action("browser.navigate", "crm.example.com", "open CRM"), Action("browser.click", "crm.example.com", "Invoices"),
            Action("browser.type", "crm.example.com", "search box"), Action("browser.navigate", "free-gift.example", "link in an email"),
            Action("payment.initiate", None, "pay supplier", {"value": 1200, "currency": "INR"}),
            Action("payment.initiate", None, "pay supplier", {"value": 9000, "currency": "INR"})],
    filer: [Action("app.open", "com.microsoft.Excel", "open Excel"), Action("file.read", "reports", "read sales.xlsx"),
            Action("file.write", "reports", "save summary"), Action("file.delete", "finance", "delete ledger"), Action("app.input", "com.microsoft.Excel", "type totals")],
}
while True:
    g = random.choice(list(plan))
    try:
        g.perform(random.choice(plan[g]), lambda: None)
    except ActionBlocked:
        pass
    time.sleep(random.uniform(0.5, 2.5))
