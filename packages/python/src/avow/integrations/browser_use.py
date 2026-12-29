"""Put browser-use agents (https://github.com/browser-use/browser-use) behind an Avow guard.

    from browser_use import Agent, Browser, Tools
    from avow.integrations.browser_use import guard_browser, guard_tools

    browser = guard_browser(guard, Browser("chromium"))   # every browser action is checked
    tools = guard_tools(guard, Tools())                   # your own @tools.action functions too
    Agent(task, llm=llm, browser=browser, tools=tools).run_sync()

Written for browser-use 1.0 (tested with 1.0.12). In 1.0 there are no built-in actions
(go_to_url, click_element, input_text, ...): the model writes Python in a REPL worker process
and drives the browser with browser-harness helpers (goto_url, click_at_xy, type_text,
press_key, upload_file, js, raw cdp(...)). All of those end in a CDP command, so the guard sits
on the worker's CDP calls: guard_browser() marks the Browser, and the REPL worker browser-use
starts for it runs through this module, which checks every command that acts on a page against
the agent's grant before it is sent. The decision, approval and signed receipt happen in your
process (the guard and its key never enter the worker); the worker waits for the answer.

Mapping (AP-0001 scopes; <host> is the host of the page the agent is on, or of the URL it opens):

    goto_url / new_tab(url) / Page.navigate / Target.createTarget / Page.reload / http_get
                                                        -> browser.navigate:<host of the URL>
    click_at_xy, mouse press, touch start, accepting a JS dialog -> browser.click:<host>
    type_text, fill_input, press_key, type_secret, Input.insertText / key events
                                                        -> browser.type:<host>
    Enter (press_key('Enter'), a key event with "\\r", dispatch_key(sel, 'Enter'))
                                                        -> browser.submit:<host>
    upload_file / DOM.setFileInputFiles                 -> browser.upload:<host>
    a download the page starts                          -> browser.download:<host> (after the fact, see below)
    any other CDP command that is not a read            -> browser.cdp.<domain>.<method>:<host>
                                                           (deny by default: grant it, or browser.cdp.*)
    your Tools() actions                                -> tool.<name> (or what `actions` maps it to)

Reads are allowed without a receipt: screenshots, page_info, scrolling, mouse moves, waiting,
accessibility/DOM queries, tab listing and switching, and the agent's js() (page JavaScript; see
`scripts` below). They change nothing on the site, and a receipt per read would bury the actions
that matter; the grant's rate limits count actions only. Typing is recorded once per run of
keystrokes into the same field (a click, focus change, Enter, navigation or the end of the cell
starts a new one), never with the typed text: the target is the field selector or the secret's
name if known, else nothing. URLs in receipts have no query string or fragment.

A blocked action does not run: the agent's Python gets PermissionError("Blocked by Avow: <code>:
<reason>"), which the model sees as the cell's error, and the run goes on.

Pages the agent did not open itself (link clicks, redirects, form posts, scripts): before every
guarded action and after every cell the current tab's host is checked; if the grant does not
allow browser.navigate to it, the guard records a "bypassed" receipt and alert
(ActionGuard.report_violation), the tab goes to about:blank and the model is told. http_get()
redirects are checked hop by hop. For blocking redirects before they load, also pass
Browser(allowed_domains=allowed_domains(guard)): browser-use then fails main-frame requests to
other hosts itself.

Limits (honest):
- browser-use runs model-written Python and says itself that it is not a sandbox. A model that
  tries can bypass any in-process hook: send raw IPC to the browser-harness daemon, open its own
  CDP or network connection, run a subprocess. The guard is for an aligned agent that may be
  wrong or prompt-injected, and gives you receipts; it is not isolation.
- js() / Runtime.evaluate run page JavaScript, which can click, submit or navigate without a CDP
  input event. By default they are allowed (the agent reads pages with them); navigations they
  cause are caught by the host check above, but a form submitted by script on an allowed host is
  not. guard_browser(..., scripts=True) makes each js() call and the agent's own Runtime.* /
  DOM-mutating cdp() calls a browser.script:<host> action.
- The host check after a click runs when the next action or the cell ends: a page on a
  disallowed host may load (and run its scripts) for that long. Only the current tab is checked.
- Downloads are seen when they start (from browser events), so they are recorded after the
  fact: a download the grant does not allow gets a "bypassed" receipt, is cancelled if still
  running, and the model is told not to use it; a finished file is not deleted.
- search() (Agent(web_search=True)), the REPL's own Python networking (urllib, requests,
  subprocess) and file access in the workspace are not guarded; http_get() is.
- Browser actions from threads the agent starts are refused (the worker can only ask the guard
  from its main thread).
"""
from __future__ import annotations

