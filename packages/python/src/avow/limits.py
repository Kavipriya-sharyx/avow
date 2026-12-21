"""Grant limits (§6.3): hours, lists, amounts and contact limits (mirrors limits.ts)."""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional

from .countries import calling_code_countries
from .encoding import is_number, js_json

try:  # Python 3.9+
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None  # type: ignore

DAY = 24 * 60
_CLOCK = re.compile(r"([01][0-9]|2[0-4]):([0-5][0-9])")
_MISSING = object()


def _zone(tz: str) -> Any:
    if not isinstance(tz, str) or not tz or ZoneInfo is None:
        raise ValueError("no such time zone")
    return ZoneInfo(tz)


def _parse_clock(text: Any, allow24: bool) -> int:
    m = _CLOCK.fullmatch(text) if isinstance(text, str) else None
    if not m:
        raise ValueError(f'time {js_json(text) if _jsonable(text) else text!r} must be "HH:MM" (24-hour)')
    minutes = int(m.group(1)) * 60 + int(m.group(2))
    if minutes > DAY or (minutes == DAY and not allow24):
        raise ValueError(f"time {js_json(text)} is out of range")
    return minutes


def _jsonable(v: Any) -> bool:
    try:
        js_json(v)
        return True
    except Exception:
        return False


def parse_hours(h: Dict[str, Any]) -> Dict[str, Any]:
    """Validates an hours limit and returns its window in minutes after local midnight."""
    tz = h.get("tz")
    if not isinstance(tz, str):
        raise ValueError('tz must be an IANA time zone such as "Asia/Kolkata"')
    try:
        _zone(tz)
    except Exception:
        raise ValueError(f"tz {js_json(tz)} is not a known IANA time zone") from None
    start = _parse_clock(h.get("from"), False)
    end = _parse_clock(h.get("to"), True)
    if start == end:
        raise ValueError('"from" and "to" must differ')
    return {"tz": tz, "from": start, "to": end}


def _mask(h: Dict[str, Any]) -> List[bool]:
    p = parse_hours(h)
    start, end = p["from"], p["to"]
    if start < end:
        return [start <= i < end for i in range(DAY)]
    return [i >= start or i < end for i in range(DAY)]


def local_minutes(unix_seconds: float, tz: str) -> int:
    """Local minute of day for a Unix time in a time zone."""
    dt = datetime.fromtimestamp(unix_seconds, _zone(tz))
    return (dt.hour % 24) * 60 + dt.minute


def within_hours(unix_seconds: float, h: Dict[str, Any]) -> bool:
    """Is ``unix_seconds`` inside the window? ``from`` is inclusive, ``to`` is exclusive."""
    return _mask(h)[local_minutes(unix_seconds, h["tz"])] is True


def _hours_narrower(child: Dict[str, Any], parent: Dict[str, Any]) -> Optional[str]:
    if child.get("tz") != parent.get("tz"):
        return (
            f"hours use time zone {child.get('tz')} but the parent uses {parent.get('tz')}; "
            "a delegated grant must use the same time zone"
        )
    c = _mask(child)
    p = _mask(parent)
    if all((not on) or p[i] for i, on in enumerate(c)):
        return None
    return f"hours {child.get('from')}-{child.get('to')} are outside the parent's {parent.get('from')}-{parent.get('to')}"


def _js_str(v: Any) -> str:
    """String(v) for template literals."""
    if v is _MISSING:
        return "undefined"
    if v is None:
        return "null"
    if v is True:
        return "true"
    if v is False:
        return "false"
    if is_number(v):
        return js_json(v)
    return str(v)


def _ref_key(r: Dict[str, Any]) -> str:
    def part(k: str) -> str:
        v = r.get(k)
        return "" if v is None else _js_str(v)

    return f"{_js_str(r.get('type', _MISSING))}|{part('value')}|{part('hash')}"


def _is_set(v: Any) -> bool:
    return v is not _MISSING and v is not None


def _list_narrower(name: str, child: List[Any], parent: List[Any]) -> Optional[str]:
    extra = [x for x in child if x not in parent]
    if extra:
        return f"{name} adds {', '.join(js_json(x) for x in extra)} not allowed by the parent"
    return None


