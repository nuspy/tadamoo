"""The browser tools on the test back office (tests/hands/orders.py) in a real browser without a window: an order is found by its search, its panel opens, lists made of
plain elements are chosen from, the change is confirmed and waited for, each step told as a difference."""
import re
import threading
from pathlib import Path

import pytest

from tadamoo.browser import Browser, find_browser, register_browser_tools
from tadamoo.tools.registry import ToolRegistry
from tests.hands import orders

pytestmark = pytest.mark.skipif(not find_browser(), reason="needs Edge or Chrome")


@pytest.fixture
def place(tmp_path):
    web = orders.serve(0, tmp_path / "data")
    threading.Thread(target=web.serve_forever, daemon=True).start()
    registry = ToolRegistry(default_timeout=None)
    browser = Browser(tmp_path / "profile", headless=True, allow_private=True)
    register_browser_tools(registry, None, browser=browser)
    try:
        yield registry, f"http://127.0.0.1:{web.server_address[1]}/", tmp_path / "data"
    finally:
        browser.close()
        web.shutdown()


def ref(text: str, words: str) -> int:
    return int(re.search(r"\[(\d+)\][^\n]*" + re.escape(words), text)[1])


def test_an_order_is_changed_through_a_table_a_panel_lists_and_a_question(place):
    registry, url, data = place
    do = lambda name, **args: registry.execute(name, args)
    page = do("browser_open", url=url)
    found = do("browser_type", ref=ref(page, "Search"), text="giulia ferri")
    listed = do("browser_wait", contains="Page 1 of 1", seconds=10)
    assert "is on the page" in listed
    rows = do("browser_read", words=200)
    assert "4130" in rows
    now = do("browser_read", role="button")
    places = [int(n) for n in re.findall(r"\[(\d+)\] button\S* \"Edit\"", now)]
    order = [line for line in rows.splitlines() if re.match(r"\d{4}\b", line)]
    panel = do("browser_click", ref=places[next(i for i, line in enumerate(order) if line.startswith("4130"))])
    assert "Order 4130: Giulia Ferri, Parma" in panel and "Previous page" not in panel            # what opened, not the page again
    states = do("browser_click", ref=ref(panel, "State: Waiting"))
    assert "On hold" in states and "Delivery address" not in states
    do("browser_click", ref=ref(states, '"Sent"'))
    carriers = do("browser_click", ref=ref(panel, "Carrier: None"))
    do("browser_click", ref=ref(carriers, '"GLS"'))
    asked = do("browser_fill", fields=[{"ref": ref(panel, "Delivery address"), "value": "Viale Amendola 14, interno 3"}, {"ref": ref(panel, "Gift wrap"), "value": "true"},
                                       {"ref": ref(panel, "Note for the driver"), "value": "Consegnare dopo le 18"}], then_click=ref(panel, "Save changes"))
    assert "Filled 3 of 3" in asked and "Change order 4130 of Giulia Ferri?" in asked
    do("browser_click", ref=ref(asked, "Yes, change it"))
    assert "Order 4130 changed." in do("browser_wait", contains="Order 4130 changed", seconds=10)
    assert [name for name, good, _ in orders.judged(data) if not good] == []


MADE = """<body><div role=button tabindex=0 id=open>Carrier</div><div id=list hidden><div role=option style="cursor:pointer">BRT</div><div role=option style="cursor:pointer">GLS</div></div>
<div style="cursor:pointer" id=card>Plain card</div><i class="fa fa-trash" style="cursor:pointer;display:inline-block;width:20px;height:20px" id=x></i><ul role=listbox><li role=option>one</li><li role=option>two</li></ul>
<button id=later>Later</button><div contenteditable aria-label=Notes>old</div><p id=said></p><script>
const say = t => { said.textContent = t; };
open.onclick = 0; document.getElementById('open').addEventListener('click', () => { list.hidden = !list.hidden; });
for (const o of list.children) o.addEventListener('click', () => { list.hidden = true; say('chosen ' + o.textContent); });
later.onclick = () => setTimeout(() => say('ready now'), 3000);
card.addEventListener('click', () => say('card pressed')); x.addEventListener('click', () => say('icon pressed'));
</script></body>"""


