"""A local, append-only log of signed Avow Receipts (§8): one receipt JWS per line.
Each receipt is chained to the one before it (seq + prev hash), so removing, editing or
reordering a line is detected by verify()."""
from __future__ import annotations

import os
import threading
from typing import Any, Callable, Dict, List, Mapping, Optional

from .. import create_receipt, decode, verify_receipt_chain


class ReceiptLog:
    """path=None keeps receipts in memory only (tests, short runs)."""

    def __init__(self, path: Optional[str] = None):
        self.path = path
        self._lock = threading.Lock()
        self._items: List[str] = []
        if path and os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                self._items = [line.strip() for line in f if line.strip()]

    def __len__(self) -> int:
        return len(self._items)

    @property
    def receipts(self) -> List[str]:
        return list(self._items)

    @property
    def last(self) -> Optional[str]:
        return self._items[-1] if self._items else None

    def append(self, payload: Dict[str, Any], signer: Mapping[str, Any], now: Optional[int] = None) -> str:
        with self._lock:
            body = dict(payload)
            if now is not None:
                body.setdefault("iat", now)
            prev = self._items[-1] if self._items else None
            if prev is not None and decode(prev)["payload"].get("log") != signer.get("iss"):
                prev = None  # a different agent's log: start a new chain
            jws = create_receipt(body, signer, prev) if prev is not None else create_receipt(body, signer)
            self._items.append(jws)
            if self.path:
                d = os.path.dirname(os.path.abspath(self.path))
                os.makedirs(d, exist_ok=True)
                with open(self.path, "a", encoding="utf-8") as f:
                    f.write(jws + "\n")
                    f.flush()
                    os.fsync(f.fileno())
            return jws

    def entries(self) -> List[Dict[str, Any]]:
        """Decoded payloads, oldest first (not verified: use verify() for that)."""
        return [decode(j)["payload"] for j in self._items]

    def verify(self, resolve_key: Callable[[str, str], Optional[Dict[str, Any]]], now: Optional[int] = None):
        """Checks every signature and the hash chain. Returns the SDK's ReceiptChainResult."""
        return verify_receipt_chain(self._items, resolve_key, now=now)
