"""The browser-use connector (avow.integrations.browser_use). Skipped when browser-use is not
installed (it needs Python 3.11+). The REPL tests drive browser-use's own REPL worker with a
real headless Chromium and a local website, without an LLM: each cell is the Python a model
would write. The agent may use 127.0.0.1; "localhost" is a different host."""
from __future__ import annotations

import asyncio
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

pytest.importorskip("browser_use")

from browser_use import Browser, Tools  # noqa: E402
from browser_use.repl.session import Repl  # noqa: E402

from avow.integrations.browser_use import (  # noqa: E402
    allowed_domains,
    classify,
    guard_browser,
    guard_tools,
)
from test_guard import NOW, make  # noqa: E402

TYPED = "TYPED-SECRET-4711"
SCOPES = [
    "browser.navigate:127.0.0.1",
    "browser.click:127.0.0.1",
    "browser.type:127.0.0.1",
    "browser.submit:127.0.0.1",
    "app.lookup:prices",
]


def guarded(**overrides):
    g = {"scopes": SCOPES, "limits": {}, "confirm": []}
    g.update(overrides)
    return make(g)


# -- mapping (no browser) ---------------------------------------------------------------------


def test_classify_maps_cdp_commands_to_actions():
    nav = classify("Page.navigate", {"url": "https://crm.example.com/a?token=x#f"})
    assert (nav.name, nav.url, nav.target) == ("browser.navigate", "https://crm.example.com/a?token=x#f", "https://crm.example.com/a")
    assert classify("Target.createTarget", {"url": "https://x.example/"}).name == "browser.navigate"
    assert classify("Page.navigate", {"url": "about:blank"}) is None
    assert classify("Page.navigate", {"url": "data:text/html,secret"}).target == "data:"
    assert classify("Input.dispatchMouseEvent", {"type": "mousePressed", "x": 10, "y": 20}).name == "browser.click"
    assert classify("Input.dispatchMouseEvent", {"type": "mouseReleased"}) is None
    assert classify("Input.dispatchMouseEvent", {"type": "mouseWheel"}) is None  # scroll
    typed = classify("Input.insertText", {"text": TYPED})
    assert typed.name == "browser.type" and typed.burst and TYPED not in repr(typed)
    assert classify("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Enter", "text": "\r"}).name == "browser.submit"
    assert classify("Input.dispatchKeyEvent", {"type": "keyDown", "key": "a", "text": "a"}).name == "browser.type"
    assert classify("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Enter"}) is None
    assert classify("DOM.setFileInputFiles", {"files": ["/home/x/a.pdf"]}).name == "browser.upload"
    for read in ("Page.captureScreenshot", "Accessibility.getFullAXTree", "DOM.getBoxModel", "DOM.focus", "Target.getTargets"):
        assert classify(read, {}) is None, read
    assert classify("Network.setCookie", {}).name == "browser.cdp.network.setcookie"  # unknown: deny by default
    assert classify("Runtime.evaluate", {"expression": "1"}, agent=True) is None
    assert classify("Runtime.evaluate", {"expression": "1"}, agent=True, scripts=True).name == "browser.script"
    assert classify("Runtime.evaluate", {"expression": "1"}, agent=False, scripts=True) is None  # helpers' own reads


def test_allowed_domains_from_grant():
    guard, _, _ = guarded()
    assert allowed_domains(guard) == ["127.0.0.1"]
    guard, _, _ = guarded(scopes=["browser.*"])
    assert allowed_domains(guard) is None


