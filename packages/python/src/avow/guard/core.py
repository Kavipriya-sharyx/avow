"""The Avow action guard: checks every action an agent takes in apps, browsers and devices
against its Avow Grant, asks a person when the grant says so, and writes a signed receipt
for each decision. Action names, limits and check order follow AP-0001
(spec/proposals/AP-0001-computer-use-actions.md).
"""
from __future__ import annotations

import collections
import datetime as _dt
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Deque, Dict, List, Mapping, Optional, Sequence

from .. import (
    AvowError,
    hash as avow_hash,
    scope_allowed,
    verify,
    verify_grant_chain,
    within_hours,
)
from ..validate import validate_counterparty
from .receipt_log import ReceiptLog

# ---------------------------------------------------------------------------------------------
# Data types
# ---------------------------------------------------------------------------------------------


@dataclass
class Action:
    """One thing the agent wants to do. `name` is a dotted verb (AP-0001 §1), `resource` where it
    happens (host, app id or folder label). `target` is a short human description (a button
    label); it goes into the receipt, so never put typed text or secrets in it."""

    name: str
    resource: Optional[str] = None
    target: Optional[str] = None
    amount: Optional[Dict[str, Any]] = None  # {"value": 499.0, "currency": "INR"}
    detail: Dict[str, Any] = field(default_factory=dict)

    @property
    def scope(self) -> str:
        return f"{self.name}:{self.resource}" if self.resource else self.name

    def describe(self) -> str:
        parts = [self.scope]
        if self.target:
            parts.append(f"({self.target})")
        if self.amount:
            parts.append(f"{self.amount.get('value')} {self.amount.get('currency')}")
        return " ".join(parts)


@dataclass
class Decision:
    """The guard's answer for one action. `outcome` is "allow", "deny" or "confirm"."""

    action: Action
    outcome: str
    code: Optional[str] = None
    reason: str = ""

    @property
    def allowed(self) -> bool:
        return self.outcome == "allow"

    @property
    def needs_confirmation(self) -> bool:
        return self.outcome == "confirm"


@dataclass
class Approval:
    """A person's answer to a confirmation request. `by` is a counterparty reference (§5.2),
    for example {"type": "tel", "value": "+919800000000"} or {"type": "avow", "value": "<id>"}."""

    approved: bool
    by: Optional[Dict[str, str]] = None
    note: str = ""


class ActionBlocked(Exception):
    """Raised by ActionGuard.perform() when an action is denied or not approved."""

    def __init__(self, decision: Decision):
        super().__init__(f"{decision.action.scope}: {decision.code}: {decision.reason}")
        self.decision = decision


class GuardSetupError(Exception):
    """The guard could not start: the card or grant chain did not verify."""

    def __init__(self, code: str, reason: str):
        super().__init__(f"{code}: {reason}")
        self.code = code
        self.reason = reason


Approver = Callable[[Action, Decision], Approval]
EventHandler = Callable[[Dict[str, Any]], None]


def deny_all_approver(action: Action, decision: Decision) -> Approval:
    """Default approver: nobody is asked, so actions that need confirmation are not taken."""
    return Approval(approved=False, note="no approver configured")


def console_approver(prompt: str = "Approve this action?", by: Optional[Dict[str, str]] = None) -> Approver:
    """Asks in the terminal. For demos and local runs; production uses a phone or app approver."""

    def ask(action: Action, decision: Decision) -> Approval:
        try:
            answer = input(f"\n[avow] {prompt}\n        {action.describe()}\n        type yes to approve: ")
        except EOFError:
            answer = ""
        ok = answer.strip().lower() in ("y", "yes")
        return Approval(approved=ok, by=by if ok else None, note="approved in the terminal" if ok else "declined in the terminal")

    return ask


# ---------------------------------------------------------------------------------------------
# The guard
# ---------------------------------------------------------------------------------------------


