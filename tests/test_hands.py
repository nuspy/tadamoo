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


def test_the_site_answers_only_a_browser(place):
    import urllib.error
    import urllib.request
    with pytest.raises(urllib.error.HTTPError):
        urllib.request.urlopen(place[1] + "api/orders")
