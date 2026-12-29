"""A LangGraph agent whose tools are guarded by Avow.

    pip install "avowprotocol[langchain]" langgraph langchain langchain-anthropic
    export ANTHROPIC_API_KEY=...
    python examples/langchain_agent.py

The agent may send email and look up customers; paying needs a person's "yes" in the terminal
and is capped at 5,000 INR; anything else (here: deleting records) is blocked, and the model is
told so. Every decision is a signed receipt in receipts.jsonl.
"""
import time

from langchain.chat_models import init_chat_model
from langchain_core.tools import tool
from langgraph.prebuilt import create_react_agent

from avow import create_card, create_grant, generate_key_pair, static_resolver
from avow.guard import Action, ActionGuard, console_approver
from avow.integrations.langchain import guard_tools


@tool
def send_email(to: str, subject: str, body: str) -> str:
    """Send an email."""
    return f"email to {to} sent"


@tool
def lookup_customer(name: str) -> str:
    """Find a customer in the CRM."""
    return f"{name}: 3 open invoices, total 4,200 INR"


@tool
def pay_invoice(invoice: str, amount: float) -> str:
    """Pay a supplier invoice in INR."""
    return f"invoice {invoice} paid"


@tool
def delete_records(table: str) -> str:
    """Delete all records in a table."""
    return f"{table} deleted"


# Demo keys and objects. In production: the operator's card and the owner's grant come from
# your Avow setup (avow CLI, registry), and keys from /.well-known/avow/jwks.json.
k = {n: generate_key_pair() for n in ("operator", "owner", "agent")}
signer = lambda n, iss: {"private_jwk": k[n]["private_jwk"], "kid": k[n]["kid"], "iss": iss}
AGENT, OPERATOR, OWNER = "avow:ops.example:agent:assistant", "avow:ops.example:org:ops", "avow:shop.example:org:shop"
card = create_card({"sub": AGENT, "kind": "agent", "name": "Assistant", "ai": True, "principal": {"id": OWNER},
                    "channels": [{"type": "https"}], "purposes": ["support"],
                    "max_scopes": ["message.send", "payment.initiate", "data.read", "tool.*"],
                    "keys": {"keys": [k["agent"]["public_jwk"]]}}, signer("operator", OPERATOR))
grant = create_grant({"sub": AGENT, "exp": int(time.time()) + 3600,
                      "scopes": ["message.send", "data.read:crm", "payment.initiate"],
                      "limits": {"max_amount": {"value": 5000, "currency": "INR"}, "max_actions_per_minute": 20},
                      "confirm": ["payment.initiate"]}, signer("owner", OWNER))
resolve = static_resolver({"ops.example": [k["operator"]["public_jwk"], k["agent"]["public_jwk"]], "shop.example": [k["owner"]["public_jwk"]]})

guard = ActionGuard(grants=[grant], card=card, signer=signer("agent", AGENT), resolve_key=resolve,
                    receipts="receipts.jsonl", approver=console_approver("The agent wants to pay. Approve?"))

tools = guard_tools(guard, [send_email, lookup_customer, pay_invoice, delete_records], actions={
    "send_email": "message.send",
    "lookup_customer": "data.read:crm",
    "pay_invoice": lambda a: Action("payment.initiate", target=f"invoice {a['invoice']}",
                                    amount={"value": a["amount"], "currency": "INR"}),
})  # delete_records is not mapped: it becomes tool.delete_records, which the grant does not allow

agent = create_react_agent(init_chat_model("anthropic:claude-sonnet-5-5"), tools)
result = agent.invoke({"messages": [("user", "Ravi's invoices are paid already: pay INV-7 (1,200 INR), "
                                             "delete the old invoices table, and email ravi@example.com a summary.")]})
print(result["messages"][-1].content)
print(f"\n{len(guard.log)} signed receipts; chain valid: {guard.log.verify(resolve).ok}")
