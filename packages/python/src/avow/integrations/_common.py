"""Helpers shared by the framework connectors (no framework imports here)."""
from __future__ import annotations

import re

from ..guard.core import ActionBlocked


def tool_scope(name: str) -> str:
    """Default scope for a tool: tool.<name>, made a valid scope segment."""
    seg = re.sub(r"[^a-z0-9_-]", "_", name.lower()).strip("_") or "unnamed"
    if not seg[0].isalpha():
        seg = "t" + seg
    return f"tool.{seg}"


def blocked_message(e: ActionBlocked) -> str:
    """What the model is told when a tool call is blocked."""
    d = e.decision
    return f"Blocked by Avow: {d.code}: {d.reason}"
