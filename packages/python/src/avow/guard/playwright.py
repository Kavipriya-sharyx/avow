"""Playwright adapter: every page action an agent takes goes through an ActionGuard.

    from playwright.sync_api import sync_playwright
    from avow.guard.playwright import GuardedPage

    with sync_playwright() as p:
        page = GuardedPage(guard, p.chromium.launch().new_page(), screenshots=True)
        page.goto("https://crm.example.com/")
        page.fill("#search", "Ravi")         # browser.type:crm.example.com (the text is never recorded)
        page.click("text=Send invoice")      # browser.click:crm.example.com
        page.press("#amount", "Enter")       # browser.submit:crm.example.com

Navigations the agent did not ask for (links, redirects, scripts) are checked too: a
navigation to a host the grant does not allow is aborted and recorded as denied.
"""
from __future__ import annotations

import threading
from typing import Any, Dict, List, Optional, Set
from urllib.parse import urljoin, urlsplit

from .. import hash as avow_hash
from .core import Action, ActionBlocked, ActionGuard

SUBMIT_KEYS = {"Enter", "NumpadEnter"}


def host_of(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


def safe_url(url: str) -> str:
    """The URL without query string, fragment or user info: these often hold typed text,
    tokens or personal data, which must not go into receipts."""
    u = urlsplit(url)
    host = (u.hostname or "").lower()
    port = f":{u.port}" if u.port else ""
    return f"{u.scheme}://{host}{port}{u.path}"[:200] if u.scheme else url.split("?")[0].split("#")[0][:200]


class GuardedPage:
    """Wraps a sync Playwright Page. Anything not wrapped here is passed through via
    `.page`; agents should be given only the GuardedPage."""

    def __init__(self, guard: ActionGuard, page: Any, screenshots: bool = False, check_navigations: bool = True):
        self.guard = guard
        self.page = page
        self.screenshots = screenshots
        self._approved: Set[str] = set()
        self._lock = threading.Lock()
        if check_navigations:
            page.route("**/*", self._route)
            page.on("framenavigated", self._landed)

    # -- helpers ---------------------------------------------------------------------------

    @property
    def host(self) -> str:
        return host_of(self.page.url)

    def _shot(self, kind: str) -> List[Dict[str, str]]:
        if not self.screenshots:
            return []
        try:
            return [{"type": f"screenshot.{kind}", "hash": avow_hash(self.page.screenshot())}]
        except Exception:
            return []

    def _do(self, name: str, target: Optional[str], fn, resource: Optional[str] = None, amount=None) -> Any:
        action = Action(name, resource if resource is not None else (self.host or None), target, amount)
        before = self._shot("before")
        return self.guard.perform(action, fn, evidence=lambda: before + self._shot("after"))

    def _route(self, route: Any) -> None:
        req = route.request
        if not req.is_navigation_request() or req.frame != self.page.main_frame:
            route.continue_()
            return
        host = host_of(req.url)
        with self._lock:
            pre_approved = host in self._approved
            if pre_approved:
                self._approved.discard(host)
        if not pre_approved:
            try:
                self.guard.perform(Action("browser.navigate", host or None, safe_url(req.url)), lambda: None)
            except ActionBlocked:
                route.abort("blockedbyclient")
                return
        self._forward(route)

    def _forward(self, route: Any) -> None:
        """Fetch the page without following redirects, so a redirect to another host is checked
        before the browser follows it (Playwright does not route followed redirects)."""
        req = route.request
        try:
            resp = route.fetch(max_redirects=0)
        except Exception:
            route.abort("failed")
            return
        location = resp.headers.get("location") if 300 <= resp.status < 400 else None
        if location:
            target = urljoin(req.url, location)
            th = host_of(target)
            try:
                self.guard.perform(Action("browser.navigate", th or None, safe_url(target), detail={"redirect_from": host_of(req.url)}), lambda: None)
            except ActionBlocked:
                route.abort("blockedbyclient")
                return
            with self._lock:
                self._approved.add(th)  # the browser's follow-up request is already checked
        route.fulfill(response=resp)

    def _landed(self, frame: Any) -> None:
        """Safety net: if the main page ever ends up on a host the grant does not allow (a
        path the routing did not see, such as a service worker), record it, alert, and leave."""
        if frame != self.page.main_frame:
            return
        url = frame.url
        if not url.startswith(("http://", "https://")):
            return
        decision = self.guard.check(Action("browser.navigate", host_of(url) or None, safe_url(url)))
        if decision.outcome == "deny" and decision.code == "scope_denied":
            self.guard.report_violation(decision.action, decision, "the page reached a host the grant does not allow")
            try:
                self.page.evaluate("location.replace('about:blank')")
            except Exception:
                pass

    # -- guarded actions -------------------------------------------------------------------

    def goto(self, url: str, **kw: Any) -> Any:
        host = host_of(url)

        def go() -> Any:
            with self._lock:
                self._approved.add(host)  # checked and recorded by this goto()
            try:
                return self.page.goto(url, **kw)
            finally:
                with self._lock:
                    self._approved.discard(host)

        return self._do("browser.navigate", safe_url(url), go, resource=host or None)

    def click(self, selector: str, label: Optional[str] = None, **kw: Any) -> Any:
        return self._do("browser.click", label or selector, lambda: self.page.click(selector, **kw))

    def fill(self, selector: str, value: str, label: Optional[str] = None, **kw: Any) -> Any:
        return self._do("browser.type", label or selector, lambda: self.page.fill(selector, value, **kw))

    def type(self, selector: str, text: str, label: Optional[str] = None, **kw: Any) -> Any:
        return self._do("browser.type", label or selector, lambda: self.page.type(selector, text, **kw))

    def press(self, selector: str, key: str, label: Optional[str] = None, **kw: Any) -> Any:
        name = "browser.submit" if key in SUBMIT_KEYS else "browser.type"
        return self._do(name, label or f"{selector} {key}", lambda: self.page.press(selector, key, **kw))

    def submit(self, selector: str, label: Optional[str] = None, amount: Optional[Dict[str, Any]] = None, **kw: Any) -> Any:
        """Click a button that sends or pays. With `amount`, the grant's max_amount applies;
        name it payment.initiate in the grant's confirm list to require a person's yes."""
        name = "payment.initiate" if amount else "browser.submit"
        resource = None if amount else (self.host or None)
        return self._do(name, label or selector, lambda: self.page.click(selector, **kw), resource=resource, amount=amount)

    def set_input_files(self, selector: str, files: Any, label: Optional[str] = None, **kw: Any) -> Any:
        return self._do("browser.upload", label or selector, lambda: self.page.set_input_files(selector, files, **kw))

    # -- read-only pass-throughs -----------------------------------------------------------

    @property
    def url(self) -> str:
        return self.page.url

    def title(self) -> str:
        return self.page.title()

    def content(self) -> str:
        return self.page.content()

    def inner_text(self, selector: str, **kw: Any) -> str:
        return self.page.inner_text(selector, **kw)

    def screenshot(self, **kw: Any) -> bytes:
        return self.page.screenshot(**kw)
