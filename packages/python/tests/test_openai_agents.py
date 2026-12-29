from __future__ import annotations

import asyncio
import dataclasses
import json
import sys

import pytest

if sys.version_info < (3, 10):  # the OpenAI Agents SDK fails to import on 3.9
    pytest.skip("openai-agents needs Python 3.10+", allow_module_level=True)
pytest.importorskip("agents")

from agents import FunctionTool, function_tool  # noqa: E402
from agents.tool_context import ToolContext  # noqa: E402

from avow.guard import Action, ActionBlocked, Approval  # noqa: E402
from avow.integrations.openai_agents import guard_tool, guard_tools, tool_scope  # noqa: E402
from test_guard import make  # noqa: E402

CALLS = []


@function_tool
def send_email(to: str, body: str) -> str:
    """Send an email."""
    CALLS.append(("send_email", to))
    return f"sent to {to}"


@function_tool
def pay_invoice(invoice: str, amount: float) -> str:
    """Pay an invoice."""
    CALLS.append(("pay_invoice", invoice))
    return f"paid {invoice}"


@function_tool
def delete_records(table: str) -> str:
    """Delete records."""
    CALLS.append(("delete_records", table))
    return "deleted"


@function_tool(name_override="Web Search")
async def search(query: str) -> str:
    """Search the web (async)."""
    CALLS.append(("search", query))
    return "results"


def setup(approver=None):
    CALLS.clear()
    guard, events, resolve = make(
        {"scopes": ["message.send", "payment.initiate", "tool.web_search"], "limits": {"max_amount": {"value": 5000, "currency": "INR"}}, "confirm": ["payment.initiate"]},
        approver=approver,
        max_scopes=["message.send", "payment.initiate", "tool.*"],
    )
    tools = guard_tools(guard, [send_email, pay_invoice, delete_records, search], actions={
        "send_email": "message.send",
        "pay_invoice": lambda a: Action("payment.initiate", target="pay invoice", amount={"value": a["amount"], "currency": "INR"}),
    })
    return guard, events, resolve, {t.name: t for t in tools}


def invoke(tool: FunctionTool, args: dict):
    raw = json.dumps(args)
    names = {f.name for f in dataclasses.fields(ToolContext)}  # older SDKs have fewer fields
    extra = {"tool_name": tool.name, "tool_call_id": "call_1", "tool_arguments": raw}
    ctx = ToolContext(context=None, **{k: v for k, v in extra.items() if k in names})
    return asyncio.run(tool.on_invoke_tool(ctx, raw))


def test_scope_names():
    assert tool_scope("Web Search") == "tool.web_search"


def test_allowed_tool_runs_and_records_without_arguments():
    guard, _, _, t = setup()
    assert invoke(t["send_email"], {"to": "ravi@example.com", "body": "secret quarterly numbers"}) == "sent to ravi@example.com"
    r = guard.log.entries()[-1]
    assert (r["action"], r["outcome"], r["detail"]["target"]) == ("message.send", "done", "send_email")
    assert "secret quarterly numbers" not in "".join(guard.log.receipts)
    assert "ravi@example.com" not in "".join(guard.log.receipts)


def test_unlisted_tool_is_blocked_and_model_is_told():
    guard, events, _, t = setup()
    out = invoke(t["delete_records"], {"table": "customers"})
    assert out.startswith("Blocked by Avow: scope_denied") and ("delete_records", "customers") not in CALLS
    assert guard.log.entries()[-1]["action"] == "tool.delete_records"
    assert events[-1]["type"] == "blocked"


def test_payment_needs_approval_and_respects_amount():
    asked = []
    guard, _, _, t = setup(approver=lambda a, d: (asked.append(a.scope), Approval(True, by={"type": "tel", "value": "+919800000000"}))[1])
    assert invoke(t["pay_invoice"], {"invoice": "INV-7", "amount": 1200}) == "paid INV-7"
    assert asked == ["payment.initiate"]
    assert "amount_exceeded" in invoke(t["pay_invoice"], {"invoice": "INV-8", "amount": 9000})
    assert ("pay_invoice", "INV-8") not in CALLS