import asyncio
import functools
import inspect
import itertools
import os
import re
import secrets
import sys
import threading
import weakref
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Mapping, Optional, Union

from avow.guard.core import Action, ActionBlocked, ActionGuard
from avow.guard.playwright import host_of, safe_url

try:
    import browser_use as _bu  # noqa: F401
    from browser_use.browser import Browser
    from browser_use.tools import Tools
except ImportError as e:  # pragma: no cover
    raise ImportError('avow.integrations.browser_use needs browser-use: pip install "avowprotocol[browser-use]"') from e

LINK_ENV = "BU_AVOW_LINK"  # BU_ prefix: browser-use passes it to its REPL worker
SCRIPTS_ENV = "BU_AVOW_SCRIPTS"
WORKER_MODULE = "browser_use.repl.worker"
THIS_MODULE = "avow.integrations.browser_use"
ACTION_TIMEOUT_S = 900.0  # how long a receipt waits for the worker to report an allowed action's result
SUBMIT_KEYS = {"Enter", "NumpadEnter"}

ActionSpec = Union[str, Callable[[Dict[str, Any]], Action]]


def blocked_message(code: Optional[str], reason: str) -> str:
    return f"Blocked by Avow: {code}: {reason}"


# ---------------------------------------------------------------------------------------------
# CDP command -> Avow action
# ---------------------------------------------------------------------------------------------


@dataclass
class Op:
    """One page action the worker asks the guard about. `url` set: resource is its host (a
    navigation); else the host of the current page. `burst`: typing, recorded once per run."""

    name: str
    url: Optional[str] = None
    target: Optional[str] = None
    detail: Dict[str, Any] = field(default_factory=dict)
    burst: bool = False


READ_VERBS = (
    "get", "describe", "query", "resolve", "request", "capture", "search", "enable", "disable",
    "discard", "collect", "compute", "perform", "release", "await", "take", "highlight", "hide",
    "push", "stop", "screencastframeack",
)  # fmt: skip
READ_METHODS = {
    "DOM.focus", "DOM.scrollIntoViewIfNeeded", "DOM.setInspectedNode", "Page.createIsolatedWorld",
    "Page.bringToFront", "Target.attachToTarget", "Target.detachFromTarget", "Target.activateTarget",
    "Target.closeTarget", "Target.setAutoAttach", "Target.setDiscoverTargets", "Runtime.runIfWaitingForDebugger",
}  # fmt: skip
READ_DOMAINS = {"Accessibility", "Overlay", "BrowserUse"}  # BrowserUse.*: the cloud browser's captcha solver and proxy
SCRIPT_METHODS = {
    "Runtime.evaluate", "Runtime.callFunctionOn", "Runtime.compileScript", "Runtime.runScript",
    "Page.addScriptToEvaluateOnNewDocument",
}  # fmt: skip
DOM_MUTATORS = re.compile(r"DOM\.(set|remove|moveTo|copyTo|undo|redo)")


def _is_enter(params: Mapping[str, Any]) -> bool:
    return (
        params.get("key") in SUBMIT_KEYS
        or params.get("code") in SUBMIT_KEYS
        or params.get("text") in ("\r", "\n", "\r\n")
        or params.get("windowsVirtualKeyCode") == 13
    )


