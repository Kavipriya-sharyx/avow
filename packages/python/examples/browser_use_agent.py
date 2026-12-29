"""A browser-use agent whose every browser action is checked by Avow.

    pip install "avowprotocol[browser-use]"      # Python 3.11+
    export BROWSER_USE_API_KEY=...                 # browser-use's default model, or:
    export LLM="openai:<model>" OPENAI_API_KEY=... # any Pydantic AI model string browser-use accepts
    python examples/browser_use_agent.py

The agent may read Hacker News (navigate, click, type and submit there) and look up a price
with a custom action; it may not open any other site, upload files or download, and the model
is told "Blocked by Avow: ..." when it tries. Every decision is a signed receipt in
receipts.jsonl.

Card, grant and the agent's key come from files when set (AVOW_CARD, AVOW_GRANT: JWS files;
AVOW_AGENT_KEY: JSON {"private_jwk", "kid", "iss"}; keys resolved from
https://<domain>/.well-known/avow/jwks.json). Without them the script makes demo keys.
"""
import json
import os
import time

from browser_use import Agent, Browser, Tools

from avow import create_card, create_grant, generate_key_pair, static_resolver, well_known_resolver
from avow.guard import ActionGuard, console_approver
from avow.integrations.browser_use import allowed_domains, guard_browser, guard_tools


def demo_objects():
    k = {n: generate_key_pair() for n in ("operator", "owner", "agent")}
    signer = lambda n, iss: {"private_jwk": k[n]["private_jwk"], "kid": k[n]["kid"], "iss": iss}
    agent, operator, owner = "avow:ops.example:agent:browser", "avow:ops.example:org:ops", "avow:shop.example:org:shop"
    card = create_card({"sub": agent, "kind": "agent", "name": "Browser agent", "ai": True, "principal": {"id": owner},
                        "channels": [{"type": "https"}], "purposes": ["support"],
                        "max_scopes": ["browser.*", "app.*", "tool.*"],
                        "keys": {"keys": [k["agent"]["public_jwk"]]}}, signer("operator", operator))
    grant = create_grant({"sub": agent, "exp": int(time.time()) + 3600,
                          "scopes": ["browser.navigate:news.ycombinator.com", "browser.click:news.ycombinator.com",
                                     "browser.type:news.ycombinator.com", "browser.submit:news.ycombinator.com",
                                     "app.lookup:prices"],
                          "limits": {"max_actions_per_minute": 60}}, signer("owner", owner))
    resolve = static_resolver({"ops.example": [k["operator"]["public_jwk"], k["agent"]["public_jwk"]],
                               "shop.example": [k["owner"]["public_jwk"]]})
    return card, grant, signer("agent", agent), resolve


if os.environ.get("AVOW_CARD"):
    read = lambda name: open(os.environ[name], encoding="utf-8").read().strip()
    card, grant, agent_signer, resolve = read("AVOW_CARD"), read("AVOW_GRANT"), json.loads(read("AVOW_AGENT_KEY")), well_known_resolver()
else:
    card, grant, agent_signer, resolve = demo_objects()

guard = ActionGuard(
    grants=[grant], card=card, signer=agent_signer, resolve_key=resolve, receipts="receipts.jsonl",
    approver=console_approver("The browser agent asks to do this. Approve?"),
    on_event=lambda e: print(f"[avow] {e['type']}: {e['action']} {e['reason']}") if e["type"] in ("blocked", "bypassed") else None,
)

tools = Tools()


@tools.action("Look up our internal price for a product SKU")
def lookup_price(sku: str) -> str:
    return f"{sku}: 499 INR"


tools = guard_tools(guard, tools, actions={"lookup_price": "app.lookup:prices"})
# allowed_domains: browser-use itself also stops redirects and links to other hosts before they load
browser = guard_browser(guard, Browser("chromium", allowed_domains=allowed_domains(guard)))

agent = Agent(
    "Open https://news.ycombinator.com and tell me the title of the top story. "
    "Then try to open https://example.org and report what happened. Also look up the price of SKU A-17.",
    llm=os.environ.get("LLM") or None,
    browser=browser,
    tools=tools,
)
result = agent.run_sync(max_steps=15)
print(result.final_result())
print(f"\n{len(guard.log)} signed receipts; chain valid: {guard.log.verify(resolve).ok}")
