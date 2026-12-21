"""Event handlers for ActionGuard(on_event=...). Each one takes an event dict:
{"type", "agent", "agent_name", "action", "target", "code", "reason", "at"}.
Handlers run in the agent's thread; slow channels should queue (see fan_out(..., background=True))."""
from __future__ import annotations

import json
import queue
import smtplib
import threading
import urllib.request
from email.message import EmailMessage
from typing import Any, Callable, Dict, Iterable, Optional

Event = Dict[str, Any]
Handler = Callable[[Event], None]

ALERT_TYPES = ("bypassed", "blocked", "rejected", "failed", "stopped", "limit_near", "needs_approval")


def text_of(event: Event) -> str:
    who = event.get("agent_name") or event.get("agent")
    what = event.get("action") or ""
    target = f" ({event['target']})" if event.get("target") else ""
    why = f": {event['reason']}" if event.get("reason") else ""
    return f"[Avow] {who} {event.get('type')} {what}{target}{why}".strip()


def only(types: Iterable[str], handler: Handler) -> Handler:
    """Pass only these event types on (for example only(("blocked","stopped"), email))."""
    wanted = set(types)
    return lambda e: handler(e) if e.get("type") in wanted else None


def fan_out(*handlers: Handler, background: bool = False) -> Handler:
    """Send each event to every handler. background=True delivers on a worker thread so a
    slow mail server never delays the agent."""

    def deliver(e: Event) -> None:
        for h in handlers:
            try:
                h(e)
            except Exception:
                pass

    if not background:
        return deliver
    q: "queue.Queue[Event]" = queue.Queue()

    def worker() -> None:
        while True:
            deliver(q.get())

    threading.Thread(target=worker, name="avow-alerts", daemon=True).start()
    return q.put


def webhook_alert(url: str, headers: Optional[Dict[str, str]] = None, timeout: float = 5.0, body: Optional[Callable[[Event], Dict[str, Any]]] = None) -> Handler:
    """POSTs JSON to a URL: a dashboard, Slack/Teams incoming webhook, or a WhatsApp sender
    (pass `body` to shape the JSON your WhatsApp provider expects; the default sends
    {"text": ..., "event": ...})."""

    def send(e: Event) -> None:
        payload = body(e) if body else {"text": text_of(e), "event": e}
        req = urllib.request.Request(url, data=json.dumps(payload).encode(), method="POST", headers={"Content-Type": "application/json", **(headers or {})})
        urllib.request.urlopen(req, timeout=timeout).close()

    return send


def email_alert(host: str, port: int, sender: str, to: Iterable[str], username: Optional[str] = None, password: Optional[str] = None, starttls: bool = True, timeout: float = 10.0) -> Handler:
    """Sends one email per event over SMTP. Read the password from the environment or a
    secret store, never from code."""
    recipients = list(to)

    def send(e: Event) -> None:
        msg = EmailMessage()
        msg["Subject"] = text_of(e)[:150]
        msg["From"] = sender
        msg["To"] = ", ".join(recipients)
        msg.set_content(text_of(e) + "\n\n" + json.dumps(e, indent=2))
        with smtplib.SMTP(host, port, timeout=timeout) as s:
            if starttls:
                s.starttls()
            if username:
                s.login(username, password or "")
            s.send_message(msg)

    return send
