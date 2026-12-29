"""A local, append-only log of signed Avow Receipts (§8): one receipt JWS per line.
Each receipt is chained to the one before it (seq + prev hash), so removing, editing or
reordering a line is detected by verify()."""
from __future__ import annotations

import csv
import os
import threading
import time
from typing import IO, Any, Callable, Dict, List, Mapping, Optional, Union

from .. import create_receipt, decode, verify_receipt_chain


def _csv_cell(value: Any) -> str:
    text = "" if value is None else str(value)
    # A cell starting with one of these is a formula to Excel and Sheets (CSV injection).
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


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

    def export_csv(
        self,
        path_or_file: Union[str, os.PathLike, IO[str]],
        resolve_key: Optional[Callable[[str, str], Optional[Dict[str, Any]]]] = None,
    ) -> None:
        """Writes one row per receipt, oldest first.

        Nothing is verified unless `resolve_key` is given: then the chain is checked once with
        verify_receipt_chain and the `verified` column says whether it held.
        """
        verified = "" if resolve_key is None else ("yes" if verify_receipt_chain(self._items, resolve_key).ok else "no")
        out = path_or_file if hasattr(path_or_file, "write") else open(path_or_file, "w", encoding="utf-8", newline="")
        try:
            writer = csv.writer(out, lineterminator="\n")  # type: ignore[arg-type]
            writer.writerow(["time", "action", "outcome", "code", "reason", "target", "seq", "confirmed", "verified"])
            for jws in self._items:
                p = decode(jws)["payload"]
                d = p.get("detail") or {}
                writer.writerow([
                    time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(int(p.get("iat", 0)))),
                    _csv_cell(p.get("action")),
                    _csv_cell(p.get("outcome")),
                    _csv_cell(d.get("code")),
                    _csv_cell(d.get("reason")),
                    _csv_cell(d.get("target")),
                    p.get("seq"),
                    bool(p.get("confirmed_by") or d.get("approved_by")),
                    verified,
                ])
        finally:
            if out is not path_or_file:
                out.close()
