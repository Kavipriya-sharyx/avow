from __future__ import annotations

import asyncio

import pytest

pytest.importorskip("langchain_core")

from langchain_core.messages import ToolMessage  # noqa: E402
from langchain_core.tools import Tool, tool  # noqa: E402

from avow.guard import Action, ActionBlocked, Approval  # noqa: E402
from avow.integrations.langchain import guard_tools, tool_scope  # noqa: E402
from test_guard import make  # noqa: E402

CALLS = []


@tool
def send_email(to: str, body: str) -> str:
    """Send an email."""
    CALLS.append(("send_email", to))
    return f"sent to {to}"


@tool
def pay_invoice(invoice: str, amount: float) -> str:
    """Pay an invoice."""
    CALLS.append(("pay_invoice", invoice))
    return f"paid {invoice}"


@tool
def delete_records(table: str) -> str:
    """Delete records."""
    CALLS.append(("delete_records", table))
    return "deleted"


@tool
async def lookup(customer: str) -> str:
    """Look up a customer (async)."""
    CALLS.append(("lookup", customer))
    return f"{customer}: VIP"


search = Tool(name="Web Search", description="search the web", func=lambda q: (CALLS.append(("search", q)), "results")[1])


def setup(approver=None):
    CALLS.clear()
    guard, events, resolve = make(
        {"scopes": ["message.send", "payment.initiate", "tool.lookup", "tool.web_search"], "limits": {"max_amount": {"value": 5000, "currency": "INR"}}, "confirm": ["payment.initiate"]},
        approver=approver,
        max_scopes=["message.send", "payment.initiate", "tool.*"],
    )
    tools = guard_tools(guard, [send_email, pay_invoice, delete_records, lookup, search], actions={
        "send_email": "message.send",
        "pay_invoice": lambda a: Action("payment.initiate", target="pay invoice", amount={"value": a["amount"], "currency": "INR"}),
    })
    return guard, events, resolve, {t.name: t for t in tools}


def test_scope_names():
    assert tool_scope("Web Search") == "tool.web_search"
    assert tool_scope("2fa-reset") == "tool.t2fa-reset"


def test_allowed_tool_runs_and_records_without_arguments():
    guard, _, _, t = setup()
    assert t["send_email"].invoke({"to": "ravi@example.com", "body": "secret quarterly numbers"}) == "sent to ravi@example.com"
    r = guard.log.entries()[-1]
    assert (r["action"], r["outcome"], r["detail"]["target"]) == ("message.send", "done", "send_email")
    assert "secret quarterly numbers" not in "".join(guard.log.receipts)
    assert "ravi@example.com" not in "".join(guard.log.receipts)


def test_unlisted_tool_is_blocked_and_model_is_told():
    guard, events, _, t = setup()
    out = t["delete_records"].invoke({"table": "customers"})
    assert out.startswith("Blocked by Avow: scope_denied") and ("delete_records", "customers") not in CALLS
    assert guard.log.entries()[-1]["action"] == "tool.delete_records"
    assert events[-1]["type"] == "blocked"


def test_tool_call_from_a_model_gets_a_tool_message():
    _, _, _, t = setup()
    msg = t["delete_records"].invoke({"name": "delete_records", "args": {"table": "x"}, "id": "call_1", "type": "tool_call"})
    assert isinstance(msg, ToolMessage) and msg.tool_call_id == "call_1" and "Blocked by Avow" in msg.content


def test_payment_needs_approval_and_respects_amount():
    asked = []
    guard, _, _, t = setup(approver=lambda a, d: (asked.append(a.scope), Approval(True, by={"type": "tel", "value": "+919800000000"}))[1])
    assert t["pay_invoice"].invoke({"invoice": "INV-7", "amount": 1200}) == "paid INV-7"
    assert asked == ["payment.initiate"]
    assert "amount_exceeded" in t["pay_invoice"].invoke({"invoice": "INV-8", "amount": 9000})
    assert ("pay_invoice", "INV-8") not in CALLS


def test_classic_single_input_tool():
    guard, _, _, t = setup()
    assert t["Web Search"].invoke("avow protocol") == "results"
    assert guard.log.entries()[-1]["action"] == "tool.web_search"


def test_async_tools():
    guard, _, _, t = setup()
    assert asyncio.run(t["lookup"].ainvoke({"customer": "Ravi"})) == "Ravi: VIP"
    assert "Blocked by Avow" in asyncio.run(t["delete_records"].ainvoke({"table": "x"}))
    assert [e["outcome"] for e in guard.log.entries()] == ["done", "denied"]


def test_schema_is_kept_for_the_model():
    _, _, _, t = setup()
    assert t["pay_invoice"].tool_call_schema.model_json_schema()["properties"].keys() == {"invoice", "amount"}
    assert t["send_email"].description == "Send an email."


def test_raise_mode_and_unknown_mapping():
    guard, _, _ = make({"scopes": ["message.send"]}, max_scopes=["message.send", "tool.*"])
    with pytest.raises(ValueError):
        guard_tools(guard, [send_email], actions={"nope": "message.send"})
    (d,) = guard_tools(guard, [delete_records], on_block="raise")
    with pytest.raises(ActionBlocked):
        d.invoke({"table": "x"})


def test_receipts_verify(tmp_path):
    guard, _, resolve, t = setup()
    t["send_email"].invoke({"to": "a@example.com", "body": "hi"})
    t["delete_records"].invoke({"table": "x"})
    assert guard.log.verify(resolve).ok


def test_langgraph_agent_loop_sees_the_block_and_continues():
    pytest.importorskip("langgraph")
    from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
    from langchain_core.messages import AIMessage
    from langgraph.prebuilt import create_react_agent

    class ScriptedModel(FakeMessagesListChatModel):
        def bind_tools(self, tools, **kw):
            return self

    script = [
        AIMessage(content="", tool_calls=[{"name": "delete_records", "args": {"table": "customers"}, "id": "c1", "type": "tool_call"}]),
        AIMessage(content="", tool_calls=[{"name": "send_email", "args": {"to": "boss@example.com", "body": "I was not allowed to delete records."}, "id": "c2", "type": "tool_call"}]),
        AIMessage(content="Done: deleting was blocked, so I emailed the owner."),
    ]
    guard, _, resolve, t = setup()
    agent = create_react_agent(ScriptedModel(responses=script), list(t.values()))
    out = agent.invoke({"messages": [("user", "clean up the customer table")]})
    tool_msgs = [m for m in out["messages"] if isinstance(m, ToolMessage)]
    assert "Blocked by Avow: scope_denied" in tool_msgs[0].content
    assert tool_msgs[1].content == "sent to boss@example.com"
    assert out["messages"][-1].content.startswith("Done")
    assert ("delete_records", "customers") not in CALLS and ("send_email", "boss@example.com") in CALLS
    assert [(e["action"], e["outcome"]) for e in guard.log.entries()] == [("tool.delete_records", "denied"), ("message.send", "done")]
    assert guard.log.verify(resolve).ok