def test_async_tool_and_default_scope():
    guard, _, _, t = setup()
    assert invoke(t["Web Search"], {"query": "avow"}) == "results"
    assert guard.log.entries()[-1]["action"] == "tool.web_search"


def test_tool_settings_are_kept():
    _, _, _, t = setup()
    g = t["pay_invoice"]
    assert isinstance(g, FunctionTool) and g is not pay_invoice
    assert g.params_json_schema == pay_invoice.params_json_schema
    assert (g.description, g.strict_json_schema, g.is_enabled) == ("Pay an invoice.", pay_invoice.strict_json_schema, pay_invoice.is_enabled)
    assert pay_invoice.on_invoke_tool is not g.on_invoke_tool  # the original tool is not changed


def test_raise_mode_and_bad_input():
    guard, _, _ = make({"scopes": ["message.send"]}, max_scopes=["message.send", "tool.*"])
    with pytest.raises(ValueError):
        guard_tools(guard, [send_email], actions={"nope": "message.send"})
    with pytest.raises(ValueError):
        guard_tool(guard, send_email, on_block="ignore")
    with pytest.raises(TypeError):
        guard_tool(guard, object())  # type: ignore[arg-type]
    (d,) = guard_tools(guard, [delete_records], on_block="raise")
    with pytest.raises(ActionBlocked):
        invoke(d, {"table": "x"})
    assert ("delete_records", "x") not in CALLS


def test_receipts_verify():
    guard, _, resolve, t = setup()
    invoke(t["send_email"], {"to": "a@example.com", "body": "hi"})
    invoke(t["delete_records"], {"table": "x"})
    assert [e["outcome"] for e in guard.log.entries()] == ["done", "denied"]
    assert guard.log.verify(resolve).ok


def test_agent_run_sees_the_block_and_continues():
    """A full Runner loop with a scripted model (no network): the blocked call reaches the model as
    a tool result, and the next, allowed call runs."""
    from agents import Agent, RunConfig, Runner
    from agents.items import ModelResponse
    from agents.models.interface import Model
    from agents.usage import Usage
    from openai.types.responses import ResponseFunctionToolCall, ResponseOutputMessage, ResponseOutputText

    def call(name, args, cid):
        return ResponseFunctionToolCall(type="function_call", name=name, arguments=json.dumps(args), call_id=cid, id=f"fc_{cid}", status="completed")

    script = [
        [call("delete_records", {"table": "customers"}, "c1")],
        [call("send_email", {"to": "boss@example.com", "body": "I was not allowed to delete records."}, "c2")],
        [ResponseOutputMessage(type="message", id="m1", role="assistant", status="completed",
                               content=[ResponseOutputText(type="output_text", text="Done: deleting was blocked, so I emailed the owner.", annotations=[])])],
    ]
    seen = []

    class Scripted(Model):
        async def get_response(self, system_instructions, input, *a, **kw):
            seen.append(input)
            return ModelResponse(output=script[len(seen) - 1], usage=Usage(), response_id=None)

        def stream_response(self, *a, **kw):  # pragma: no cover
            raise NotImplementedError

    guard, _, resolve, t = setup()
    agent = Agent(name="Clerk", instructions="help", model=Scripted(), tools=list(t.values()))
    result = asyncio.run(Runner.run(agent, "clean up the customer table", run_config=RunConfig(tracing_disabled=True)))
    assert result.final_output.startswith("Done")
    outputs = [i for i in seen[1] if isinstance(i, dict) and i.get("type") == "function_call_output"]
    assert "Blocked by Avow: scope_denied" in str(outputs[-1]["output"])
    assert ("delete_records", "customers") not in CALLS and ("send_email", "boss@example.com") in CALLS
    assert [(e["action"], e["outcome"]) for e in guard.log.entries()] == [("tool.delete_records", "denied"), ("message.send", "done")]
    assert guard.log.verify(resolve).ok
