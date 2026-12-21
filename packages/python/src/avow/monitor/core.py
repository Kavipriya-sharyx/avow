"""Avow Monitor: one place to watch every agent's guard.

Guards send their Agent Card, new receipts and a few events to POST /api/v1/sync. The monitor
verifies the card (with the keys it trusts), every receipt signature, and that each batch
continues the agent's chain exactly where the last one ended; a gap, an edited or a missing
receipt is flagged and nothing from that batch is stored. Blocked, refused, failed and bypassed
actions become alerts; alerts can be emailed. The answer to every sync carries the stop switch,
so pressing Stop on the dashboard stops the agent at its next sync (a few seconds).
"""
from __future__ import annotations

import time
from typing import Any, Callable, Dict, List, Optional

from .. import AvowError, card_key_resolver, chain_resolvers, decode, verify, verify_receipt_chain
from .store import MonitorStore

# Event types the guard forwards (everything else is derived from receipts, which are signed).
GUARD_EVENTS = ("stopped", "limit_near", "needs_approval", "approved")
# Event types that are worth an email.
ALERT_TYPES = ("blocked", "rejected", "bypassed", "failed", "stopped", "limit_near", "chain_broken", "needs_approval")
URGENT_TYPES = ("bypassed", "chain_broken", "stopped")
MAX_BATCH = 1000


class SyncError(Exception):
    def __init__(self, status: int, code: str, detail: str):
        super().__init__(f"{code}: {detail}")
        self.status, self.code, self.detail = status, code, detail


