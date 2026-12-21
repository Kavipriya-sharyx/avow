"""Email alerts for Avow Monitor: one summary email per batch of alerts, so a busy agent does
not flood the inbox. Urgent alerts (bypassed, chain broken, stopped) go out at the next check;
others at most every `quiet_seconds`."""
from __future__ import annotations

import smtplib
import ssl
import threading
import time
from email.message import EmailMessage
from typing import Any, Callable, Dict, List, Optional

from .core import ALERT_TYPES, URGENT_TYPES
from .store import MonitorStore

LABELS = {
    "blocked": "Blocked",
    "rejected": "Not approved",
    "bypassed": "Went around the guard",
    "failed": "Failed",
    "stopped": "Agent stopped",
    "limit_near": "Daily limit nearly used",
    "chain_broken": "Record tampered or missing",
    "needs_approval": "Waiting for approval",
}


def compose(events: List[Dict[str, Any]], dashboard_url: Optional[str] = None) -> EmailMessage:
    urgent = [e for e in events if e["type"] in URGENT_TYPES]
    agents = sorted({e.get("agent_name") or e.get("agent") or "?" for e in events})
    head = LABELS.get((urgent or events)[0]["type"], "Alert")
    subject = f"[Avow] {head}: {', '.join(agents)[:80]}" if len(events) == 1 else f"[Avow] {len(events)} alerts ({len(urgent)} urgent): {', '.join(agents)[:70]}"
    lines = []
    for e in events:
        when = time.strftime("%d %b %H:%M", time.localtime(e["at"]))
        what = " ".join(x for x in (e.get("action"), f"({e['target']})" if e.get("target") else None) if x)
        why = f": {e['reason']}" if e.get("reason") else ""
        lines.append(f"{when}  {LABELS.get(e['type'], e['type'])}  {e.get('agent_name') or e.get('agent') or ''}  {what}{why}")
    body = "\n".join(lines)
    if dashboard_url:
        body += f"\n\nOpen the dashboard: {dashboard_url}"
    body += "\n\nSent by Avow Monitor."
    msg = EmailMessage()
    msg["Subject"] = subject
    msg.set_content(body)
    return msg


class Mailer:
    def __init__(
        self,
        store: MonitorStore,
        *,
        host: str,
        port: int,
        sender: str,
        to: List[str],
        username: Optional[str] = None,
        password: Optional[str] = None,
        security: str = "starttls",  # "starttls", "ssl" or "none"
        dashboard_url: Optional[str] = None,
        check_seconds: int = 30,
        quiet_seconds: int = 300,
        send: Optional[Callable[[EmailMessage], None]] = None,
        clock: Callable[[], float] = time.time,
    ):
        self.store = store
        self.host, self.port, self.sender, self.to = host, port, sender, to
        self.username, self.password, self.security = username, password, security
        self.dashboard_url = dashboard_url
        self.check_seconds, self.quiet_seconds = check_seconds, quiet_seconds
        self._send = send or self._smtp
        self.clock = clock
        self._last = 0.0
        self.last_error: Optional[str] = None

    def _smtp(self, msg: EmailMessage) -> None:
        if self.security == "ssl":
            s = smtplib.SMTP_SSL(self.host, self.port, timeout=20, context=ssl.create_default_context())
        else:
            s = smtplib.SMTP(self.host, self.port, timeout=20)
        with s:
            if self.security == "starttls":
                s.starttls(context=ssl.create_default_context())
            if self.username:
                s.login(self.username, self.password or "")
            s.send_message(msg)

    def tick(self) -> int:
        """Send one summary email if it is time. Returns the number of alerts sent."""
        events = self.store.unemailed(list(ALERT_TYPES))
        if not events:
            return 0
        now = self.clock()
        if not any(e["type"] in URGENT_TYPES for e in events) and now - self._last < self.quiet_seconds:
            return 0
        events = events[:200]
        msg = compose(events, self.dashboard_url)
        msg["From"] = self.sender
        msg["To"] = ", ".join(self.to)
        try:
            self._send(msg)
        except Exception as e:  # keep the alerts and try again at the next check
            self.last_error = f"{type(e).__name__}: {e}"[:300]
            return 0
        self.last_error = None
        self._last = now
        self.store.mark_emailed([e["id"] for e in events])
        return len(events)

    def start(self) -> None:
        def loop() -> None:
            while True:
                try:
                    self.tick()
                except Exception:
                    pass
                time.sleep(self.check_seconds)

        threading.Thread(target=loop, name="avow-monitor-mailer", daemon=True).start()
