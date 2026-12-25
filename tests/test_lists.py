"""All the rows of a long list, wherever it is: a page that keeps only the rows in view, one that turns pages, a check made for people that is left to the person,
and a Windows program with hundreds of rows. Real browser, real program."""
import re
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from tadamoo import acting, vendored
from tadamoo.browser import Browser, find_browser, register_browser_tools
from tadamoo.browser_ab import AbCli, AgentBrowser
from tadamoo.tools.registry import ToolRegistry
from tests.hands import orders

VIRTUAL = """<title>Customers</title><nav><a href=/a>Home</a><a href=/b>Help</a></nav><h1>Customers</h1><div id=box style="height:400px;overflow:auto"><div id=all style="position:relative"></div></div><script>
const N = 1000, H = 32; all.style.height = N * H + 'px';
const make = i => { const d = document.createElement('div'); d.className = 'row'; d.style.cssText = `position:absolute;top:${i * H}px;height:${H}px`;
  d.append(Object.assign(document.createElement('div'), { textContent: 'Customer ' + i }), Object.assign(document.createElement('div'), { textContent: i % 7 ? 'active' : 'late' })); d.style.display = 'flex'; return d; };
const draw = () => { const a = Math.floor(box.scrollTop / H); all.replaceChildren(...Array.from({ length: 16 }, (_, i) => a + i).filter(i => i < N).map(make)); };
box.onscroll = draw; draw();</script>"""
CHECK = """<title>Check</title><button>Go on</button><form action="/captcha" style="height:90px;width:300px"><label><input type=checkbox id=c> I am a person</label></form>
<script>c.onclick = () => { document.title = 'TOUCHED'; }</script>"""
LATE = """<title>Rooms</title><h1>Rooms</h1><div id=all></div><p id=end>Loading more…</p><script>
let n = 0, busy = false; const more = async () => { if (busy || n >= 18) return; busy = true; await new Promise(r => setTimeout(r, 400));
  for (let i = 0; i < 6; i++, n++) { const d = document.createElement('div'); d.className = 'card'; d.style.height = '240px'; d.innerHTML = `<h3>Room ${n}</h3><p>${40 + n} a night</p><button>Choose</button>`;
    const name = 'Room ' + n; d.querySelector('button').onclick = () => { document.title = 'Chosen ' + name; }; all.append(d); }
  busy = false; if (n >= 18) end.remove(); };
new IntersectionObserver(e => { if (e[0].isIntersecting) more(); }).observe(end); more();</script>"""
PROGRAM = """Add-Type -AssemblyName System.Windows.Forms
$f = New-Object Windows.Forms.Form -Property @{ Text = 'Long list test'; Width = 600; Height = 420 }
$l = New-Object Windows.Forms.ListView -Property @{ View = 'Details'; FullRowSelect = $true; Dock = 'Fill' }
[void]$l.Columns.Add('Code', 120); [void]$l.Columns.Add('Name', 300)
0..299 | % { $r = New-Object Windows.Forms.ListViewItem "C$_"; [void]$r.SubItems.Add("Customer number $_"); [void]$l.Items.Add($r) }
$f.Controls.Add($l); [void]$f.ShowDialog()"""

needs_browser = pytest.mark.skipif(not find_browser(), reason="needs Edge or Chrome")


@pytest.fixture(params=["tadamoo", "agent-browser"])
def do(request, tmp_path):
    exe, _ = vendored.find("agent-browser")
    if request.param == "agent-browser" and not exe:
        pytest.skip("agent-browser is not here")
    if request.param == "tadamoo":
        browser = Browser(tmp_path / "p", headless=True, allow_private=True)
    else:
        browser = AgentBrowser(AbCli([exe], f"lists-{tmp_path.name[-10:]}", tmp_path / "c.json", tmp_path / "h", executable=find_browser()), headless=True, allow_private=True)
    registry = ToolRegistry(default_timeout=None)
    register_browser_tools(registry, None, browser=browser)
    yield lambda name, **args: registry.execute(name, args)
    browser.close()


def served(page):
    class Site(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(page.encode("utf-8"))

    server = HTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_address[1]}/"


def ref(text, words):
    return int(re.search(r"\[(\d+)\][^\n]*" + re.escape(words), text)[1])


def test_windows_of_a_list_are_laid_one_on_the_other():
    assert acting.merge_rows([], ["a", "b"]) == ["a", "b"]
    assert acting.merge_rows(["a", "b", "c"], ["b", "c", "d"]) == ["a", "b", "c", "d"]
    assert acting.merge_rows(["a", "x", "x"], ["x", "x", "b"]) == ["a", "x", "x", "b"]             # two rows with the same words stay two
    assert acting.merge_rows(["a", "b", "c"], ["b"]) == ["a", "b", "c"]
    assert acting.merge_rows(["a", "b"], ["d", "e"]) == ["a", "b", "d", "e"]


