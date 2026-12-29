"""Put OpenAI Agents SDK function tools behind an Avow guard.

    from agents import Agent, Runner, function_tool
    from avow.integrations.openai_agents import guard_tools

    tools = guard_tools(guard, [send_email, pay_invoice, search], actions={
        "send_email": "message.send",
        "pay_invoice": lambda args: Action("payment.initiate", target="pay invoice",
                                           amount={"value": args["amount"], "currency": "INR"}),
    })
    agent = Agent(name="Clerk", instructions="...", tools=tools)

Every call of a guarded tool is checked against the agent's Avow Grant first: allowed calls run
and get a signed receipt; blocked ones do not run and the model receives
"Blocked by Avow: <code>: <reason>" as the tool result, so it can explain or try something else.
Tools in the grant's `confirm` list wait for the guard's approver.

Mapping: `actions[name]` is a scope string ("message.send", "data.read:crm") or a function
(args) -> Action, where args is the tool call's parsed JSON arguments. Unlisted tools become
`tool.<name>` (lower case, other characters -> "_"), so a grant can allow them one by one
("tool.search") or together ("tool.*"). Tool arguments are never put in receipts: only the scope
and a short target (the tool name, or what your Action sets).

Only FunctionTool can be guarded. Hosted tools (WebSearchTool, FileSearchTool, ...) run on
OpenAI's servers, not in your process, so there is nothing local to stop: leave them out.
Everything else about the tool (name, schema, strict mode, is_enabled, needs_approval,
guardrails, timeouts) is kept as it was.
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import contextvars
import dataclasses
import json
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Union

from ..guard.core import Action, ActionBlocked, ActionGuard
from ._common import blocked_message, tool_scope

try:
    from agents import FunctionTool
except ImportError as e:  # pragma: no cover
    raise ImportError('avow.integrations.openai_agents needs the OpenAI Agents SDK: pip install "avowprotocol[openai-agents]"') from e

ActionSpec = Union[str, Callable[[Dict[str, Any]], Action]]

__all__ = ["guard_tool", "guard_tools", "tool_scope", "blocked_message"]


def _parse_args(input_json: str) -> Dict[str, Any]:
    try:
        args = json.loads(input_json) if input_json else {}
    except (TypeError, ValueError):
        return {}
    return args if isinstance(args, dict) else {}


def _action_for(tool: FunctionTool, spec: Optional[ActionSpec], args: Dict[str, Any]) -> Action:
    if spec is None:
        return Action(tool_scope(tool.name), target=tool.name)
    if isinstance(spec, str):
        name, _, resource = spec.partition(":")
        return Action(name, resource or None, target=tool.name)
    act = spec(args)
    if not isinstance(act, Action):
        raise TypeError(f"the action function for {tool.name} must return avow.guard.Action")
    if act.target is None:
        act.target = tool.name
    return act


def guard_tool(guard: ActionGuard, tool: FunctionTool, action: Optional[ActionSpec] = None, on_block: str = "return") -> FunctionTool:
    """One tool. on_block="return" gives the model a "Blocked by Avow" result; "raise" raises
    ActionBlocked out of the run. Returns a new FunctionTool; the original is not changed."""
    if on_block not in ("return", "raise"):
        raise ValueError('on_block must be "return" or "raise"')
    if not isinstance(tool, FunctionTool):
        raise TypeError(
            f"only FunctionTool can be guarded, not {type(tool).__name__}: hosted tools run on OpenAI's servers, so leave them out of guard_tools"
        )
    inner = tool.on_invoke_tool

    async def on_invoke_tool(ctx: Any, input_json: str) -> Any:
        act = _action_for(tool, action, _parse_args(input_json))
        loop = asyncio.get_running_loop()
        # guard.perform is synchronous and may wait minutes for a person's approval, so it runs in
        # a worker thread. The tool itself runs back on this event loop, with this task's
        # contextvars (the SDK's tracing spans live there).
        here = contextvars.copy_context()
        tasks: List["asyncio.Task[Any]"] = []

        def call() -> Any:
            done: "concurrent.futures.Future[Any]" = concurrent.futures.Future()

            def start() -> None:
                t = loop.create_task(inner(ctx, input_json))
                tasks.append(t)

                def finish(t: "asyncio.Task[Any]") -> None:
                    if t.cancelled():
                        done.set_exception(concurrent.futures.CancelledError())
                    elif t.exception() is not None:
                        done.set_exception(t.exception())
                    else:
                        done.set_result(t.result())

                t.add_done_callback(finish)

            loop.call_soon_threadsafe(start, context=here)
            return done.result()

        try:
            return await loop.run_in_executor(None, guard.perform, act, call)
        except ActionBlocked as e:
            if on_block == "raise":
                raise
            return blocked_message(e)
        except asyncio.CancelledError:  # e.g. the SDK's tool timeout: stop the tool too
            for t in tasks:
                t.cancel()
            raise

    return dataclasses.replace(tool, on_invoke_tool=on_invoke_tool)


def guard_tools(guard: ActionGuard, tools: Sequence[FunctionTool], actions: Optional[Mapping[str, ActionSpec]] = None, on_block: str = "return") -> List[FunctionTool]:
    """Wrap every tool. `actions` maps tool names to a scope or a function (args) -> Action."""
    actions = dict(actions or {})
    unknown = set(actions) - {getattr(t, "name", None) for t in tools}
    if unknown:
        raise ValueError(f"actions given for tools that are not in the list: {sorted(unknown)}")
    return [guard_tool(guard, t, actions.get(t.name), on_block) for t in tools]