@pytest.fixture(params=["tadamoo", "agent-browser"])
def made(request, tmp_path):
    """A page whose controls are plain elements that a script makes pressable, in either driver."""
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from tadamoo import vendored
    from tadamoo.browser_ab import AbCli, AgentBrowser

    class Page(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(MADE.encode("utf-8"))

    web = HTTPServer(("127.0.0.1", 0), Page)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    if request.param == "agent-browser":
        exe, _ = vendored.find("agent-browser")
        if not exe:
            pytest.skip("agent-browser is not here")
        browser = AgentBrowser(AbCli([exe], "tadamoo-hands", tmp_path / "c.json", tmp_path / "h", executable=find_browser()), headless=True, allow_private=True)
    else:
        browser = Browser(tmp_path / "profile", headless=True, allow_private=True)
    registry = ToolRegistry(default_timeout=None)
    register_browser_tools(registry, None, browser=browser)
    try:
        yield lambda name, **args: registry.execute(name, args), f"http://127.0.0.1:{web.server_address[1]}/"
    finally:
        browser.close()
        web.shutdown()


def test_controls_made_of_plain_elements_are_seen_and_worked(made):
    do, url = made
    page = do("browser_open", url=url)
    assert "chosen GLS" in do("browser_select", ref=ref(page, "Carrier"), value="gls")                  # the list opens when it is pressed: opened, and its choice pressed
    assert "card pressed" in do("browser_click", ref=ref(page, "Plain card"))
    assert "icon pressed" in do("browser_click", ref=ref(page, "icon x"))                               # no words on it: named by what it is called in the page
    assert '"one"' in page and '"two"' in page
    import time
    start = time.time()
    assert "did not change" in do("browser_wait", seconds=1)
    do("browser_click", ref=ref(page, "Later"))
    assert "The page changed" in do("browser_wait", seconds=30) and time.time() - start < 15             # without words it ends with the change
    refused = do("browser_select", ref=ref(page, "Carrier"), value="DHL")["error"]
    assert "'DHL'" in refused and "BRT; GLS" in refused                                                 # what there is to choose from
    assert "new words" in do("browser_fill", fields=[{"ref": ref(page, "Notes"), "value": "new words"}])


def test_what_a_page_brings_as_it_is_scrolled_is_all_there_after_a_scroll(tmp_path):
    from tests.hands import trip
    web = trip.serve(0, tmp_path / "data")
    threading.Thread(target=web.serve_forever, daemon=True).start()
    registry = ToolRegistry(default_timeout=None)
    browser = Browser(tmp_path / "profile", headless=True, allow_private=True)
    register_browser_tools(registry, None, browser=browser)
    do = lambda name, **args: registry.execute(name, args)
    try:
        page = do("browser_open", url=f"http://127.0.0.1:{web.server_address[1]}/")
        do("browser_type", ref=ref(page, "Where to"), text="Porto")
        do("browser_wait", contains="Portofino", seconds=5)
        do("browser_click", ref=ref(do("browser_read", role="button"), '"Porto"'))
        for name, month, day in (("Arrival", 2, "12"), ("Departure", 2, "15")):
            opened = do("browser_click", ref=ref(page, name))
            for _ in range(month):
                opened = do("browser_click", ref=ref(do("browser_read", contains="Next month"), "Next month"))
            do("browser_click", ref=ref(do("browser_read", contains=day), f'"{day}"'))
        few = do("browser_click", ref=ref(page, '"Search"'))
        assert "Foz Mar" not in few and "browser_scroll" in few                                         # what is missing is said, with the way to it
        whole = do("browser_scroll")
        assert "The page is whole now." in whole and "Foz Mar" in whole and "Matosinhos Inn" in whole and "browser_scroll brings" not in whole
    finally:
        browser.close()
        web.shutdown()


def test_the_site_answers_only_a_browser(place):
    import urllib.error
    import urllib.request
    with pytest.raises(urllib.error.HTTPError):
        urllib.request.urlopen(place[1] + "api/orders")
