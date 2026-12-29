"""Key, card and revocation resolvers (mirrors resolvers.ts).

Network access uses a ``fetch`` callable: ``fetch(url, headers) -> (status, body_bytes)``.
The default uses ``urllib`` (no extra dependencies). A fetch that cannot reach
the server raises; an HTTP error status is returned, not raised.
"""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple, Union

from .constants import TYP
from .errors import AvowError
from .ids import parse_avow_id
from .keys import find_key
from .types import Jwk, KeyResolver

Fetch = Callable[[str, Dict[str, str]], Tuple[int, bytes]]
#: Finds an Agent Card JWS for an agent's Avow ID.
CardResolver = Callable[[str], Optional[str]]


def well_known_jwks_url(domain: str) -> str:
    return f"https://{domain}/.well-known/avow/jwks.json"


def well_known_card_url(domain: str, name: str) -> str:
    return f"https://{domain}/.well-known/avow/agents/{name}.jwt"


MAX_FETCH_BYTES = 256 * 1024
_LOCAL_SUFFIX = re.compile(r"\.(localhost|local|internal|lan|home\.arpa)$")
_NUMERIC_LABEL = re.compile(r"(0x[0-9a-f]*|[0-9]+)")


def is_fetchable_domain(domain: str) -> bool:
    """True when ``domain`` (from an Avow ID) is a public DNS name the default resolvers may fetch from.

    Refuses IP literals (a numeric or 0x-hex last label is parsed as IPv4 by browsers and most
    HTTP stacks), single-label names such as ``localhost`` and local-only suffixes, so a forged ID
    cannot point a verifier at its own network.
    shortcut: a public name that resolves to a private IP still passes; pin DNS in the fetch layer if that matters.
    """
    labels = domain.lower().split(".")
    if len(labels) < 2 or _NUMERIC_LABEL.fullmatch(labels[-1]):
        return False
    return not _LOCAL_SUFFIX.search(domain.lower())


def _assert_fetchable(domain: str, custom_url: bool) -> None:
    if not custom_url and not is_fetchable_domain(domain):
        raise AvowError("key_fetch_failed", f"refusing to fetch from {domain}: not a public DNS name")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Keys and cards come from the domain itself (§3.2): a redirect is an error, not followed."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D102
        raise urllib.error.HTTPError(req.full_url, code, f"redirect to {newurl} refused", headers, fp)


_opener = urllib.request.build_opener(_NoRedirect)


def urllib_fetch(url: str, headers: Optional[Dict[str, str]] = None, timeout: float = 10.0) -> Tuple[int, bytes]:
    """Default fetch: GET with urllib, no redirects, at most MAX_FETCH_BYTES. Returns (status, body)."""
    req = urllib.request.Request(url, headers={"user-agent": "avow-python", **(headers or {})})
    try:
        with _opener.open(req, timeout=timeout) as res:  # noqa: S310 (https URLs built from Avow IDs)
            body = res.read(MAX_FETCH_BYTES + 1)
            if len(body) > MAX_FETCH_BYTES:
                raise AvowError("key_fetch_failed", f"{url} answered more than {MAX_FETCH_BYTES} bytes")
            return res.status, body
    except urllib.error.HTTPError as e:
        return e.code, e.read(MAX_FETCH_BYTES) if e.fp is not None else b""


def _ok(status: int) -> bool:
    return 200 <= status < 300


def well_known_card_resolver(
    fetch: Optional[Fetch] = None, url_for: Optional[Callable[[str, str], str]] = None
) -> CardResolver:
    """Fetches cards from ``https://<domain>/.well-known/avow/agents/<name>.jwt`` (§4)."""
    do_fetch = fetch or urllib_fetch
    build = url_for or well_known_card_url

    def resolve(agent_id: str) -> Optional[str]:
        id = parse_avow_id(agent_id)
        if not id:
            return None
        _assert_fetchable(id["domain"], url_for is not None)
        url = build(id["domain"], id["name"])
        try:
            status, body = do_fetch(url, {})
        except Exception as err:
            raise AvowError("key_fetch_failed", f"could not fetch card {url}: {err}") from None
        if status == 404:
            return None
        if not _ok(status):
            raise AvowError("key_fetch_failed", f"{url} answered HTTP {status}")
        return body.decode("utf-8", "replace").strip()

    return resolve


