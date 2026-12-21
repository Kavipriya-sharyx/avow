"""Payload validation for every Avow object type (mirrors validate.ts)."""
from __future__ import annotations

import re
from typing import Any, Callable, Dict, List, Optional, NoReturn

from .constants import (
    BASES,
    CARD_KINDS,
    COUNTERPARTY_TYPES,
    MAX_DISPLAY_LENGTH,
    OUTCOMES,
    PURPOSES,
    SUPPORTED_VERSIONS,
    TYP,
)
from .encoding import is_integer, is_number, js_json
from .errors import AvowError
from .hash import is_hash
from .ids import is_avow_id, parse_avow_id
from .limits import parse_hours
from .scopes import is_valid_scope

Obj = Dict[str, Any]
_MISSING = object()


def _show(v: Any) -> str:
    """JSON.stringify(v) for messages."""
    if v is _MISSING:
        return "undefined"
    try:
        return js_json(v)
    except Exception:
        return repr(v)


def _fail(path: str, message: str) -> NoReturn:
    raise AvowError("invalid_payload", f"{path} {message}")


def _is_object(v: Any) -> bool:
    return isinstance(v, dict)


def _is_array(v: Any) -> bool:
    return isinstance(v, (list, tuple))


def _require_string(p: Obj, key: str, path: str) -> str:
    v = p.get(key)
    if not isinstance(v, str) or len(v) == 0:
        _fail(f"{path}.{key}", "is required and must be a non-empty string")
    return v


def _optional_string(p: Obj, key: str, path: str) -> None:
    if key in p and not isinstance(p[key], str):
        _fail(f"{path}.{key}", "must be a string")


def _require_avow_id(p: Obj, key: str, path: str) -> str:
    v = p.get(key, _MISSING)
    if not is_avow_id(v):
        _fail(f"{path}.{key}", f'must be an Avow ID like "avow:example.com:agent:name" (got {_show(v)})')
    return v


def _optional_hash(p: Obj, key: str, path: str, allow_null: bool = False) -> None:
    if key not in p:
        return
    v = p[key]
    if allow_null and v is None:
        return
    if not is_hash(v):
        _fail(f"{path}.{key}", f'must be a hash "sha256:<base64url>" (got {_show(v)})')


def _require_hash(p: Obj, key: str, path: str) -> None:
    if key not in p:
        _fail(f"{path}.{key}", "is required")
    _optional_hash(p, key, path)


def _is_unix_time(v: Any) -> bool:
    return is_integer(v) and v >= 0


def _string_array(v: Any, path: str, check: Optional[Callable[[str], bool]] = None, hint: Optional[str] = None) -> List[str]:
    if not _is_array(v):
        _fail(path, "must be an array of strings")
    for i, item in enumerate(v):
        if not isinstance(item, str):
            _fail(f"{path}[{i}]", "must be a string")
        if check is not None and not check(item):
            _fail(f"{path}[{i}]", f"{_show(item)} is not valid{'; ' + hint if hint else ''}")
    return list(v)


def _is_purpose(s: Any) -> bool:
    return isinstance(s, str) and s in PURPOSES


_PURPOSE_HINT = "expected one of: " + ", ".join(PURPOSES)
_SCOPE_HINT = 'scopes are dotted verbs such as "message.send", "data.read:patients" or "booking.*"'
_COUNTRY = re.compile(r"[A-Z]{2}")
_CURRENCY = re.compile(r"[A-Z]{3}")
_URL = re.compile(r"https?://\S+")


def validate_counterparty(v: Any, path: str) -> None:
    if not _is_object(v):
        _fail(path, 'must be an object like {"type": "tel", "value": "+15550100"}')
    if not (isinstance(v.get("type"), str) and v["type"] in COUNTERPARTY_TYPES):
        _fail(f"{path}.type", "must be one of: " + ", ".join(COUNTERPARTY_TYPES))
    has_value = isinstance(v.get("value"), str) and len(v["value"]) > 0
    has_hash = "hash" in v
    if has_value == has_hash:
        _fail(path, 'must have exactly one of "value" or "hash"')
    if has_hash and not is_hash(v["hash"]):
        _fail(f"{path}.hash", 'must be a hash "sha256:<base64url>"')
    if v["type"] == "avow" and has_value and not is_avow_id(v["value"]):
        _fail(f"{path}.value", "must be an Avow ID")


