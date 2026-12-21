"""Canonical JSON (RFC 8785) and signed tool descriptions (§4.1) (mirrors tools.ts)."""
from __future__ import annotations

from typing import Any, Dict, Optional

from .encoding import js_json
from .hash import hash
from .types import CheckToolResult


def canonical_json(value: Any) -> str:
    """Canonical JSON in the style of RFC 8785 (JCS): object members sorted by their
    names as UTF-16 code units, no whitespace, strings and numbers written as
    ECMAScript JSON.stringify writes them. Raises TypeError on values JSON cannot
    carry (NaN, Infinity, non-string keys, lone surrogates, other types)."""
    return js_json(value, sort_keys=True, _canonical=True)


def tool_description_hash(tool: Dict[str, Any]) -> str:
    """The Avow hash of a tool description (§4.1): sha256 over the canonical JSON of
    ``{"description", "inputSchema", "name"}``. A missing description is the empty
    string and a missing inputSchema is ``{}``. Other fields are not covered."""
    if not isinstance(tool, dict) or not isinstance(tool.get("name"), str) or len(tool["name"]) == 0:
        raise TypeError("tool.name must be a non-empty string")
    if "description" in tool and not isinstance(tool["description"], str):
        raise TypeError("tool.description must be a string")
    schema = tool.get("inputSchema")
    return hash(
        canonical_json(
            {
                "name": tool["name"],
                "description": tool.get("description", ""),
                "inputSchema": {} if schema is None else schema,
            }
        )
    )


def check_tool(card: Dict[str, Any], tool: Dict[str, Any], server: Optional[str] = None) -> CheckToolResult:
    """Checks a tool description (for example one item of an MCP ``tools/list`` result)
    against the tools the operator signed in a VERIFIED Agent Card (§4.1). Pass
    ``server`` (the MCP server URL or Avow ID the tool came from) so entries pinned
    to another server do not match. Never raises."""
    try:
        actual = tool_description_hash(tool)
    except Exception as err:
        return CheckToolResult(ok=False, code="tool_mismatch", reason=f"the tool cannot be hashed: {err}")
    candidates = [
        t
        for t in (card.get("tools") or [])
        if isinstance(t, dict)
        and t.get("name") == tool["name"]
        and ("server" not in t or server is None or t["server"] == server)
    ]
    if not candidates:
        where = f" on {server}" if server else ""
        return CheckToolResult(
            ok=False, code="tool_not_listed", reason=f"the card does not list a tool named {js_json(tool['name'])}{where}"
        )
    for t in candidates:
        if t.get("description_hash") == actual:
            return CheckToolResult(ok=True, entry=t)
    return CheckToolResult(
        ok=False,
        code="tool_mismatch",
        reason=(
            f"the description of tool {js_json(tool['name'])} differs from the one the operator signed "
            f"(hash {actual}); it may have been changed or poisoned"
        ),
    )