def well_known_resolver(
    fetch: Optional[Fetch] = None,
    cache_seconds: float = 300,
    url_for: Optional[Callable[[str], str]] = None,
    agent_cards: bool = True,
    card_url_for: Optional[Callable[[str, str], str]] = None,
) -> KeyResolver:
    """Resolves keys from ``https://<domain>/.well-known/avow/jwks.json``, where the domain
    comes from the signer's Avow ID (§3.2). Results are cached; an unknown kid triggers
    one refetch (at most every 10 s) so rotated keys are picked up.

    With ``agent_cards`` (default), agent and machine signers whose key is not in the
    domain's JWK set are looked up in their Agent Card at
    ``/.well-known/avow/agents/<name>.jwt``, verified with the operator's keys.
    """
    do_fetch = fetch or urllib_fetch
    ttl = cache_seconds
    build = url_for or well_known_jwks_url
    cache: Dict[str, Tuple[Dict[str, Any], float]] = {}

    def load(domain: str) -> Dict[str, Any]:
        _assert_fetchable(domain, url_for is not None)
        url = build(domain)
        try:
            status, body = do_fetch(url, {"accept": "application/json"})
        except Exception as err:
            raise AvowError("key_fetch_failed", f"could not fetch {url}: {err}") from None
        if not _ok(status):
            raise AvowError("key_fetch_failed", f"{url} answered HTTP {status}")
        try:
            data = json.loads(body)
        except Exception:
            raise AvowError("key_fetch_failed", f"{url} did not return JSON") from None
        if not isinstance(data, dict) or not isinstance(data.get("keys"), list):
            raise AvowError("key_fetch_failed", f"{url} is not a JWK set")
        cache[domain] = (data, time.time())
        return data

    def from_domain(iss: str, kid: str) -> Optional[Jwk]:
        id = parse_avow_id(iss)
        if not id:
            return None
        cached = cache.get(id["domain"])
        if cached and time.time() - cached[1] < ttl:
            key = find_key(cached[0], kid)
            # Refetch on a miss, but not more than every 10 s, so bad kids cannot hammer the domain.
            if key or time.time() - cached[1] < 10:
                return key
        return find_key(load(id["domain"]), kid)

    if not agent_cards:
        return from_domain

    cards = well_known_card_resolver(do_fetch, card_url_for)
    card_keys: Dict[str, Tuple[Any, float]] = {}

    def resolve(iss: str, kid: str) -> Optional[Jwk]:
        from .verify import verify  # local import: verify does not depend on resolvers

        key = from_domain(iss, kid)
        id = parse_avow_id(iss)
        if key or not id or id["kind"] not in ("agent", "machine"):
            return key
        entry = card_keys.get(iss)
        if entry is None or time.time() - entry[1] >= ttl:
            jws = cards(iss)
            keys = None
            if jws:
                payload = verify(jws, from_domain, expect_typ=TYP["card"])["payload"]
                if payload.get("sub") != iss:
                    raise AvowError("unknown_key", f"the card published for {iss} describes {payload.get('sub')}")
                keys = payload.get("keys")
            entry = (keys, time.time())
            card_keys[iss] = entry
        return find_key(entry[0], kid)

    return resolve


def static_resolver(sets: Mapping[str, Union[Dict[str, Any], Sequence[Jwk]]]) -> KeyResolver:
    """Resolves keys from a fixed map of Avow ID or domain -> JWK set or list of JWKs
    (tests, pinned keys, offline use)."""

    def resolve(iss: str, kid: str) -> Optional[Jwk]:
        id = parse_avow_id(iss)
        for name in (iss, id["domain"] if id else None):
            if not name:
                continue
            entry = sets.get(name)
            if not entry:
                continue
            key = find_key({"keys": list(entry)} if isinstance(entry, (list, tuple)) else entry, kid)
            if key:
                return key
        return None

    return resolve


def card_key_resolver(
    cards: Union[Dict[str, Any], Sequence[Dict[str, Any]]], fallback: Optional[KeyResolver] = None
) -> KeyResolver:
    """Agent-signed objects use the keys listed in the agent's (already verified) card
    payload (§3.3 step 2). Pass one card or several. Falls back to ``fallback`` for
    every other signer."""
    card_list: List[Dict[str, Any]] = [cards] if isinstance(cards, dict) else list(cards)

    def resolve(iss: str, kid: str) -> Optional[Jwk]:
        for card in card_list:
            if card.get("sub") != iss:
                continue
            key = find_key(card.get("keys"), kid)
            if key:
                return key
        return fallback(iss, kid) if fallback else None

    return resolve


def chain_resolvers(*resolvers: KeyResolver) -> KeyResolver:
    """Tries resolvers in order and returns the first key found."""

    def resolve(iss: str, kid: str) -> Optional[Jwk]:
        for r in resolvers:
            key = r(iss, kid)
            if key:
                return key
        return None

    return resolve


def well_known_revocations(
    fetch: Optional[Fetch] = None,
    cache_seconds: float = 600,
    url_for: Optional[Callable[[str], str]] = None,
) -> Callable[[str, str], bool]:
    """Checks ``https://<domain>/.well-known/avow/revoked.json`` (§11), cached for
    ``cache_seconds`` (default 600). Use as ``is_revoked``."""
    do_fetch = fetch or urllib_fetch
    build = url_for or (lambda d: f"https://{d}/.well-known/avow/revoked.json")
    cache: Dict[str, Tuple[set, float]] = {}

    def is_revoked(iss: str, jti: str) -> bool:
        id = parse_avow_id(iss)
        if not id:
            return False
        domain = id["domain"]
        entry = cache.get(domain)
        if entry is None or time.time() - entry[1] >= cache_seconds:
            _assert_fetchable(domain, url_for is not None)
            status, body = do_fetch(build(domain), {"accept": "application/json"})
            jtis = set()
            if _ok(status):
                data = json.loads(body)
                for r in (data.get("revoked") or []) if isinstance(data, dict) else []:
                    if isinstance(r, dict) and isinstance(r.get("jti"), str):
                        jtis.add(r["jti"])
            elif status != 404:
                raise AvowError("key_fetch_failed", f"{build(domain)} answered HTTP {status}")
            entry = (jtis, time.time())
            cache[domain] = entry
        return jti in entry[0]

    return is_revoked