def _validate_common(p: Obj, path: str, require_exp: bool) -> None:
    v = p.get("v", _MISSING)
    if not (isinstance(v, str) and v in SUPPORTED_VERSIONS):
        raise AvowError(
            "bad_version",
            f"{path}.v must be one of {', '.join(js_json(x) for x in SUPPORTED_VERSIONS)} (got {_show(v)})",
        )
    _require_avow_id(p, "iss", path)
    if not _is_unix_time(p.get("iat")):
        _fail(f"{path}.iat", "must be a Unix time in seconds (integer)")
    if "exp" in p and not _is_unix_time(p["exp"]):
        _fail(f"{path}.exp", "must be a Unix time in seconds (integer)")
    if require_exp and "exp" not in p:
        raise AvowError("missing_exp", f"{path}.exp is required for this object type")
    if "exp" in p and p["exp"] <= p["iat"]:
        _fail(f"{path}.exp", "must be later than iat")
    _require_string(p, "jti", path)
    if "display" in p:
        if not isinstance(p["display"], str):
            _fail(f"{path}.display", "must be a string")
        if len(p["display"]) > MAX_DISPLAY_LENGTH:
            _fail(f"{path}.display", f"must be at most {MAX_DISPLAY_LENGTH} characters")


def _validate_jwk_set(v: Any, path: str) -> None:
    if not _is_object(v) or not _is_array(v.get("keys")):
        _fail(path, 'must be a JWK set {"keys": [...]}')
    for i, k in enumerate(v["keys"]):
        p = f"{path}.keys[{i}]"
        if not _is_object(k):
            _fail(p, "must be a JWK object")
        if k.get("kty") != "OKP" or k.get("crv") != "Ed25519" or not isinstance(k.get("x"), str):
            _fail(p, 'must be an Ed25519 public key (kty "OKP", crv "Ed25519")')
        if "d" in k:
            _fail(p, 'contains a private key ("d"); publish only public keys')


def validate_limits(v: Any, path: str) -> None:
    if not _is_object(v):
        _fail(path, "must be an object")

    def nullable(key: str, check: Callable[[Any, str], None]) -> None:
        x = v.get(key)
        if x is None:
            return
        check(x, f"{path}.{key}")

    nullable("purposes", lambda x, p: _string_array(x, p, _is_purpose, _PURPOSE_HINT))
    nullable("channels", lambda x, p: _string_array(x, p))
    nullable(
        "countries",
        lambda x, p: _string_array(x, p, lambda s: _COUNTRY.fullmatch(s) is not None, 'use ISO 3166-1 alpha-2 codes like "IN"'),
    )

    def hours(x: Any, p: str) -> None:
        if not _is_object(x):
            _fail(p, 'must be {"tz", "from", "to"}')
        try:
            parse_hours(x)
        except ValueError as e:
            _fail(p, str(e))

    nullable("hours", hours)

    def max_amount(x: Any, p: str) -> None:
        if (
            not _is_object(x)
            or not is_number(x.get("value"))
            or x["value"] < 0
            or not isinstance(x.get("currency"), str)
            or not _CURRENCY.fullmatch(x["currency"])
        ):
            _fail(p, 'must be {"value": <non-negative number>, "currency": "<ISO 4217 code>"}')

    nullable("max_amount", max_amount)

    def per_day(x: Any, p: str) -> None:
        if not is_integer(x) or x < 0:
            _fail(p, "must be a non-negative integer")

    nullable("max_contacts_per_day", per_day)

    def per_person(x: Any, p: str) -> None:
        if (
            not _is_object(x)
            or not is_integer(x.get("count"))
            or x["count"] < 0
            or not is_integer(x.get("days"))
            or x["days"] < 1
        ):
            _fail(p, 'must be {"count": <integer >= 0>, "days": <integer >= 1>}, e.g. {"count": 2, "days": 7}')

    nullable("max_contacts_per_person", per_person)

    def counterparties(x: Any, p: str) -> None:
        if not _is_array(x):
            _fail(p, "must be an array of counterparty references")
        for i, c in enumerate(x):
            validate_counterparty(c, f"{p}[{i}]")

    nullable("counterparties", counterparties)