def test_custom_tools_are_guarded():
    guard, _, _ = guarded()
    tools = Tools()
    ran = []

    @tools.action("Look up a price")
    def lookup_price(sku: str) -> str:
        ran.append(sku)
        return "499"

    @tools.action("Delete a record")
    async def delete_record(record_id: str) -> str:
        ran.append(record_id)
        return "deleted"

    guard_tools(guard, tools, actions={"lookup_price": "app.lookup:prices"})  # delete_record: tool.delete_record
    by_name = {t.name: t for t in tools.functions}
    assert set(by_name) == {"lookup_price", "delete_record"}
    assert by_name["lookup_price"].function(sku="A1") == "499"
    blocked = asyncio.run(by_name["delete_record"].function(record_id="r9"))
    assert blocked.startswith("Blocked by Avow: scope_denied") and "tool.delete_record" in blocked
    assert ran == ["A1"]
    assert [(e["action"], e["outcome"]) for e in guard.log.entries()] == [
        ("app.lookup:prices", "done"),
        ("tool.delete_record", "denied"),
    ]
    assert all("A1" not in str(e) and "r9" not in str(e) for e in guard.log.entries())  # arguments are not recorded


# -- a real browser through browser-use's REPL ------------------------------------------------


class Site(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        port = self.server.server_address[1]
        body = (
            '<form action="/done"><input id="q" name="q" style="width:200px"></form>'
            '<input id="f" type="file">'
            f'<p><a id="away" href="http://localhost:{port}/phish">offer</a></p>'
            f'<p><a id="redir" href="/go-away">more</a></p>'
        )
        if self.path.startswith("/go-away"):
            self.send_response(302)
            self.send_header("Location", f"http://localhost:{port}/phish")
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(f"<title>{self.path}</title>{body}".encode())


CENTER = "r = js(\"(()=>{{const b=document.querySelector('{sel}').getBoundingClientRect();return [b.x+b.width/2,b.y+b.height/2]}})()\")"


class Session:
    def __init__(self, tmp):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Site)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.other = f"http://localhost:{self.server.server_address[1]}"
        self.guard, self.events, self.resolve = guarded()
        self.loop = asyncio.new_event_loop()
        self.browser = guard_browser(self.guard, Browser("chromium", headless=True))
        env = self.loop.run_until_complete(self.browser.start())
        self.repl = Repl(tmp, env)

    def run(self, code: str) -> dict:
        return self.loop.run_until_complete(self.repl.call("exec", code, 90))

    def receipts_since(self, n: int):
        return self.guard.log.entries()[n:]

    def close(self):
        try:
            self.loop.run_until_complete(self.repl.close())
            self.loop.run_until_complete(self.browser.stop())
        finally:
            self.loop.close()
            self.server.shutdown()


@pytest.fixture(scope="module")
def bu(tmp_path_factory):
    try:
        s = Session(tmp_path_factory.mktemp("bu-workspace"))
    except Exception as e:  # no Chrome/Chromium on this machine
        pytest.skip(f"browser-use could not start a local Chromium: {e}")
    yield s
    s.close()


def scopes(entries):
    return [(e["action"], e["outcome"]) for e in entries]


def test_allowed_navigate_runs_and_is_recorded(bu):
    n = len(bu.guard.log)
    r = bu.run(f"goto_url('{bu.base}/start?token=abc'); wait_for_load(); print(page_info()['url'])")
    assert r["error"] is None and f"{bu.base}/start?token=abc" in r["output"]
    got = bu.receipts_since(n)
    assert scopes(got) == [("browser.navigate:127.0.0.1", "done")]
    assert got[0]["detail"]["target"] == f"{bu.base}/start"  # no query string in receipts


def test_blocked_navigate_does_not_run_and_the_model_sees_why(bu):
    bu.run(f"goto_url('{bu.base}/home'); wait_for_load()")
    n = len(bu.guard.log)
    r = bu.run(f"goto_url('{bu.other}/elsewhere')")
    assert "Blocked by Avow: scope_denied" in r["error"] and "browser.navigate:localhost" in r["error"]
    assert scopes(bu.receipts_since(n)) == [("browser.navigate:localhost", "denied")]
    after = bu.run("print(page_info()['url'])")  # the REPL goes on, the page did not move
    assert after["error"] is None and f"{bu.base}/home" in after["output"]
    r = bu.run(f"new_tab('{bu.other}/tab')")
    assert "Blocked by Avow" in r["error"]


