"""Receipt hash chains (§8) (mirrors receipts.ts)."""
from __future__ import annotations

from typing import Any, Dict, Optional, Sequence

from .constants import TYP
from .errors import to_avow_error
from .hash import hash
from .types import KeyResolver, ReceiptChainResult
from .verify import verify


def verify_receipt_chain(
    receipts: Sequence[str], resolve_key: KeyResolver, now: Optional[float] = None
) -> ReceiptChainResult:
    """Verifies a run of consecutive receipts from one log (§8): every signature, one
    ``log``, ``seq`` increasing by 1 and each ``prev`` equal to the hash of the receipt
    before it. The run may start mid-log; a run starting at seq 1 must have no prev."""
    if not isinstance(receipts, (list, tuple)) or len(receipts) == 0:
        return ReceiptChainResult(ok=False, broken_at=0, code="chain_empty", reason="no receipts were given")
    previous: Optional[Dict[str, Any]] = None
    previous_hash = ""
    for i, jws in enumerate(receipts):
        try:
            payload = verify(jws, resolve_key, now=now, expect_typ=TYP["receipt"])["payload"]
        except Exception as err:
            e = to_avow_error(err)
            return ReceiptChainResult(ok=False, broken_at=i, code=e.code, reason=f"receipt[{i}]: {e.message}")
        if previous is not None:
            if payload["log"] != previous["log"]:
                return ReceiptChainResult(
                    ok=False, broken_at=i, code="log_mismatch",
                    reason=f"receipt[{i}] is in log {payload['log']}, not {previous['log']}",
                )
            if payload["seq"] != previous["seq"] + 1:
                return ReceiptChainResult(
                    ok=False, broken_at=i, code="seq_gap",
                    reason=f"receipt[{i}] has seq {payload['seq']}, expected {previous['seq'] + 1}: "
                    "a receipt is missing or out of order",
                )
            if payload.get("prev") != previous_hash:
                return ReceiptChainResult(
                    ok=False, broken_at=i, code="prev_mismatch",
                    reason=f"receipt[{i}].prev does not match the hash of receipt[{i - 1}]: "
                    "the earlier receipt was changed or replaced",
                )
        previous = payload
        previous_hash = hash(jws)
    return ReceiptChainResult(ok=True, head=previous_hash)
