"""Put LangChain / LangGraph tools behind an Avow guard.

    from avow.integrations.langchain import guard_tools

    tools = guard_tools(guard, [send_email, pay_invoice, search], actions={
        "send_email": "message.send",
        "pay_invoice": lambda args: Action("payment.initiate", target="pay invoice",
                                           amount={"value": args["amount"], "currency": "INR"}),
    })
    agent = create_react_agent(llm, tools)     # or llm.bind_tools(tools), AgentExecutor, ...

Every call of a guarded tool is checked against the agent's Avow Grant first: allowed calls run
and get a signed receipt; blocked ones do not run and the model receives
"Blocked by Avow: <code>: <reason>" as the tool result, so it can explain or try something else.
Tools in the grant's `confirm` list wait for the guard's approver.

Mapping: `actions[name]` is a scope string ("message.send", "data.read:crm") or a function
(args) -> Action. Unlisted tools become `tool.<name>` (lower case, other characters -> "_"), so a
grant can allow them one by one ("tool.search") or together ("tool.*"). Tool arguments are never
put in receipts: only the scope and a short target (the tool name, or what your Action sets).
"""
from __future__ import annotations

import asyncio
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Union

from ..guard.core import Action, ActionBlocked, ActionGuard
from ._common import blocked_message, tool_scope

try:
    from langchain_core.tools import BaseTool, StructuredTool, Tool
except ImportError as e:  # pragma: no cover
    raise ImportError('avow.integrations.langchain needs LangChain: pip install "avowprotocol[langchain]"') from e

ActionSpec = Union[str, Callable[[Dict[str, Any]], Action]]


def _action_for(tool: BaseTool, spec: Optional[ActionSpec], args: Dict[str, Any]) -> Action:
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


def guard_tool(guard: ActionGuard, tool: BaseTool, action: Optional[ActionSpec] = None, on_block: str = "return") -> BaseTool:
    """One tool. on_block="return" gives the model a "Blocked by Avow" result; "raise" raises ActionBlocked."""
    if on_block not in ("return", "raise"):
        raise ValueError('on_block must be "return" or "raise"')

    def run(args: Dict[str, Any], tool_input: Any) -> Any:
        act = _action_for(tool, action, args)
        try:
            return guard.perform(act, lambda: tool.invoke(tool_input))
        except ActionBlocked as e:
            if on_block == "raise":
                raise
            return blocked_message(e)

    async def arun(args: Dict[str, Any], tool_input: Any) -> Any:
        act = _action_for(tool, action, args)
        loop = asyncio.get_running_loop()

        def call() -> Any:  # runs in a worker thread; the tool itself runs back on the event loop
            return asyncio.run_coroutine_threadsafe(tool.ainvoke(tool_input), loop).result()

        try:
            return await asyncio.get_running_loop().run_in_executor(None, guard.perform, act, call)
        except ActionBlocked as e:
            if on_block == "raise":
                raise
            return blocked_message(e)

    common = dict(name=tool.name, description=tool.description, return_direct=tool.return_direct)
    if tool.args_schema is None:  # single string input (classic Tool)
        def f1(tool_input: str) -> Any:
            return run({"tool_input": tool_input}, tool_input)

        async def af1(tool_input: str) -> Any:
            return await arun({"tool_input": tool_input}, tool_input)

        return Tool(func=f1, coroutine=af1, **common)

    def f(**kwargs: Any) -> Any:
        return run(kwargs, kwargs)

    async def af(**kwargs: Any) -> Any:
        return await arun(kwargs, kwargs)

    return StructuredTool.from_function(func=f, coroutine=af, args_schema=tool.args_schema, infer_schema=False, **common)


def guard_tools(guard: ActionGuard, tools: Sequence[BaseTool], actions: Optional[Mapping[str, ActionSpec]] = None, on_block: str = "return") -> List[BaseTool]:
    """Wrap every tool. `actions` maps tool names to a scope or a function (args) -> Action."""
    actions = dict(actions or {})
    unknown = set(actions) - {t.name for t in tools}
    if unknown:
        raise ValueError(f"actions given for tools that are not in the list: {sorted(unknown)}")
    return [guard_tool(guard, t, actions.get(t.name), on_block) for t in tools]
