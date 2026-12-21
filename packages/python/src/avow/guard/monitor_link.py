"""Connects an ActionGuard to Avow Monitor.

    link = MonitorLink(guard, "https://monitor.example.com", token=os.environ["AVOW_MONITOR_INGEST_TOKEN"])
    link.start()

Every few seconds (and right after a blocked action) it sends the guard's new signed receipts
and a few events, and applies the dashboard's Stop / Resume switch. If the monitor cannot be
reached, the agent keeps working under its rules and the receipts are sent later.
"""
from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Tuple

from .. import decode
from .core import ActionGuard

FORWARD = ("stopped", "limit_near", "needs_approval", "approved")
WAKE = ("blocked", "rejected", "bypassed", "failed", "stopped", "needs_approval")
REMOTE_PREFIX = "stopped from Avow Monitor"

Post = Callable[[str, Dict[str, Any], Dict[str, str], float], Tuple[int, Dict[str, Any]]]


def _urllib_post(url: str, body: Dict[str, Any], headers: Dict[str, str], timeout: float) -> Tuple[int, Dict[str, Any]]:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST", headers={"Content-Type": "application/json", **headers})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except ValueError:
            return e.code, {}


class MonitorLink:
    def __init__(self, guard: ActionGuard, url: str, token: str, interval: float = 5.0, timeout: float = 10.0, post: Optional[Post] = None):
        self.guard = guard
        self.url = url.rstrip("/") + "/api/v1/sync"
        self._headers = {"Authorization": f"Bearer {token}"}
        self.interval, self.timeout = interval, timeout
        self._post = post or _urllib_post
        self._events: List[Dict[str, Any]] = []
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._halt = threading.Event()
        self._head: Optional[int] = None
        self._remote_stop = False
        self.last_error: Optional[str] = None
        self.last_ok: Optional[float] = None
        guard.add_listener(self._on_event)

    def _on_event(self, e: Dict[str, Any]) -> None:
        if e.get("type") in FORWARD:
            with self._lock:
                self._events.append(e)
                del self._events[:-1000]
        if e.get("type") in WAKE:
            self._wake.set()

    def _pending(self) -> List[str]:
        """Receipts after the monitor's head, oldest first (at most 1000)."""
        out: List[str] = []
        for jws in reversed(self.guard.log.receipts):
            p = decode(jws)["payload"]
            if p.get("log") != self.guard.card.get("sub") or p.get("seq", 0) <= (self._head or 0):
                break
            out.append(jws)
        out.reverse()
        return out[:1000]

    def sync_once(self) -> bool:
        """One exchange with the monitor. Returns True when the monitor accepted it."""
        first = self._head is None
        with self._lock:
            events = list(self._events)
        body = {
            "card": self.guard.card_jws,
            "receipts": [] if first else self._pending(),
            "events": events,
            "stopped": self.guard.stopped,
        }
        try:
            status, resp = self._post(self.url, body, self._headers, self.timeout)
        except Exception as e:  # offline: keep everything and try again
            self.last_error = f"{type(e).__name__}: {e}"[:300]
            return False
        if status != 200:
            self.last_error = f"{status} {resp.get('error', '')}: {resp.get('detail', '')}"[:300]
            return False
        self.last_error, self.last_ok = None, time.time()
        with self._lock:
            del self._events[: len(events)]
        self._head = int(resp.get("head_seq") or 0)
        self._apply(resp.get("stop"))
        if first:
            return self.sync_once()  # now send what the monitor does not have yet
        return True

    def _apply(self, reason: Optional[str]) -> None:
        if reason and not self.guard.stopped:
            self.guard.stop(f"{REMOTE_PREFIX}: {reason}")
            self._remote_stop = True
        elif not reason and self._remote_stop and self.guard.stopped:
            self.guard.resume()
            self._remote_stop = False

    def start(self) -> "MonitorLink":
        def loop() -> None:
            while not self._halt.is_set():
                try:
                    self.sync_once()
                except Exception as e:
                    self.last_error = f"{type(e).__name__}: {e}"[:300]
                self._wake.wait(self.interval)
                self._wake.clear()

        threading.Thread(target=loop, name="avow-monitor-link", daemon=True).start()
        return self

    def close(self, flush: bool = True) -> None:
        """Stop the background thread; by default send what is left first."""
        self._halt.set()
        self._wake.set()
        if flush:
            try:
                self.sync_once()
            except Exception:
                pass