@needs_browser
def test_a_list_that_keeps_only_the_rows_in_view_is_gathered_whole(do):
    do("browser_open", url=served(VIRTUAL))
    out = do("browser_rows", contains="late")
    assert "1000 rows, the whole list. 143 with 'late':" in out and "\n1. Customer 0 | late" in out and "\n995. Customer 994 | late" in out
    found = do("browser_rows", until="customer 700 ")
    assert "is in row 701" in found and "Customer 700" in do("browser_read", words=300)              # and the page stands there


@needs_browser
def test_a_list_that_loads_when_its_end_comes_into_view_is_whole_only_at_its_end_and_its_twin_buttons_say_their_row(do):
    do("browser_open", url=served(LATE))
    out = do("browser_rows")
    assert "18 rows, the whole list." in out and "18. Room 17 | 57 a night" in out
    found = do("browser_rows", until="Room 13")
    assert "is in row 14" in found and re.search(r'\[\d+\] button(\[submit\])? "Choose" in the row: Room 13 53 a night', found)
    do("browser_click", ref=ref(found, '"Choose" in the row: Room 13'))
    assert "Chosen Room 13" in do("browser_read")


@needs_browser
def test_a_wait_without_words_ends_at_once_when_the_page_is_already_another(do):
    do("browser_open", url=served("<title>w</title><p id=p>one</p><script>setTimeout(() => { p.textContent = 'two'; }, 5000)</script>"))
    time.sleep(5)
    start = time.monotonic()
    out = do("browser_wait", seconds=20)
    assert "two" in out and "has changed since" in out and time.monotonic() - start < 8


@needs_browser
def test_a_list_in_pages_is_gathered_through_them_and_the_reading_says_there_is_more(do, tmp_path):
    web = orders.serve(0, tmp_path / "data")
    threading.Thread(target=web.serve_forever, daemon=True).start()
    try:
        do("browser_open", url=f"http://127.0.0.1:{web.server_address[1]}/")
        do("browser_wait", contains="Page 1 of 6")
        assert "browser_rows gathers all of it" in do("browser_read")
        out = do("browser_rows")
        rows = re.findall(r"^\d+\. (4\d\d\d) \|", out, re.M)
        assert rows == [str(4100 + i) for i in range(43)] and "(page 6)" in out and "43 rows, the whole list" in out
    finally:
        web.shutdown()


@needs_browser
def test_a_check_made_for_people_is_not_pressed(do):
    page = do("browser_open", url=served(CHECK))
    box = ref(page, "I am a person")
    assert "only the person passes it" in do("browser_click", ref=box)["error"]
    assert "only the person passes it" in str(do("browser_fill", fields=[{"ref": box, "value": "true"}]))
    assert "TOUCHED" not in do("browser_read") and not isinstance(do("browser_click", ref=ref(page, "Go on")), dict)      # the rest of the page works


@pytest.mark.skipif(sys.platform != "win32" or not vendored.find("agent-desktop")[0], reason="needs Windows and agent-desktop")
def test_all_the_rows_of_a_windows_program_are_told_and_the_tree_says_they_are_more(tmp_path):
    from tadamoo.computer import register_computer_tools
    from tadamoo.computer.agent_desktop import AdCli, AgentDesktopBackend
    script = tmp_path / "long.ps1"
    script.write_text(PROGRAM, encoding="utf-8")
    program = subprocess.Popen(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-ExecutionPolicy", "Bypass", "-File", str(script)])
    registry = ToolRegistry(default_timeout=None)
    register_computer_tools(registry, None, backend=AgentDesktopBackend(AdCli([vendored.find("agent-desktop")[0]])), auto=lambda: True)
    do = lambda name, **args: registry.execute(name, args)
    try:
        window = None
        for _ in range(40):
            window = re.search(r"\[(\d+)\] 'Long list test'", str(do("computer_list_windows")))
            if window:
                break
            time.sleep(0.5)
        number = int(window[1])
        tree = do("computer_ui_tree", window=number)
        assert "rows more, at least): computer_rows gives all its rows" in tree
        out = do("computer_rows", window=number, contains="number 29")
        assert "300 rows, the whole list. 11 with 'number 29':" in out and "300. C299 | Customer number 299" in out
        assert "is in row 251, brought into view" in do("computer_rows", window=number, until="Customer number 250")
        assert "C250" in do("computer_ui_tree", window=number, contains="C250")
    finally:
        program.terminate()
