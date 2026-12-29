"""Avow over A2A 1.0 (Agent2Agent), proposal AP-0003 (mirrors a2a.ts).

A2A carries the messages; Avow objects ride in A2A's extension points:

- the A2A agent card declares the Avow extension in ``capabilities.extensions``;
- a message lists the extension URI in ``extensions`` and carries the Envelope,
  Intent and Grants in ``metadata[A2A_EXTENSION_URI]``;
- a reply (Message or Task) carries the Receipt in ``metadata[A2A_EXTENSION_URI]``.

The envelope's ``body_hash`` covers ``{messageId, parts}`` as canonical JSON, so the
check survives A2A servers that re-serialise or reorder JSON.
"""
from __future__ import annotations

from typing import Any, Dict, Mapping, Optional

from .check import check_action
from .hash import hash
from .tools import canonical_json
from .types import CheckActionResult

A2A_EXTENSION_URI = "https://avowprotocol.dev/ext/a2a/v1"

_DEFAULT_DESCRIPTION = "Avow: signed identity, permission and receipts for this agent"


def a2a_agent_extension(params: Mapping[str, Any], description: str = _DEFAULT_DESCRIPTION) -> Dict[str, Any]:
    """The AgentExtension entry for an A2A agent card. ``params``: ``id`` and ``card``
    (required), ``card_hash`` (optional). Data-only, so ``required`` is False."""
    return {"uri": A2A_EXTENSION_URI, "description": description, "required": False, "params": dict(params)}


def with_a2a_extension(agent_card: Mapping[str, Any], params: Mapping[str, Any], description: str = _DEFAULT_DESCRIPTION) -> Dict[str, Any]:
    """A copy of an A2A agent card with the Avow extension added (or replaced)."""
    caps = dict(agent_card.get("capabilities") or {})
    others = [e for e in (caps.get("extensions") or []) if not (isinstance(e, Mapping) and e.get("uri") == A2A_EXTENSION_URI)]
    caps["extensions"] = others + [a2a_agent_extension(params, description)]
    return {**agent_card, "capabilities": caps}


def find_a2a_extension(agent_card: Mapping[str, Any]) -> Optional[Dict[str, str]]:
    """The Avow extension params of an A2A agent card, or None when it declares none."""
    exts = (agent_card.get("capabilities") or {}).get("extensions") or []
    for e in exts if isinstance(exts, list) else []:
        if isinstance(e, Mapping) and e.get("uri") == A2A_EXTENSION_URI:
            p = e.get("params") or {}
            if isinstance(p.get("id"), str) and isinstance(p.get("card"), str):
                out = {"id": p["id"], "card": p["card"]}
                if isinstance(p.get("card_hash"), str):
                    out["card_hash"] = p["card_hash"]
                return out
    return None


def a2a_message_body(message: Mapping[str, Any]) -> str:
    """What an envelope's body_hash covers for an A2A message: canonical JSON of {messageId, parts}."""
    mid = message.get("messageId")
    if not isinstance(mid, str) or not mid:
        raise TypeError("A2A message needs a messageId")
    if not isinstance(message.get("parts"), list):
        raise TypeError("A2A message needs parts")
    return canonical_json({"messageId": mid, "parts": message["parts"]})


def a2a_message_body_hash(message: Mapping[str, Any]) -> str:
    return hash(a2a_message_body(message))


def _with_payload(obj: Mapping[str, Any], payload: Mapping[str, Any], list_extension: bool) -> Dict[str, Any]:
    meta = dict(obj.get("metadata") or {})
    meta[A2A_EXTENSION_URI] = {**(meta.get(A2A_EXTENSION_URI) or {}), **payload}
    out = {**obj, "metadata": meta}
    if list_extension:
        exts = list(obj.get("extensions") or [])
        if A2A_EXTENSION_URI not in exts:
            exts.append(A2A_EXTENSION_URI)
        out["extensions"] = exts
    return out


def attach_to_a2a_message(message: Mapping[str, Any], payload: Mapping[str, Any]) -> Dict[str, Any]:
    """A copy of an A2A message carrying the Avow objects (``envelope``, ``intent``,
    ``grants`` leaf first, optional ``card``), with the extension listed in ``extensions``."""
    return _with_payload(message, payload, True)


def attach_a2a_receipt(reply: Mapping[str, Any], receipt: str) -> Dict[str, Any]:
    """A copy of an A2A reply carrying the receipt. A Message also lists the extension;
    a Task (no ``extensions`` field in A2A 1.0) gets it in ``metadata`` only."""
    return _with_payload(reply, {"receipt": receipt}, "messageId" in reply)


def read_a2a_payload(obj: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """The Avow objects in an A2A message, task or artifact. Also reads the older
    ``metadata.avow`` key from Avow Core 0.2 §9.5. None when nothing is there."""
    meta = obj.get("metadata") or {}
    p = meta.get(A2A_EXTENSION_URI, meta.get("avow")) if isinstance(meta, Mapping) else None
    return dict(p) if isinstance(p, Mapping) else None


def check_a2a_message(message: Mapping[str, Any], resolve_key: Any, card: Optional[str] = None, **kwargs: Any) -> CheckActionResult:
    """Checks an incoming A2A message with check_action: the Avow objects come from its
    metadata, the body from {messageId, parts}. ``card`` is needed when the message carries
    none. Other keyword arguments (now, seen, audience, …) go to check_action.

    ``resolve_key`` must resolve the sender's DOMAIN keys (well_known_resolver, or a
    static_resolver of keys you trust). Do not build it from the card in the message:
    check_action verifies that card against the domain keys first, then uses its agent key."""
    p = read_a2a_payload(message) or {}
    card_jws = p.get("card") or card
    grants = p.get("grants")
    if not p.get("envelope") or not p.get("intent") or not isinstance(grants, list) or not grants or not card_jws:
        return CheckActionResult(ok=False, status=401, code="malformed", reason="the A2A message carries no complete Avow envelope, intent, grants and card")
    try:
        body = a2a_message_body(message)
    except TypeError as e:
        return CheckActionResult(ok=False, status=401, code="malformed", reason=str(e))
    return check_action(p["envelope"], p["intent"], grants, card_jws, resolve_key, body=body, **kwargs)
