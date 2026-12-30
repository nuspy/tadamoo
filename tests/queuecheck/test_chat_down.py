"""The way to the end of a chat, in both chats and on a phone and a desktop: a round button with a down arrow appears only while more than 20 lines are below the last one in view, a
click takes the chat quickly to its end and the button goes; real browser, test server with its own data folder."""
import time

import pytest

from queuecheck.harness import Browser, Server, browser_exe

pytestmark = [pytest.mark.gui, pytest.mark.skipif(not browser_exe(), reason="no headless browser")]

FILL = """
const box = document.getElementById(%s), other = document.getElementById(%s);
other.hidden = true; box.hidden = false;
box.querySelectorAll('.fake').forEach(e => e.remove());
for (let i = 0; i < 160; i++) { const p = document.createElement('p'); p.className = 'fake'; p.style.margin = '0'; p.textContent = 'line ' + i; box.append(p); }
return 1;
"""
STATE = """
const b = document.querySelector('.chat-down'); const box = document.getElementById(%s);
const s = (box.scrollHeight > box.clientHeight + 1 && getComputedStyle(box).overflowY !== 'visible') ? box : document.scrollingElement;
const line = parseFloat(getComputedStyle(box).lineHeight);
return { shown: !!b && !b.hidden && b.offsetParent !== null, lines: (s.scrollHeight - s.scrollTop - s.clientHeight) / line, own: s === box };
"""


@pytest.fixture(scope="module")
def app():
    server, browser = Server("chatdown"), None
    try:
        browser = Browser()
        yield server, browser
    finally:
        if browser:
            browser.close()
        server.close()


def scroll(b, box, to):
    """Scrolls the box (or the page when the page is what scrolls) to `to` lines from the end."""
    b.ev("""const box = document.getElementById(%r); const s = (box.scrollHeight > box.clientHeight + 1 && getComputedStyle(box).overflowY !== 'visible') ? box : document.scrollingElement;
            const line = parseFloat(getComputedStyle(box).lineHeight); s.scrollTop = s.scrollHeight - s.clientHeight - %f * line; return 1;""" % (box, float(to)))
    time.sleep(0.25)


@pytest.mark.parametrize("screen", ["desktop 1280x800", "phone 390x844"])
@pytest.mark.parametrize("tab,box,other", [("#tab-chat", "msgs", "amsgs"), ("#tab-agent", "amsgs", "msgs")])
def test_the_button_shows_only_far_from_the_end_and_a_click_goes_there(app, screen, tab, box, other):
    server, b = app
    b.screen(screen)
    b.open(server.url + "?lang=en")
    b.click(tab)
    b.ev(FILL % (repr(box), repr(other)))
    time.sleep(0.3)
    scroll(b, box, 60)
    st = b.ev(STATE % repr(box))
    assert st["lines"] > 20 and st["shown"], st                          # far from the end: the button is there
    scroll(b, box, 12)
    st = b.ev(STATE % repr(box))
    assert st["lines"] < 20 and not st["shown"], st                      # near the end: no button
    scroll(b, box, 40)
    assert b.ev(STATE % repr(box))["shown"]
    label = b.ev("return document.querySelector('.chat-down').getAttribute('aria-label')")
    assert label == "Scroll to the end of the chat"
    size = b.ev("const r = document.querySelector('.chat-down').getBoundingClientRect(); return {w: r.width, h: r.height, top: r.top, bottom: r.bottom, vh: innerHeight, ctop: document.getElementById('composer').getBoundingClientRect().top}")
    assert size["w"] >= 44 and size["h"] >= 44                           # a touch target
    assert size["bottom"] <= size["ctop"] + 1 and size["top"] >= 0, size  # over the composer, inside the window
    b.click(".chat-down")
    time.sleep(0.9)
    st = b.ev(STATE % repr(box))
    assert st["lines"] < 1 and not st["shown"], st                        # at the end, and the button went