def _validate_card(p: Obj) -> None:
    path = "card"
    _validate_common(p, path, False)
    sub = _require_avow_id(p, "sub", path)
    kind = p.get("kind")
    if not (isinstance(kind, str) and kind in CARD_KINDS):
        _fail(f"{path}.kind", 'must be "agent" or "machine"')
    if parse_avow_id(sub)["kind"] != kind:
        _fail(f"{path}.sub", f'must be an Avow ID of kind "{kind}"')
    if parse_avow_id(sub)["domain"] != parse_avow_id(p["iss"])["domain"]:
        _fail(f"{path}.sub", "must be on the same domain as the operator that signs the card (iss)")
    _require_string(p, "name", path)
    _optional_string(p, "description", path)
    if not _is_object(p.get("operator")):
        _fail(f"{path}.operator", 'is required: {"id": "<operator org Avow ID>", "name": ...}')
    _require_avow_id(p["operator"], "id", f"{path}.operator")
    if p["operator"]["id"] != p["iss"]:
        _fail(f"{path}.operator.id", "must equal iss: a card is signed by its operator")
    if "principal" in p:
        if not _is_object(p["principal"]):
            _fail(f"{path}.principal", "must be an object")
        _require_avow_id(p["principal"], "id", f"{path}.principal")
    if not isinstance(p.get("ai"), bool):
        _fail(f"{path}.ai", "is required and must be a boolean (AI disclosure is mandatory)")
    _optional_hash(p, "instructions_hash", path)
    if "channels" in p:
        if not _is_array(p["channels"]):
            _fail(f"{path}.channels", "must be an array")
        for i, c in enumerate(p["channels"]):
            if not _is_object(c) or not isinstance(c.get("type"), str):
                _fail(f"{path}.channels[{i}]", 'must be an object with a "type"')
    _string_array(p.get("purposes"), f"{path}.purposes", _is_purpose, _PURPOSE_HINT)
    _string_array(p.get("max_scopes"), f"{path}.max_scopes", is_valid_scope, _SCOPE_HINT)
    if "keys" in p:
        _validate_jwk_set(p["keys"], f"{path}.keys")
    if "tools" in p:
        _validate_tools(p["tools"], f"{path}.tools")


def _validate_tools(v: Any, path: str) -> None:
    if not _is_array(v):
        _fail(path, 'must be an array of {"name", "description_hash", "server"?}')
    for i, t in enumerate(v):
        p = f"{path}[{i}]"
        if not _is_object(t):
            _fail(p, "must be an object")
        _require_string(t, "name", p)
        if not is_hash(t.get("description_hash")):
            _fail(f"{p}.description_hash", 'must be a hash "sha256:<base64url>" from tool_description_hash()')
        if "server" in t:
            s = t["server"]
            if not isinstance(s, str) or not (is_avow_id(s) or _URL.fullmatch(s)):
                _fail(f"{p}.server", "must be an http(s) URL or an Avow ID")