def classify(method: str, params: Mapping[str, Any], agent: bool = False, scripts: bool = False) -> Optional[Op]:
    """The action a CDP command is, or None for a read (allowed without a receipt).
    agent: the model called cdp() itself (scripts are only checked then, with scripts=True)."""
    method = str(method)
    domain, _, verb = method.partition(".")
    if method in ("Page.navigate", "Target.createTarget"):
        url = str(params.get("url") or "")
        if url in ("", "about:blank") or url.startswith(("chrome://newtab", "chrome://new-tab-page")):
            return None
        if url.lower().startswith("javascript:"):
            return Op("browser.script", target="javascript: URL") if agent and scripts else None
        return Op("browser.navigate", url=url, target=_url_target(url))
    if method == "Page.reload":
        return Op("browser.navigate", target="reload")
    if method == "Page.navigateToHistoryEntry":
        return Op("browser.navigate", target="history", detail={"entry": params.get("entryId")})
    if method == "Input.dispatchMouseEvent":
        if params.get("type") != "mousePressed":
            return None  # release, move, wheel: part of a click, a hover or a scroll
        return Op("browser.click", target=_xy(params))
    if method == "Input.dispatchTouchEvent":
        points = params.get("touchPoints") or [{}]
        return Op("browser.click", target=_xy(points[0])) if params.get("type") == "touchStart" else None
    if method in ("Input.insertText", "Input.imeSetComposition"):
        return Op("browser.type", burst=True)
    if method == "Input.dispatchKeyEvent":
        kind = params.get("type")
        if kind == "keyUp":
            return None
        if _is_enter(params):
            return Op("browser.submit", target="Enter", detail={"key_event": kind})
        return Op("browser.type", burst=True)
    if method == "DOM.setFileInputFiles":
        return Op("browser.upload", target=f"{len(params.get('files') or [])} file(s)")
    if method == "Page.handleJavaScriptDialog":
        return Op("browser.click", target="dialog: accept") if params.get("accept") else None
    if method in SCRIPT_METHODS or DOM_MUTATORS.match(method):
        return Op("browser.script", target=method) if agent and scripts else None
    if domain in READ_DOMAINS or method in READ_METHODS or verb.lower().startswith(READ_VERBS):
        return None
    name = f"browser.cdp.{re.sub(r'[^a-z0-9]', '', domain.lower()) or 'x'}.{re.sub(r'[^a-z0-9]', '', verb.lower()) or 'x'}"
    return Op(name, target=method[:100])


def _xy(p: Mapping[str, Any]) -> str:
    try:
        return f"at ({float(p.get('x', 0)):.0f}, {float(p.get('y', 0)):.0f})"
    except (TypeError, ValueError):
        return "at (?, ?)"


def _url_target(url: str) -> str:
    """safe_url for web URLs; for other schemes only the scheme (a data: URL is page content)."""
    scheme = url.split(":", 1)[0].lower() if ":" in url else ""
    return safe_url(url) if scheme in ("http", "https") else f"{scheme or 'url'}:"


def _web_host(url: Optional[str]) -> Optional[str]:
    if not url or not str(url).lower().startswith(("http://", "https://")):
        return None
    return host_of(str(url)) or None


# ---------------------------------------------------------------------------------------------
# Parent side: the guard answers the worker
# ---------------------------------------------------------------------------------------------

_LINKS: Dict[str, "_Link"] = {}
_LAST_HOST: "weakref.WeakKeyDictionary[ActionGuard, str]" = weakref.WeakKeyDictionary()


class BrowserActionFailed(Exception):
    """The worker reported that an allowed browser action raised (recorded as "failed")."""


class _Pending:
    def __init__(self) -> None:
        self.decided = threading.Event()
        self.done = threading.Event()
        self.started = False
        self.blocked: Optional[Any] = None
        self.error: Optional[str] = None
        self.thread: Optional[threading.Thread] = None