class Monitor:
    def __init__(self, store: MonitorStore, resolve_key: Callable[[str, str], Optional[Dict[str, Any]]], clock: Callable[[], float] = time.time):
        self.store = store
        self.resolve_key = resolve_key
        self.clock = clock

    # -- sync from a guard -----------------------------------------------------------------

    def sync(self, body: Dict[str, Any]) -> Dict[str, Any]:
        now = int(self.clock())
        card_jws = body.get("card")
        if not isinstance(card_jws, str):
            raise SyncError(400, "bad_request", 'send {"card": "<agent card jws>", "receipts": [...], "events": [...]}')
        try:
            card = verify(card_jws, self.resolve_key, now=now, expect_typ="avow-card+jwt")["payload"]
        except AvowError as e:
            raise SyncError(401, e.code, f"agent card did not verify: {e}")
        agent = card["sub"]
        self.store.upsert_agent(agent, card.get("name"), card_jws, now)
        stopped = body.get("stopped")
        self.store.seen(agent, now, bool(stopped) if isinstance(stopped, bool) else None)

        receipts = body.get("receipts") or []
        if not isinstance(receipts, list) or len(receipts) > MAX_BATCH or not all(isinstance(r, str) for r in receipts):
            raise SyncError(400, "bad_request", f"receipts: a list of at most {MAX_BATCH} receipt JWS strings, oldest first")
        stored = self._receipts(agent, card, receipts, now) if receipts else 0

        for e in (body.get("events") or [])[:100]:
            if isinstance(e, dict) and e.get("type") in GUARD_EVENTS:
                at = e.get("at") if isinstance(e.get("at"), int) and abs(e["at"] - now) < 86400 * 7 else now
                self.store.add_event(agent, at, e["type"], e.get("action"), e.get("target"), e.get("code"), e.get("reason"))

        a = self.store.agent(agent) or {}
        return {"ok": True, "agent": agent, "stored": stored, "head_seq": a.get("head_seq", 0), "stop": a.get("stop_reason")}

    def _receipts(self, agent: str, card: Dict[str, Any], receipts: List[str], now: int) -> int:
        a = self.store.agent(agent) or {}
        head_seq, head_jws = a.get("head_seq", 0), a.get("head_jws")
        resolver = chain_resolvers(card_key_resolver(card), self.resolve_key)
        decoded = []
        for i, jws in enumerate(receipts):
            try:
                p = decode(jws)["payload"]
            except AvowError as e:
                raise SyncError(400, "malformed", f"receipts[{i}]: {e}")
            if p.get("log") != agent or p.get("iss") != agent:
                raise SyncError(400, "log_mismatch", f"receipts[{i}] is not in this agent's own log {agent}")
            decoded.append((jws, p))
        # Receipts the monitor already has must be byte-for-byte the same.
        for jws, p in decoded:
            if p["seq"] <= head_seq:
                old = self._jws_at(agent, p["seq"])
                if old is not None and old != jws:
                    self._broken(agent, now, f"receipt {p['seq']} was changed after it was recorded")
                    raise SyncError(409, "receipt_changed", f"receipt {p['seq']} differs from the one recorded earlier")
        new = [(j, p) for j, p in decoded if p["seq"] > head_seq]
        if not new:
            return 0
        if head_jws and new[0][1]["seq"] != head_seq + 1:
            self._broken(agent, now, f"receipts {head_seq + 1}-{new[0][1]['seq'] - 1} are missing")
            raise SyncError(409, "seq_gap", f"expected receipt {head_seq + 1} next, got {new[0][1]['seq']}")
        chain = ([head_jws] if head_jws else []) + [j for j, _ in new]
        result = verify_receipt_chain(chain, resolver)
        if not result.ok:
            self._broken(agent, now, f"{result.code}: {result.reason}")
            raise SyncError(409, result.code or "chain_broken", result.reason or "the receipt chain did not verify")
        items = []
        for jws, p in new:
            d = p.get("detail") or {}
            item = {
                "seq": p["seq"], "at": int(p.get("iat", now)), "action": str(p.get("action", ""))[:200],
                "outcome": str(p.get("outcome", "")), "code": d.get("code"), "target": d.get("target"),
                "reason": d.get("reason"), "confirmed": bool(p.get("confirmed_by") or d.get("approved_by")), "jws": jws,
            }
            items.append(item)
        self.store.add_receipts(agent, items, new[-1][0])
        for it in items:
            kind = None
            if it["outcome"] == "denied":
                kind = "rejected" if it["code"] == "not_confirmed" else "blocked"
            elif it["outcome"] == "failed":
                kind = "bypassed" if it["code"] == "bypassed" else "failed"
            if kind:
                self.store.add_event(agent, it["at"], kind, it["action"], it["target"], it["code"], it["reason"])
        return len(items)

    def _jws_at(self, agent: str, seq: int) -> Optional[str]:
        rows = self.store._q("SELECT jws FROM receipts WHERE agent = ? AND seq = ?", (agent, seq))
        return rows[0]["jws"] if rows else None

    def _broken(self, agent: str, now: int, problem: str) -> None:
        a = self.store.agent(agent) or {}
        self.store.chain_problem(agent, problem)
        if a.get("chain_ok", 1) or a.get("chain_problem") != problem[:500]:  # alert once per problem, not on every retry
            self.store.add_event(agent, now, "chain_broken", None, None, "chain_broken", problem)

    # -- dashboard actions -----------------------------------------------------------------

    def stop(self, agent: str, reason: str) -> bool:
        now = int(self.clock())
        ok = self.store.set_stop(agent, (reason or "stopped from Avow Monitor")[:300], now)
        if ok:
            self.store.add_event(agent, now, "stop_requested", None, None, None, reason or "stopped from Avow Monitor")
        return ok

    def resume(self, agent: str) -> bool:
        now = int(self.clock())
        ok = self.store.set_stop(agent, None, now)
        if ok:
            self.store.add_event(agent, now, "resume_requested", None, None, None, "resumed from Avow Monitor")
        return ok

    def recheck(self, agent: str) -> Dict[str, Any]:
        """Verify an agent's whole stored chain again, from the database."""
        a = self.store.agent(agent)
        if not a:
            return {"ok": False, "code": "not_found"}
        chain = self.store.receipt_jws(agent)
        if not chain:
            return {"ok": True, "receipts": 0}
        card = decode(a["card"])["payload"]
        r = verify_receipt_chain(chain, chain_resolvers(card_key_resolver(card), self.resolve_key))
        return {"ok": r.ok, "receipts": len(chain), "code": r.code, "reason": r.reason, "head": r.head}
