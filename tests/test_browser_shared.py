"""The Chrome every conversation shares (tadamoo/browser_shared.py), a real one started in the taskbar with a profile of the test's: each conversation has its own window and
does not touch the pages of another, works while its window is minimized, takes a picture there, and calls the person to it and goes on by itself when they have done."""
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from tadamoo import browser_shared, vendored
from tadamoo.browser import Browser, find_browser, register_browser_tools
from tadamoo.browser_ab import AbCli, AgentBrowser
from tadamoo.tools.registry import ToolRegistry

pytestmark = pytest.mark.skipif(sys.platform != "win32" or not find_browser(), reason="needs a Windows desktop with Edge or Chrome")
PAGE = """<title>%s</title><body><h1>%s</h1><button id=b>Press</button><button id=w>Window</button><a href="/linked" target="_blank">Linked</a>
<div id=check style="width:320px;height:90px"><form action="/captcha" style="height:80px"><p>Are you a person?</p></form></div><p id=said></p><script>
b.onclick = () => { said.textContent = 'pressed here'; }; w.onclick = () => window.open('/child'); </script>"""


@pytest.fixture(scope="module")
def web():
    class Site(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write((PAGE % (self.path, self.path)).encode("utf-8"))

    server = HTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


@pytest.fixture(scope="module")
def chrome(tmp_path_factory):
    root = tmp_path_factory.mktemp("shared")
    first = browser_shared.SharedBrowser(root, port=9370)
    assert first.start(find_browser())
    yield root
    first._quietly(lambda: first.ask("Browser.close"))


@pytest.fixture(params=["agent-browser", "tadamoo"])
def talk(request, chrome, tmp_path):
    """Makes the browser tools of a new conversation, in either driver."""
    exe, _ = vendored.find("agent-browser")
    if request.param == "agent-browser" and not exe:
        pytest.skip("agent-browser is not here")
    made = []

    def new():
        shared, registry = browser_shared.SharedBrowser(chrome, port=9370), ToolRegistry(default_timeout=None)
        if request.param == "agent-browser":
            browser = AgentBrowser(AbCli([exe], f"tadamoo-shared-{uuid.uuid4().hex[:8]}", tmp_path / "c.json", tmp_path / "h", cdp_url=shared.url), shared=shared)
        else:
            browser = Browser(tmp_path / "p", cdp_url=shared.url)
        register_browser_tools(registry, None, browser=browser)
        browser.shared = shared
        made.append(browser)
        return lambda name, **args: registry.execute(name, args), browser

    yield new
    for browser in made:
        browser.close()


def states(shared):
    return {shared.ask("Browser.getWindowForTarget", {"targetId": p})["bounds"]["windowState"] for p in shared.pages()}


def ref(text, words):
    line = next(line for line in text.splitlines() if words in line and line.startswith("["))
    return int(line[1:line.index("]")])


def test_two_conversations_do_not_touch_each_others_pages_and_work_in_the_taskbar(talk, web):
    (one, a), (two, b) = talk(), talk()
    first = one("browser_open", url=web + "/one")
    second = two("browser_open", url=web + "/two")
    assert "Title: /one" in first and "Title: /two" in second and "Title: /one" in one("browser_read") and "Title: /two" in two("browser_read")
    start = time.time()
    assert "pressed here" in one("browser_click", ref=ref(first, '"Press"')) and time.time() - start < 3
    assert "pressed here" not in two("browser_read")
    assert states(a.shared) == states(b.shared) == {"minimized"}
    assert len(a.screenshot()) > 5000 and states(a.shared) == {"minimized"}                   # a picture of a window that is not painted
    a.close()
    assert "Title: /two" in two("browser_read")                                                 # one ends, the other goes on


def test_what_a_page_opens_belongs_to_its_conversation_and_stays_in_the_taskbar(talk, web):
    (one, a), (two, b) = talk(), talk()
    page = one("browser_open", url=web + "/one")
    two("browser_open", url=web + "/two")
    assert "Title: /child" in one("browser_click", ref=ref(page, '"Window"'))
    assert "Title: /two" in two("browser_read") and states(a.shared) == {"minimized"}
    assert len(a.shared.pages()) == 2 and len(b.shared.pages()) == 1


def test_the_person_is_called_to_the_window_and_the_work_goes_on_when_they_have_done(talk, web):
    do, browser = talk()
    assert "browser_person" not in do("browser_open", url=web + "/person")                       # nobody can be called: it is not proposed
    asked = []

    def person(payload, done):
        asked.append((payload["kind"], payload["facts"]["what"], states(browser.shared)))
        assert not done()
        browser.evaluate("document.getElementById('check').remove()")                             # the person passes the check
        return "done" if done() else "stuck"
    browser.person = person
    assert "browser_person" in do("browser_open", url=web + "/person", reload=True)
    out = do("browser_person", what="Conferma che sei una persona", until="Press")                # words the page has already do not end the wait
    assert out.startswith("The person did it.") and asked == [("browser_person", "Conferma che sei una persona", {"normal"})]
    assert states(browser.shared) == {"minimized"}                                               # back where it was
    browser.person = lambda payload, done: "cannot"
    assert "cannot do it" in do("browser_person", what="x")


def test_another_data_folder_has_another_browser_and_a_server_without_a_desktop_none(tmp_path, monkeypatch):
    from serve.userdata import default_dir
    import os
    from pathlib import Path
    usual = default_dir(os.name, sys.platform, {k: v for k, v in os.environ.items() if k != "TADAMOO_DATA"}, str(Path.home()))
    assert browser_shared.port_for(Path(usual)) == browser_shared.PORT and browser_shared.port_for(tmp_path) != browser_shared.PORT      # a test never reaches the person's
    monkeypatch.setattr(browser_shared.sys, "platform", "linux")
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    assert browser_shared.default_window() == "hidden"
    monkeypatch.setenv("DISPLAY", ":0")
    assert browser_shared.default_window() == "minimized"