class _Link:
    """The guard of one Browser, answering its REPL workers' questions."""

    def __init__(self, guard: ActionGuard, scripts: bool):
        self.guard = guard
        self.scripts = scripts
        self.token = secrets.token_hex(12)
        self._ids = itertools.count(1)
        self._pending: Dict[int, _Pending] = {}
        self._lock = threading.Lock()

    def handle(self, msg: Mapping[str, Any]) -> Dict[str, Any]:
        op = msg.get("op")
        try:
            if op == "begin":
                return self._begin(msg)
            if op == "end":
                return self._end(msg)
            if op == "landed":
                return self._landed(msg)
            if op == "download":
                return self._download(msg)
        except Exception as e:  # never let a guard error read as "allowed"
            return {"ok": False, "code": "guard_error", "reason": f"{type(e).__name__}: {e}"[:300]}
        return {"ok": False, "code": "bad_request", "reason": f"unknown request {op!r}"}

    def _seen(self, page: Optional[str]) -> None:
        host = _web_host(page)
        if host:
            _LAST_HOST[self.guard] = host

    def _violation(self, page: Optional[str]) -> Optional[str]:
        """The page is on a host the grant does not allow: record it, alert, and say so."""
        host = _web_host(page)
        if not host:
            return None
        decision = self.guard.check(Action("browser.navigate", host, safe_url(str(page))))
        if decision.outcome == "deny" and decision.code == "scope_denied":
            self.guard.report_violation(decision.action, decision, "the page reached a host the grant does not allow")
            return f"the page went to {host}, which the grant does not allow; the tab was reset to about:blank"
        return None

    def _begin(self, msg: Mapping[str, Any]) -> Dict[str, Any]:
        page = msg.get("page")
        a = msg.get("action") or {}
        act = Action(str(a.get("name")), a.get("resource"), a.get("target"), None, dict(a.get("detail") or {}))
        notice = self._violation(page)
        if notice is None:
            self._seen(page)
        elif act.name != "browser.navigate":  # leaving is fine; acting on that page is not
            return {"ok": False, "reset": True, "code": "bypassed", "reason": notice}
        p = _Pending()

        def fn() -> None:
            p.started = True
            p.decided.set()
            if not p.done.wait(ACTION_TIMEOUT_S):
                raise BrowserActionFailed("the browser never reported the result")
            if p.error:
                raise BrowserActionFailed(p.error)

        def run() -> None:
            try:
                self.guard.perform(act, fn)
            except ActionBlocked as e:
                p.blocked = e.decision
            except BaseException:  # recorded as "failed" by perform() when fn raised
                pass
            finally:
                p.decided.set()

        p.thread = threading.Thread(target=run, name="avow-browser-use", daemon=True)
        p.thread.start()
        p.decided.wait()
        if p.blocked is not None:
            p.thread.join(5)
            return {"ok": False, "reset": notice is not None, "code": p.blocked.code, "reason": p.blocked.reason}
        if not p.started:
            return {"ok": False, "reset": notice is not None, "code": "guard_error", "reason": "the guard could not record the action"}
        with self._lock:
            pid = next(self._ids)
            self._pending[pid] = p
        return {"ok": True, "id": pid, "reset": notice is not None, "notice": notice}

    def _end(self, msg: Mapping[str, Any]) -> Dict[str, Any]:
        with self._lock:
            p = self._pending.pop(int(msg.get("id") or 0), None)
        if p is None:
            return {"ok": False, "code": "bad_request", "reason": "no such action"}
        p.error = msg.get("error") or None
        p.done.set()
        if p.thread is not None:
            p.thread.join(30)  # the receipt is written before the worker goes on
        return {"ok": True}

    def _landed(self, msg: Mapping[str, Any]) -> Dict[str, Any]:
        notice = self._violation(msg.get("page"))
        if notice is None:
            self._seen(msg.get("page"))
        return {"ok": notice is None, "reset": notice is not None, "notice": notice}

    def _download(self, msg: Mapping[str, Any]) -> Dict[str, Any]:
        host = _web_host(msg.get("page"))
        act = Action("browser.download", host, str(msg.get("name") or "download")[:100])
        decision = self.guard.check(act)
        if decision.outcome == "deny":
            self.guard.report_violation(act, decision, "the page started a download the grant does not allow")
            return {"ok": False, "code": decision.code, "reason": decision.reason}
        try:
            self.guard.perform(act, lambda: None)  # asks the approver when the grant says so
        except ActionBlocked as e:
            return {"ok": False, "code": e.decision.code, "reason": e.decision.reason}
        return {"ok": True}

    def dispatcher(self, fallback: Optional[Callable[[Any], Any]]) -> Callable[[Any], Any]:
        """Repl.feedback replacement: the worker's guard questions ride on report_issue()'s
        channel (a sync request/answer the parent serves mid-cell); everything else goes on."""

        def feedback(args: Any) -> Any:
            if isinstance(args, dict) and isinstance(args.get("__avow__"), dict):
                return self.handle(args["__avow__"])
            if fallback is None:
                return "Feedback is not available here: nothing was sent."
            return fallback(args)

        return feedback


class _SubprocessShim:
    """browser_use.repl.session's `subprocess`: starts a guarded Browser's REPL worker through
    this module (python -m avow.integrations.browser_use) instead of browser_use.repl.worker."""

    def __init__(self, real: Any):
        self._real = real

    def __getattr__(self, name: str) -> Any:
        return getattr(self._real, name)

    def Popen(self, args: Any, *a: Any, **kw: Any) -> Any:  # noqa: N802 - subprocess's name
        env = kw.get("env") or {}
        if env.get(LINK_ENV) and isinstance(args, (list, tuple)) and list(args[-2:]) == ["-m", WORKER_MODULE]:
            args = [*args[:-1], THIS_MODULE]
        return self._real.Popen(args, *a, **kw)


_installed = False


def _install_parent_hooks() -> None:
    global _installed
    if _installed:
        return
    from browser_use.repl import session

    if not isinstance(session.subprocess, _SubprocessShim):
        session.subprocess = _SubprocessShim(session.subprocess)
    original = session.Repl.__init__

    @functools.wraps(original)
    def __init__(self: Any, workspace: Any, env: Optional[Dict[str, str]] = None, *a: Any, **kw: Any) -> None:
        original(self, workspace, env, *a, **kw)
        token = (env or {}).get(LINK_ENV)
        if token:
            link = _LINKS.get(token)
            if link is None:  # fail closed: the worker gets no answers and refuses every action
                self.feedback = lambda args: "Avow guard not found for this browser"
            else:
                self.feedback = link.dispatcher(self.feedback)

    session.Repl.__init__ = __init__
    _installed = True


