"""Scopes (§6.1): dotted verbs such as ``message.send``, ``data.read:patients``, ``booking.*``."""
from __future__ import annotations

import re
from typing import Any, Iterable, List

_SCOPE_PATTERN = re.compile(r"[a-z][a-z0-9_-]*(?:\.[a-z][a-z0-9_-]*)*(?:\.\*|:[A-Za-z0-9._~/-]+)?")


def is_valid_scope(scope: Any) -> bool:
    return isinstance(scope, str) and _SCOPE_PATTERN.fullmatch(scope) is not None and "." in scope


def scope_covers(granted: str, requested: str) -> bool:
    """Does ``granted`` cover ``requested``?

    - exact match;
    - ``a.*`` covers everything below ``a.`` (``a.b``, ``a.b.c``, ``a.b:res``, ``a.b.*``);
    - a scope without a resource covers all its resources (``data.read`` covers ``data.read:patients``).
    """
    if not isinstance(granted, str) or not isinstance(requested, str):
        return False
    if granted == requested:
        return True
    if granted.endswith(".*"):
        return requested.startswith(granted[:-1])
    if ":" not in granted and "*" not in granted:
        return requested.startswith(granted + ":")
    return False


def scope_allowed(granted: Iterable[str], requested: str) -> bool:
    return any(scope_covers(g, requested) for g in granted)


def scopes_not_covered(child: Iterable[str], parent: Iterable[str]) -> List[str]:
    """Returns the scopes in ``child`` that no scope in ``parent`` covers."""
    parent = list(parent)
    return [s for s in child if not scope_allowed(parent, s)]