class ActionGuard:
    """Enforces one agent's effective grant on every action.

    grants: grant JWSs, leaf first (a single root grant is the usual case).
    card: the agent's Agent Card JWS. signer: the agent's own key ({"private_jwk","kid","iss"}),
    used to sign receipts. resolve_key: (iss, kid) -> public JWK, as in the SDK.
    receipts: a ReceiptLog, or a path for a JSON-lines file of receipt JWSs.
    approver: asked when the grant's `confirm` covers an action. on_event: called with every
    event (blocked, needs_approval, approved, rejected, done, failed, limit_near, stopped);
    route it to email, WhatsApp or a dashboard.
    """

    def __init__(
        self,
        *,
        grants: Sequence[str],
        card: str,
        signer: Mapping[str, Any],
        resolve_key: Callable[[str, str], Optional[Dict[str, Any]]],
        receipts: Any = None,
        approver: Optional[Approver] = None,
        on_event: Optional[EventHandler] = None,
        is_revoked: Optional[Callable[[str, str], bool]] = None,
        clock: Callable[[], float] = time.time,
        limit_warning_ratio: float = 0.8,
    ):
        self._grants = list(grants)
        self._card_jws = card
        self._signer = signer
        self._resolve_key = resolve_key
        self._is_revoked = is_revoked
        self._clock = clock
        self._approver = approver or deny_all_approver
        self._on_event = on_event
        self._listeners: List[EventHandler] = []
        self._warn_ratio = limit_warning_ratio
        self._lock = threading.RLock()
        self._stopped: Optional[str] = None
        self._minute: Deque[float] = collections.deque()
        self._day_key: Optional[str] = None
        self._day_count = 0
        self._warned_day = False
        self.log = receipts if isinstance(receipts, ReceiptLog) else ReceiptLog(receipts)
        self._load()

    # -- setup -------------------------------------------------------------------------------

    def _load(self) -> None:
        now = int(self._clock())
        try:
            card = verify(self._card_jws, self._resolve_key, now=now, expect_typ="avow-card+jwt", is_revoked=self._is_revoked)
        except AvowError as e:
            raise GuardSetupError(e.code, f"agent card: {e}") from None
        self.card = card["payload"]
        if self._signer.get("iss") != self.card.get("sub"):
            raise GuardSetupError("sub_mismatch", f"the signer {self._signer.get('iss')} is not the card's agent {self.card.get('sub')}")
        result = verify_grant_chain(self._grants, self._resolve_key, now=now, card=self.card, is_revoked=self._is_revoked)
        if not result.ok:
            raise GuardSetupError(result.code or "invalid_grant", result.reason or "grant chain did not verify")
        self.grant: Dict[str, Any] = dict(result.effective)
        self.limits: Dict[str, Any] = dict(self.grant.get("limits") or {})
        self._grant_ref = avow_hash(self._grants[0])

    @property
    def card_jws(self) -> str:
        """The agent's Agent Card as given (a JWS)."""
        return self._card_jws

    def refresh(self) -> None:
        """Re-verify card and grants, for example after a revocation list update."""
        with self._lock:
            self._load()

    # -- kill switch -------------------------------------------------------------------------

    def stop(self, reason: str = "stopped by operator") -> None:
        """Refuse every further action until resume(). Safe to call from another thread."""
        with self._lock:
            self._stopped = reason
        self._emit("stopped", None, code="stopped", reason=reason)

    def resume(self) -> None:
        with self._lock:
            self._stopped = None

    @property
    def stopped(self) -> bool:
        return self._stopped is not None

    # -- decisions ---------------------------------------------------------------------------

    def check(self, action: Action) -> Decision:
        """Decide without acting or recording anything (AP-0001 §3, steps 1-8)."""
        with self._lock:
            return self._check(action, count=False)

    def _check(self, action: Action, count: bool) -> Decision:
        now = self._clock()
        scope = action.scope
        if self._stopped is not None:
            return Decision(action, "deny", "stopped", self._stopped)
        if now >= self.grant.get("exp", 0):
            return Decision(action, "deny", "expired", "the agent's grant has expired")
        if self._is_revoked is not None and self._is_revoked(self.grant.get("iss", ""), self.grant.get("jti", "")):
            return Decision(action, "deny", "revoked", "the agent's grant has been revoked")
        deny = self.limits.get("deny") or []
        if deny and scope_allowed(deny, scope):
            return Decision(action, "deny", "scope_denied", f"{scope} is on the grant's deny list")
        if not scope_allowed(self.grant.get("scopes") or [], scope):
            return Decision(action, "deny", "scope_denied", f"the grant does not allow {scope}")
        hours = self.limits.get("hours")
        if hours and not within_hours(int(now), hours):
            return Decision(action, "deny", "outside_hours", f"allowed only {hours['from']}-{hours['to']} {hours['tz']}")
        cap = self.limits.get("max_amount")
        if cap and action.amount is not None:
            if action.amount.get("currency") != cap.get("currency") or float(action.amount.get("value", 0)) > float(cap.get("value", 0)):
                return Decision(action, "deny", "amount_exceeded", f"over the limit of {cap.get('value')} {cap.get('currency')} per action")
        rate = self._rate_check(now)
        if rate is not None:
            return Decision(action, "deny", "rate_limited", rate)
        if count:
            self._count(now)
        if scope_allowed(self.grant.get("confirm") or [], scope):
            return Decision(action, "confirm", None, f"{scope} needs a person's approval")
        return Decision(action, "allow")

    def _recheck(self, action: Action) -> Optional[Decision]:
        """The checks that can change while an action waits for approval (stop, expiry,
        revocation). Limits are not re-applied: the action was already counted."""
        if self._stopped is not None:
            return Decision(action, "deny", "stopped", self._stopped)
        if self._clock() >= self.grant.get("exp", 0):
            return Decision(action, "deny", "expired", "the agent's grant expired while waiting for approval")
        if self._is_revoked is not None and self._is_revoked(self.grant.get("iss", ""), self.grant.get("jti", "")):
            return Decision(action, "deny", "revoked", "the agent's grant was revoked while waiting for approval")
        return None

    def _day(self, now: float) -> str:
        hours = self.limits.get("hours")
        tz = None
        if hours:
            try:
                from zoneinfo import ZoneInfo  # Python 3.9+

                tz = ZoneInfo(hours["tz"])
            except Exception:
                tz = None
        return _dt.datetime.fromtimestamp(now, tz or _dt.timezone.utc).strftime("%Y-%m-%d")

    def _rate_check(self, now: float) -> Optional[str]:
        per_min = self.limits.get("max_actions_per_minute")
        while self._minute and self._minute[0] <= now - 60:
            self._minute.popleft()
        if per_min is not None and len(self._minute) >= int(per_min):
            return f"more than {per_min} actions in a minute"
        per_day = self.limits.get("max_actions_per_day")
        day = self._day(now)
        if day != self._day_key:
            self._day_key, self._day_count, self._warned_day = day, 0, False
        if per_day is not None and self._day_count >= int(per_day):
            return f"daily limit of {per_day} actions reached"
        return None

    def _count(self, now: float) -> None:
        self._minute.append(now)
        self._day_count += 1
        per_day = self.limits.get("max_actions_per_day")
        if per_day and not self._warned_day and self._day_count >= self._warn_ratio * int(per_day):
            self._warned_day = True
            self._emit("limit_near", None, code="limit_near", reason=f"{self._day_count} of {per_day} actions used today")

    # -- acting ------------------------------------------------------------------------------

    def perform(self, action: Action, fn: Callable[[], Any], *, evidence: Optional[Callable[[], List[Dict[str, str]]]] = None) -> Any:
        """Check `action`, ask for approval if needed, run `fn()` and record a receipt.
        Raises ActionBlocked when the action is denied or not approved; re-raises fn's errors
        after recording outcome "failed". `evidence` returns extra evidence items
        ({"type": ..., "hash": "sha256:..."}) after fn runs."""
        with self._lock:
            decision = self._check(action, count=True)
        confirmed_by = None
        if decision.outcome == "deny":
            self._record(action, "denied", decision)
            self._emit("blocked", action, decision.code, decision.reason)
            raise ActionBlocked(decision)
        if decision.outcome == "confirm":
            self._emit("needs_approval", action, None, decision.reason)
            approval = self._approver(action, decision)
            if not approval.approved:
                refused = Decision(action, "deny", "not_confirmed", approval.note or "the person did not approve")
                self._record(action, "denied", refused)
                self._emit("rejected", action, refused.code, refused.reason)
                raise ActionBlocked(refused)
            confirmed_by = approval.by
            self._emit("approved", action, None, approval.note or "approved")
            # Waiting for a person can take minutes: Stop, expiry or revocation in that time still wins.
            with self._lock:
                late = self._recheck(action)
            if late is not None:
                self._record(action, "denied", late, confirmed_by=confirmed_by)
                self._emit("blocked", action, late.code, late.reason)
                raise ActionBlocked(late)
        try:
            result = fn()
        except Exception as exc:  # record and re-raise
            self._record(action, "failed", decision, confirmed_by=confirmed_by, error=type(exc).__name__)
            self._emit("failed", action, "failed", f"{type(exc).__name__}: {exc}")
            raise
        items = evidence() if evidence else None
        self._record(action, "done", decision, confirmed_by=confirmed_by, evidence=items)
        self._emit("done", action, None, "")
        return result

    def guarded(self, name: str, resource: Optional[Callable[..., Optional[str]]] = None, target: Optional[Callable[..., Optional[str]]] = None, amount: Optional[Callable[..., Optional[Dict[str, Any]]]] = None):
        """Decorator for an agent tool function: every call becomes an action.

            @guard.guarded("file.delete", resource=lambda path: label_of(path))
            def delete_file(path): ...
        """

        def wrap(fn: Callable[..., Any]) -> Callable[..., Any]:
            def call(*args: Any, **kwargs: Any) -> Any:
                act = Action(
                    name,
                    resource(*args, **kwargs) if resource else None,
                    target(*args, **kwargs) if target else None,
                    amount(*args, **kwargs) if amount else None,
                )
                return self.perform(act, lambda: fn(*args, **kwargs))

            call.__name__ = getattr(fn, "__name__", "guarded")
            call.__doc__ = fn.__doc__
            return call

        return wrap

    def report_violation(self, action: Action, decision: Decision, reason: str) -> None:
        """Record and alert an action that happened outside the guard's control (adapters
        call this when they detect one). The receipt says "failed" with code "bypassed"."""
        bypass = Decision(action, "deny", "bypassed", f"{reason}: {decision.reason}")
        self._record(action, "failed", bypass)
        self._emit("bypassed", action, "bypassed", bypass.reason)

    # -- receipts and events -----------------------------------------------------------------

    def _record(self, action: Action, outcome: str, decision: Decision, *, confirmed_by: Optional[Dict[str, str]] = None, evidence: Optional[List[Dict[str, str]]] = None, error: Optional[str] = None) -> str:
        detail: Dict[str, Any] = {"resource": action.resource}
        if action.target:
            detail["target"] = action.target[:200]
        if action.amount:
            detail["amount"] = action.amount
        if decision.code:
            detail["code"] = decision.code
        if decision.reason and outcome != "done":
            detail["reason"] = decision.reason[:300]
        if error:
            detail["error"] = error
        detail.update({k: v for k, v in action.detail.items() if k not in detail})
        payload: Dict[str, Any] = {"action": action.scope, "outcome": outcome, "grant": self._grant_ref, "detail": detail}
        if confirmed_by:
            try:
                validate_counterparty(confirmed_by, "confirmed_by")
                payload["confirmed_by"] = confirmed_by
            except AvowError:
                detail["approved_by"] = str(confirmed_by.get("value", ""))[:100]
        if evidence:
            payload["evidence"] = evidence
        return self.log.append(payload, self._signer, now=int(self._clock()))

    def add_listener(self, handler: EventHandler) -> None:
        """Also send every event to `handler` (MonitorLink uses this)."""
        self._listeners.append(handler)

    def _emit(self, kind: str, action: Optional[Action], code: Optional[str], reason: str) -> None:
        handlers = ([self._on_event] if self._on_event else []) + list(self._listeners)
        if not handlers:
            return
        event = {
            "type": kind,
            "agent": self.card.get("sub"),
            "agent_name": self.card.get("name"),
            "action": action.scope if action else None,
            "target": action.target if action else None,
            "code": code,
            "reason": reason,
            "at": int(self._clock()),
        }
        for h in handlers:
            try:
                h(event)
            except Exception:
                pass  # an alert channel failing must never let an action through or crash the agent