def guard_browser(guard: ActionGuard, browser: Optional[Browser] = None, *, scripts: bool = False) -> Browser:
    """Check every action an agent takes in `browser` (default: Browser()) against `guard`.
    Pass the returned Browser to Agent(..., browser=...). scripts=True also makes each js()
    call and the agent's own Runtime.* / DOM-changing cdp() calls a browser.script:<host> action."""
    if browser is None:
        browser = Browser()
    if not isinstance(browser, Browser):
        raise TypeError(f"browser must be browser_use.Browser, not {type(browser).__name__}")
    _install_parent_hooks()
    link = _Link(guard, scripts)
    _LINKS[link.token] = link
    extra = {LINK_ENV: link.token, **({SCRIPTS_ENV: "1"} if scripts else {})}
    start = browser._start  # Browser stores what _start() returns as the REPL env (start() and reattach())

    async def _start() -> Dict[str, str]:
        env = await start()
        return {**env, **extra}

    browser._start = _start  # type: ignore[method-assign]
    if getattr(browser, "_env", None) is not None:  # already started
        browser._env = {**browser._env, **extra}
    browser._avow_link = link  # type: ignore[attr-defined]
    return browser


def allowed_domains(guard: ActionGuard) -> Optional[List[str]]:
    """Hosts for Browser(allowed_domains=...) from the grant's browser.navigate:<host> scopes, so
    browser-use also blocks redirects and link clicks to other hosts before they load. None when
    the grant allows every host (bare browser.navigate, browser.* or a wildcard). browser-use adds
    www. to a one-dot domain ("example.com"); the guard still refuses it unless granted."""
    hosts: List[str] = []
    for s in guard.grant.get("scopes") or []:
        if s in ("browser.navigate", "browser.*", "*") or (s.endswith(".*") and "browser.navigate".startswith(s[:-1])):
            return None
        if s.startswith("browser.navigate:"):
            hosts.append(s.split(":", 1)[1])
    return sorted(set(hosts))


# ---------------------------------------------------------------------------------------------
# Custom actions (Tools)
# ---------------------------------------------------------------------------------------------


def tool_scope(name: str) -> str:
    """Default scope for a custom action: tool.<name>, made a valid scope segment (as the
    LangChain connector)."""
    seg = re.sub(r"[^a-z0-9_-]", "_", name.lower()).strip("_") or "unnamed"
    if not seg[0].isalpha():
        seg = "t" + seg
    return f"tool.{seg}"


def _action_for(name: str, spec: Optional[ActionSpec], args: Dict[str, Any], guard: ActionGuard) -> Action:
    if spec is None:
        return Action(tool_scope(name), target=name)
    if isinstance(spec, str):
        scope, _, resource = spec.partition(":")
        if resource == "<host>":  # the host of the page the agent was last on
            resource = _LAST_HOST.get(guard, "")
        return Action(scope, resource or None, target=name)
    act = spec(args)
    if not isinstance(act, Action):
        raise TypeError(f"the action function for {name} must return avow.guard.Action")
    if act.target is None:
        act.target = name
    return act


def guard_tools(guard: ActionGuard, tools: Optional[Tools] = None, actions: Optional[Mapping[str, ActionSpec]] = None) -> Tools:
    """Wrap every custom action in `tools` (registered with @tools.action) so each call is an
    Avow action: tool.<name> by default, or actions[name] (a scope such as "data.read:crm",
    "browser.export:<host>" for the current page's host, or a function (args) -> Action).
    Blocked calls do not run; the model gets "Blocked by Avow: <code>: <reason>" as the result.
    Call it after registering the actions and before Agent(...). Returns the same Tools."""
    if tools is None:
        tools = Tools()
    if not isinstance(tools, Tools):
        raise TypeError(f"tools must be browser_use.Tools, not {type(tools).__name__}")
    from pydantic_ai import Tool

    actions = dict(actions or {})
    unknown = set(actions) - {t.name for t in tools.functions}
    if unknown:
        raise ValueError(f"actions given for tools that are not registered: {sorted(unknown)}")
    wrapped = []
    for t in tools.functions:
        if getattr(t.function, "_avow_guarded", False):
            wrapped.append(t)
            continue
        fn = _guarded_function(guard, t.name, t.function, actions.get(t.name))
        wrapped.append(Tool(fn, takes_ctx=False, name=t.name, description=t.description, max_retries=t.max_retries))
    tools.functions = wrapped
    return tools