def _validate_intent(p: Obj) -> None:
    path = "intent"
    _validate_common(p, path, True)
    validate_counterparty(p.get("to"), f"{path}.to")
    if not _is_purpose(p.get("purpose")):
        _fail(f"{path}.purpose", f"{_show(p.get('purpose', _MISSING))} is not a purpose code; {_PURPOSE_HINT}")
    _optional_string(p, "purpose_text", path)
    if "on_behalf_of" in p:
        _require_avow_id(p, "on_behalf_of", path)
    if "basis" in p and not (isinstance(p["basis"], str) and p["basis"] in BASES):
        _fail(f"{path}.basis", "must be one of: " + ", ".join(BASES))
    _optional_string(p, "basis_ref", path)
    _optional_string(p, "channel", path)
    _optional_string(p, "ref", path)
    _optional_hash(p, "grant", path)


def _validate_grant(p: Obj) -> None:
    path = "grant"
    _validate_common(p, path, True)
    _require_avow_id(p, "sub", path)
    scopes = _string_array(p.get("scopes"), f"{path}.scopes", is_valid_scope, _SCOPE_HINT)
    if len(scopes) == 0:
        _fail(f"{path}.scopes", "must list at least one scope")
    if p.get("limits") is not None:
        validate_limits(p["limits"], f"{path}.limits")
    if "confirm" in p:
        _string_array(p["confirm"], f"{path}.confirm", is_valid_scope, _SCOPE_HINT)
    _optional_hash(p, "parent", path, True)


def _validate_envelope(p: Obj) -> None:
    path = "envelope"
    _validate_common(p, path, True)
    validate_counterparty(p.get("to"), f"{path}.to")
    _require_hash(p, "intent", path)
    _require_hash(p, "grant", path)
    action = _require_string(p, "action", path)
    if not is_valid_scope(action) or action.endswith("*"):
        _fail(f"{path}.action", f'must be a single scope such as "message.send" (got {_show(action)})')
    _require_hash(p, "body_hash", path)
    _require_string(p, "nonce", path)


def _validate_receipt(p: Obj) -> None:
    path = "receipt"
    _validate_common(p, path, False)
    _require_avow_id(p, "log", path)
    seq = p.get("seq")
    if not is_integer(seq) or seq < 1:
        _fail(f"{path}.seq", "must be an integer >= 1")
    _optional_hash(p, "prev", path, True)
    if seq == 1 and p.get("prev") is not None:
        _fail(f"{path}.prev", "must be absent for the first receipt in a log (seq 1)")
    if seq > 1 and p.get("prev") is None:
        _fail(f"{path}.prev", "is required when seq > 1")
    _optional_hash(p, "envelope", path)
    _optional_hash(p, "intent", path)
    _optional_hash(p, "grant", path)
    _require_string(p, "action", path)
    if not (isinstance(p.get("outcome"), str) and p["outcome"] in OUTCOMES):
        _fail(f"{path}.outcome", "must be one of: " + ", ".join(OUTCOMES))
    if "confirmed_by" in p:
        validate_counterparty(p["confirmed_by"], f"{path}.confirmed_by")
    if "evidence" in p:
        if not _is_array(p["evidence"]):
            _fail(f"{path}.evidence", "must be an array")
        for i, e in enumerate(p["evidence"]):
            if not _is_object(e) or not isinstance(e.get("type"), str) or not is_hash(e.get("hash")):
                _fail(
                    f"{path}.evidence[{i}]",
                    'must be {"type": "...", "hash": "sha256:..."}; evidence is referenced by hash only',
                )
    if "detail" in p and not _is_object(p["detail"]):
        _fail(f"{path}.detail", "must be an object")


_VALIDATORS: Dict[str, Callable[[Obj], None]] = {
    TYP["card"]: _validate_card,
    TYP["intent"]: _validate_intent,
    TYP["grant"]: _validate_grant,
    TYP["envelope"]: _validate_envelope,
    TYP["receipt"]: _validate_receipt,
}


def validate_payload(typ: str, payload: Any) -> None:
    """Raises an AvowError describing the first problem found in the payload."""
    if not _is_object(payload):
        raise AvowError("invalid_payload", "payload must be a JSON object")
    validator = _VALIDATORS.get(typ)
    if validator is None:
        raise AvowError("bad_typ", f"typ {_show(typ)} is not an Avow object type")
    validator(payload)