def test_typing_is_recorded_without_the_text_and_enter_is_submit(bu):
    bu.run(f"goto_url('{bu.base}/form'); wait_for_load()")
    n = len(bu.guard.log)
    r = bu.run(
        CENTER.format(sel="#q") + f"; click_at_xy(*r); type_text('{TYPED}'); press_key('!'); press_key('Enter'); "
        "wait_for_load(); print(page_info()['url'])"
    )
    assert r["error"] is None and f"/done?q={TYPED}" in r["output"]  # the form was really submitted
    got = bu.receipts_since(n)
    assert scopes(got) == [
        ("browser.click:127.0.0.1", "done"),
        ("browser.type:127.0.0.1", "done"),  # one receipt for the whole run of keystrokes
        ("browser.submit:127.0.0.1", "done"),
    ]
    assert TYPED not in str(got) and TYPED not in str(bu.events)
    bu.run(f"goto_url('{bu.base}/form'); wait_for_load()")
    n = len(bu.guard.log)
    r = bu.run(f"fill_input('#q', '{TYPED}')")
    assert r["error"] is None
    got = bu.receipts_since(n)
    assert scopes(got) == [("browser.type:127.0.0.1", "done")] and got[0]["detail"]["target"] == "#q"
    assert TYPED not in str(got)


def test_unknown_and_ungranted_actions_are_denied(bu):
    bu.run(f"goto_url('{bu.base}/form'); wait_for_load()")
    n = len(bu.guard.log)
    r = bu.run("cdp('Emulation.setGeolocationOverride', latitude=1, longitude=2, accuracy=1)")
    assert "Blocked by Avow: scope_denied" in r["error"] and "browser.cdp.emulation.setgeolocationoverride" in r["error"]
    r = bu.run("import os; upload_file('#f', os.path.abspath('nothing.txt'))")
    assert "Blocked by Avow: scope_denied" in r["error"] and "browser.upload:127.0.0.1" in r["error"]
    assert scopes(bu.receipts_since(n)) == [
        ("browser.cdp.emulation.setgeolocationoverride:127.0.0.1", "denied"),
        ("browser.upload:127.0.0.1", "denied"),
    ]


def test_a_link_to_a_disallowed_host_is_reported_and_left(bu):
    bu.run(f"goto_url('{bu.base}/links'); wait_for_load()")
    n = len(bu.guard.log)
    r = bu.run(CENTER.format(sel="#away") + "; click_at_xy(*r); wait_for_load(); import time; time.sleep(0.5)")
    assert "[Avow: the page went to localhost" in r["output"]
    assert scopes(bu.receipts_since(n)) == [("browser.click:127.0.0.1", "done"), ("browser.navigate:localhost", "failed")]
    assert bu.receipts_since(n)[1]["detail"]["code"] == "bypassed"
    assert any(e["type"] == "bypassed" for e in bu.events)
    assert "about:blank" in bu.run("print(page_info()['url'])")["output"]


def test_http_get_redirects_are_checked(bu):
    n = len(bu.guard.log)
    r = bu.run(f"print(http_get('{bu.base}/plain')[:30])")
    assert r["error"] is None
    r = bu.run(f"http_get('{bu.base}/go-away')")
    assert "Blocked by Avow: scope_denied" in r["error"]
    assert scopes(bu.receipts_since(n)) == [
        ("browser.navigate:127.0.0.1", "done"),
        ("browser.navigate:localhost", "denied"),  # the redirect hop
        ("browser.navigate:127.0.0.1", "failed"),  # the request it ended
    ]


def test_receipt_chain_verifies(bu):
    bu.run(f"goto_url('{bu.base}/last'); wait_for_load()")
    assert len(bu.guard.log) >= 1
    assert bu.guard.log.verify(bu.resolve, now=NOW).ok