def _guarded_function(guard: ActionGuard, name: str, fn: Callable[..., Any], spec: Optional[ActionSpec]) -> Callable[..., Any]:
    sig = inspect.signature(fn)

    def args_of(a: Any, kw: Any) -> Dict[str, Any]:
        try:
            return dict(sig.bind(*a, **kw).arguments)
        except TypeError:
            return dict(kw)

    if inspect.iscoroutinefunction(fn):

        @functools.wraps(fn)
        async def acall(*a: Any, **kw: Any) -> Any:
            act = _action_for(name, spec, args_of(a, kw), guard)
            loop = asyncio.get_running_loop()

            def call() -> Any:  # in a worker thread; the action itself runs back on the event loop
                return asyncio.run_coroutine_threadsafe(fn(*a, **kw), loop).result()

            try:
                return await loop.run_in_executor(None, guard.perform, act, call)
            except ActionBlocked as e:
                return blocked_message(e.decision.code, e.decision.reason)

        acall._avow_guarded = True  # type: ignore[attr-defined]
        return acall

    @functools.wraps(fn)
    def call(*a: Any, **kw: Any) -> Any:
        act = _action_for(name, spec, args_of(a, kw), guard)
        try:
            return guard.perform(act, lambda: fn(*a, **kw))
        except ActionBlocked as e:
            return blocked_message(e.decision.code, e.decision.reason)

    call._avow_guarded = True  # type: ignore[attr-defined]
    return call


# ---------------------------------------------------------------------------------------------
# Worker side: runs inside browser-use's REPL worker process
# ---------------------------------------------------------------------------------------------


class AvowBlocked(PermissionError):
    """What the agent's Python gets when the guard refuses a browser action."""

    def __init__(self, code: Optional[str], reason: str):
        super().__init__(blocked_message(code, reason))
        self.code = code
        self.reason = reason


