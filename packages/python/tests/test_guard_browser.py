"""The guard with a real Chromium browser and a local website. Skipped when Playwright or its
browser is not installed. The agent may use 127.0.0.1; "localhost" is a different host."""
from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from avow.guard import ActionBlocked  # noqa: E402
from avow.guard.playwright import GuardedPage  # noqa: E402
from test_guard import make  # noqa: E402


HITS = []


class Site(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        HITS.append((self.headers.get("Host", "").split(":")[0], self.path))
        port = self.server.server_address[1]
        other = f"http://localhost:{port}"
        pages = {
            "/": f'<h1>Home</h1><form action="/search"><input id="q" name="q"></form>'
                 f'<a id="away" href="{other}/phish">offer</a>'
                 f'<button id="js" onclick="location.href=\'{other}/js\'">go</button>'
                 f'<a id="redir" href="/redirect">next</a>',
            "/search": "<h1>Results</h1>",
        }
        path = self.path.split("?")[0]
        if path == "/redirect":
            self.send_response(302)
            self.send_header("Location", f"{other}/landing")
            self.end_headers()
            return
        body = pages.get(path, "<h1>Other site</h1>").encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture(scope="module")
def site():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv.server_address[1]
    srv.shutdown()


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as e:  # browser binaries not installed
            pytest.skip(f"chromium not available: {e}")
        yield b
        b.close()


def test_real_browser(site, browser):
    guard, events, resolve = make({
        "scopes": ["browser.navigate:127.0.0.1", "browser.click:127.0.0.1", "browser.type:127.0.0.1", "browser.submit:127.0.0.1"],
        "limits": {"max_actions_per_minute": 100},
    })
    raw = browser.new_page()
    page = GuardedPage(guard, raw, screenshots=True)
    base = f"http://127.0.0.1:{site}"

    page.goto(base + "/")
    assert page.inner_text("h1") == "Home"

    # typing and Enter: allowed; the search lands on the same site
    page.fill("#q", "private customer name")
    page.press("#q", "Enter")
    raw.wait_for_url("**/search?**")
    assert page.inner_text("h1") == "Results"

    # the agent asks for another site: refused before the browser moves
    with pytest.raises(ActionBlocked):
        page.goto(f"http://localhost:{site}/")
    assert "127.0.0.1" in page.url

    # a link, a script and a server redirect that lead to another site: all aborted
    for sel in ("#away", "#js", "#redir"):
        page.goto(base + "/")
        page.click(sel)
        raw.wait_for_timeout(300)
        assert "localhost" not in page.page.url, sel  # Chrome shows its "blocked" page or stays

    # the other site never received a single request
    assert [h for h in HITS if h[0] == "localhost"] == []
    assert ("127.0.0.1", "/redirect") in HITS

    log = guard.log.entries()
    denied = [e for e in log if e["outcome"] == "denied"]
    assert [e["action"] for e in denied] == ["browser.navigate:localhost"] * 4
    assert all(e["detail"]["code"] == "scope_denied" for e in denied)
    assert sum(1 for e in events if e["type"] == "blocked") == 4
    assert "private customer name" not in "".join(guard.log.receipts)
    assert "private customer name" not in str(log)
    shots = [ev for e in log for ev in e.get("evidence", [])]
    assert shots and all(s["hash"].startswith("sha256:") for s in shots)
    assert guard.log.verify(resolve).ok


def test_safety_net_when_routing_is_bypassed(site, browser):
    guard, events, _ = make({"scopes": ["browser.navigate:127.0.0.1"], "limits": {}})
    raw = browser.new_page()
    page = GuardedPage(guard, raw)
    page.goto(f"http://127.0.0.1:{site}/")
    raw.unroute("**/*")  # simulate a path the routing does not see
    raw.goto(f"http://localhost:{site}/x")
    raw.wait_for_timeout(300)
    assert raw.url == "about:blank"
    last = guard.log.entries()[-1]
    assert (last["action"], last["outcome"], last["detail"]["code"]) == ("browser.navigate:localhost", "failed", "bypassed")
    assert events[-1]["type"] == "bypassed"