def _amount_narrower(child: Dict[str, Any], parent: Dict[str, Any]) -> Optional[str]:
    if child.get("currency") != parent.get("currency"):
        return f"max_amount currency {child.get('currency')} differs from the parent's {parent.get('currency')}"
    if child["value"] > parent["value"]:
        return f"max_amount {_js_str(child['value'])} is higher than the parent's {_js_str(parent['value'])}"
    return None


def _per_person_narrower(child: Dict[str, Any], parent: Dict[str, Any]) -> Optional[str]:
    if child["count"] > parent["count"]:
        return f"max_contacts_per_person count {_js_str(child['count'])} is higher than the parent's {_js_str(parent['count'])}"
    if child["days"] < parent["days"]:
        return f"max_contacts_per_person days {_js_str(child['days'])} is shorter than the parent's {_js_str(parent['days'])}"
    return None


def limits_widening(child: Optional[Dict[str, Any]] = None, parent: Optional[Dict[str, Any]] = None) -> Optional[str]:
    """Checks that every limit in ``child`` is at least as strict as in ``parent`` (§6.3).

    A limit the child leaves out is inherited from the parent (see ``merge_limits``),
    so omission never widens. ``None`` means unrestricted, so a child may not set
    None where the parent restricts. Returns a reason when a limit is looser.
    """
    child = {} if child is None else child
    parent = {} if parent is None else parent
    keys = list(child) + [k for k in parent if k not in child]
    for key in keys:
        c = child.get(key, _MISSING)
        p = parent.get(key, _MISSING)
        if c is None and _is_set(p):
            return f'limit "{key}" is null (unrestricted), but the parent restricts it'
        if not _is_set(c) or not _is_set(p):
            continue  # child unset: inherits; parent unset: unrestricted
        if key in ("purposes", "channels", "countries"):
            reason = _list_narrower(key, c, p)
        elif key == "counterparties":
            reason = _list_narrower(key, [_ref_key(x) for x in c], [_ref_key(x) for x in p])
        elif key == "hours":
            reason = _hours_narrower(c, p)
        elif key == "max_amount":
            reason = _amount_narrower(c, p)
        elif key == "max_contacts_per_day":
            reason = f"max_contacts_per_day {_js_str(c)} is higher than the parent's {_js_str(p)}" if c > p else None
        elif key == "max_contacts_per_person":
            reason = _per_person_narrower(c, p)
        else:
            # Limits this version does not understand cannot be compared, so they must not change.
            reason = None if js_json(c) == js_json(p) else f'limit "{key}" differs from the parent and cannot be compared'
        if reason:
            return reason
    return None


def merge_limits(parent: Optional[Dict[str, Any]] = None, child: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Effective limits of a delegated grant: the child's limits, inheriting any the child
    leaves unset. Unset (None) limits are left out of the result."""
    out: Dict[str, Any] = {}
    for source in (parent or {}, child or {}):
        for key, value in source.items():
            if value is not None:
                out[key] = value
    return out


def contact_allowed(history: Iterable[float], limit: Optional[Dict[str, Any]], now: float) -> bool:
    """Stateful check for ``max_contacts_per_person`` (§6.3).

    ``history`` holds the Unix times of earlier contacts with this one person.
    Returns True when one more contact at ``now`` stays within the limit: fewer
    than ``count`` earlier contacts in the window (now - days * 86400, now].
    A None limit allows the contact.
    """
    if limit is None:
        return True
    days, count = limit.get("days"), limit.get("count")
    if not is_number(days) or not is_number(count):
        return False
    since = now - days * 86400
    return len([t for t in history if since < t <= now]) < count


def countries_of(to: Dict[str, Any]) -> Optional[List[str]]:
    """Country candidates for a counterparty, from its phone number. None when unknown."""
    if to.get("type") not in ("tel", "whatsapp") or not to.get("value"):
        return None
    return calling_code_countries(to["value"])


def same_counterparty(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    return _ref_key(a) == _ref_key(b)