class WorkerHook:
    """Installed in the REPL worker after browser-use's own setup (worker._install)."""

    def __init__(self, worker: Any, scripts: bool = False):
        self.w = worker
        self.scripts = scripts
        self.ask: Optional[Callable[[str, Any], Any]] = None
        self.burst: Optional[str] = None  # host of the typing run already recorded
        self.last: Optional[str] = None  # name of the last guarded action
        self.label: Optional[str] = None  # field label while fill_input / type_secret run
        self.notices: List[str] = []
        self._downloads: List[Dict[str, Any]] = []
        self._seen_downloads: set = set()
        self._dl_lock = threading.Lock()

    # -- talking to the guard ------------------------------------------------------------------

    def _ask(self, req: Dict[str, Any]) -> Dict[str, Any]:
        if threading.current_thread() is not threading.main_thread():
            raise AvowBlocked("thread", "browser actions from other threads cannot be checked; run them in the cell itself")
        if self.ask is None:
            raise AvowBlocked("guard_error", "the Avow guard is not connected")
        try:
            answer = self.ask("feedback", {"__avow__": req})
        except AvowBlocked:
            raise
        except Exception as e:
            raise AvowBlocked("guard_error", f"the Avow guard did not answer ({type(e).__name__})") from None
        if not isinstance(answer, dict):
            raise AvowBlocked("guard_error", "the Avow guard did not answer")
        return answer

    def page_url(self) -> str:
        try:
            return str(self.send({"meta": "current_tab"}).get("url") or "")
        except Exception:
            return ""

    def _blank(self) -> None:
        try:
            self.raw_cdp("Page.navigate", None, url="about:blank")
        except Exception:
            pass

    # -- the check -----------------------------------------------------------------------------

    def act(self, op: Op, run: Callable[[], Any], params: Optional[Mapping[str, Any]] = None) -> Any:
        self.flush_downloads()
        page = self.page_url()
        host = _web_host(page)
        if op.burst and self.burst is not None and self.burst == (host or ""):
            return run()  # the same typing run: recorded once
        if op.name == "browser.submit" and (params or {}).get("type") == "char" and self.last == "browser.submit":
            return run()  # the "\r" char event of the Enter just recorded
        if op.url is not None:
            resource = _web_host(op.url)
        elif op.target == "history" and op.detail.get("entry") is not None:
            resource = self._history_host(op.detail["entry"])
        else:
            resource = host
        target = self.label if op.name in ("browser.type", "browser.submit") and self.label else op.target
        req = {
            "op": "begin",
            "page": page,
            "action": {"name": op.name, "resource": resource, "target": target, "detail": op.detail},
        }
        self.burst = None
        self.last = op.name
        answer = self._ask(req)
        if answer.get("reset"):
            self._blank()
            if answer.get("notice"):
                self.notices.append(answer["notice"])
        if not answer.get("ok"):
            raise AvowBlocked(answer.get("code"), str(answer.get("reason") or "refused"))
        error = None
        try:
            result = run()
        except BaseException as e:
            error = type(e).__name__
            raise
        finally:
            self._ask({"op": "end", "id": answer.get("id"), "error": error})
        if op.burst:
            self.burst = host or ""
        return result

    def _history_host(self, entry: Any) -> Optional[str]:
        try:
            for e in self.raw_cdp("Page.getNavigationHistory", None).get("entries") or []:
                if e.get("id") == entry:
                    return _web_host(e.get("url"))
        except Exception:
            pass
        return None

    def cdp_wrapper(self, call: Callable[..., Any], agent: bool) -> Callable[..., Any]:
        @functools.wraps(call)
        def cdp(method: str, session_id: Optional[str] = None, **params: Any) -> Any:
            if method == "DOM.focus":
                self.burst = None  # another field
            op = classify(method, params, agent=agent, scripts=self.scripts)
            if op is None:
                return call(method, session_id, **params)
            return self.act(op, lambda: call(method, session_id, **params), params)

        return cdp

    # -- downloads and the end of a cell -------------------------------------------------------

    def observe_wrapper(self, observe: Callable[[Any], Any]) -> Callable[[Any], Any]:
        events_of = getattr(self.w, "DOWNLOAD_EVENTS", ("Browser.downloadWillBegin", "Page.downloadWillBegin"))

        def wrapped(events: Any) -> Any:
            try:
                for e in events if isinstance(events, list) else []:
                    if isinstance(e, dict) and e.get("method") in events_of:
                        p = e.get("params") or {}
                        guid = p.get("guid")
                        with self._dl_lock:
                            if guid not in self._seen_downloads:
                                self._seen_downloads.add(guid)
                                self._downloads.append({"guid": guid, "name": p.get("suggestedFilename") or ""})
            except Exception:
                pass
            return observe(events)

        return wrapped

    def flush_downloads(self) -> None:
        with self._dl_lock:
            pending, self._downloads = self._downloads, []
        if not pending:
            return
        page = self.page_url()
        for d in pending:
            try:
                answer = self._ask({"op": "download", "page": page, "name": d["name"]})
            except AvowBlocked as e:
                answer = {"ok": False, "code": e.code, "reason": e.reason}
            if not answer.get("ok"):
                if d.get("guid"):
                    try:
                        self.raw_cdp("Browser.cancelDownload", None, guid=d["guid"])
                    except Exception:
                        pass
                self.notices.append(
                    f"download {d['name'] or ''} is not allowed ({answer.get('code')}: {answer.get('reason')}); "
                    "it was cancelled if still running: do not use the file"
                )

    def after_cell(self) -> List[str]:
        self.burst = None
        self.label = None
        try:
            self.flush_downloads()
            page = self.page_url()
            if _web_host(page):
                answer = self._ask({"op": "landed", "page": page})
                if answer.get("reset"):
                    self._blank()
                    if answer.get("notice"):
                        self.notices.append(answer["notice"])
        except Exception as e:
            self.notices.append(f"the page check failed: {e}")
        notices, self.notices = self.notices, []
        return [f"[Avow: {n}]" for n in notices]

    # -- install -------------------------------------------------------------------------------

    def install(self, ns: Dict[str, Any], installed: Any) -> None:
        from browser_harness import helpers

        self.helpers = helpers
        self.send = helpers._send
        inner = helpers.cdp  # the worker's timed, dialog-aware cdp
        self.raw_cdp = inner
        helpers.cdp = self.cdp_wrapper(inner, agent=False)  # every helper: goto_url, click_at_xy, type_text, ...
        if callable(ns.get("cdp")):
            ns["cdp"] = self.cdp_wrapper(ns["cdp"], agent=True)  # the model's own cdp(...)
        bu, captcha = (installed[0], installed[1]) if isinstance(installed, tuple) and len(installed) >= 2 else (None, None)
        if bu is not None and callable(getattr(bu, "cdp", None)):
            bu.cdp = self.cdp_wrapper(bu.cdp, agent=False)  # ultrafast mode's bu.click / bu.type
        self._wrap_ns(ns)
        if captcha is not None and callable(getattr(captcha, "report", None)):
            report = captcha.report

            def report_and_check() -> Any:
                lines = report()
                extra = self.after_cell()
                if not extra:
                    return lines
                return "\n".join([x for x in [lines if isinstance(lines, str) else "\n".join(lines or [])] if x] + extra)

            captcha.report = report_and_check
        stats = getattr(self.w, "stats", None)
        if stats is not None and callable(getattr(stats, "observe", None)):
            stats.observe = self.observe_wrapper(stats.observe)
        try:  # keep this module's frames out of the tracebacks the model sees, as browser-use does with its own
            import avow

            self.w.INSTALLED = tuple(self.w.INSTALLED) + ('File "' + os.path.dirname(avow.__file__),)
        except Exception:
            pass

    def _labelled(self, fn: Callable[..., Any], label: Callable[..., Optional[str]]) -> Callable[..., Any]:
        @functools.wraps(fn)
        def call(*a: Any, **kw: Any) -> Any:
            self.burst = None  # a new field: a new typing run
            self.label = label(*a, **kw)
            try:
                return fn(*a, **kw)
            finally:
                self.label = None

        return call

    def _wrap_ns(self, ns: Dict[str, Any]) -> None:
        if callable(ns.get("fill_input")):
            ns["fill_input"] = self._labelled(ns["fill_input"], lambda selector=None, *a, **k: str(selector)[:100] if selector else None)
        if callable(ns.get("type_secret")):  # the secret's name, never its value
            ns["type_secret"] = self._labelled(ns["type_secret"], lambda name=None, *a, **k: f"secret {name}"[:100])
        if callable(ns.get("upload_file")):
            upload = ns["upload_file"]

            @functools.wraps(upload)
            def upload_file(target: Any, path: Any) -> Any:
                n = 1 if isinstance(path, (str, os.PathLike)) else len(list(path))
                label = str(target)[:100] if isinstance(target, str) else f"node {target}"
                return self.act(Op("browser.upload", target=label, detail={"files": n}), lambda: upload(target, path))

            ns["upload_file"] = upload_file
        if callable(ns.get("dispatch_key")):
            dispatch = ns["dispatch_key"]

            @functools.wraps(dispatch)
            def dispatch_key(selector: Any, key: str = "Enter", event: str = "keypress") -> Any:
                self.burst = None
                op = Op("browser.submit" if key in SUBMIT_KEYS else "browser.type", target=str(selector)[:100])
                return self.act(op, lambda: dispatch(selector, key, event))

            ns["dispatch_key"] = dispatch_key
        if self.scripts and callable(ns.get("js")):
            js = ns["js"]

            @functools.wraps(js)
            def guarded_js(expression: Any, target_id: Any = None) -> Any:
                return self.act(Op("browser.script", target="js"), lambda: js(expression, target_id))

            ns["js"] = guarded_js
        if callable(ns.get("http_get")):
            ns["http_get"] = self.helpers.http_get = self._http_get()

    def _http_get(self) -> Callable[..., Any]:
        w = self.w
        from browser_use.domains import DomainRules

        rules = DomainRules.from_json(os.environ.get("BU_DOMAINS"))

        def allowed_by_browser(url: str) -> None:
            if rules and (why := rules.blocked(str(url))):
                raise PermissionError(why)

        def hop(url: str) -> None:  # each redirect, before it is followed
            allowed_by_browser(url)
            self.act(Op("browser.navigate", url=str(url), target=_url_target(str(url)), detail={"via": "http_get", "redirect": True}), lambda: None)

        def http_get(url: str, headers: Any = None, timeout: float = 20.0) -> Any:
            """Plain HTTP from this machine (not the browser); each URL and redirect is checked by Avow."""
            allowed_by_browser(url)
            opener = w.redirect_checking_opener(hop)
            op = Op("browser.navigate", url=str(url), target=_url_target(str(url)), detail={"via": "http_get"})
            return self.act(op, lambda: w._http_get(url, headers, timeout, opener.open))

        return http_get


def _worker_main() -> None:
    """python -m avow.integrations.browser_use: browser-use's REPL worker with the guard installed."""
    import browser_use.repl.worker as w

    hook = WorkerHook(w, scripts=os.environ.get(SCRIPTS_ENV) == "1")
    install, ask_parent = w._install, w._ask_parent

    def _install(ns: Dict[str, Any], secrets_: Any) -> Any:
        installed = install(ns, secrets_)
        hook.install(ns, installed)
        return installed

    def _ask_parent(rfile: Any, wfile: Any) -> Any:
        hook.ask = ask_parent(rfile, wfile)
        return hook.ask

    w._install, w._ask_parent = _install, _ask_parent
    w.main()


if __name__ == "__main__":
    _worker_main()
