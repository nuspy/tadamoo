"""The bridge to the person's desktop: the helper's closed list of operations, a whole request over its real pipe with the key it writes,
the computer tools done through it from a process outside the desktop, and the scheduled task that starts it at login."""
import secrets
import sys
import threading
import time

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="named pipes and sessions are Windows'")

import tadamoo.desktop as desktop  # noqa: E402
from tadamoo.computer.backend import Monitor, Window  # noqa: E402
from tadamoo.desktop import bridge, helper  # noqa: E402


class FakeBackend:
    name, gestures, clipboard, tree_note = "fake", False, False, ""

    def __init__(self):
        self.moves = []

    def unavailable(self):
        return ""

    def monitors(self):
        return [Monitor(1, 0, 0, 1920, 1080, True)]

    def windows(self):
        return [Window(7, "Inbox", "mail.exe", 10, 20, 800, 600, True, False)]

    def capture(self, left, top, width, height, out_width, out_height):
        return b"\x89PNG-" + bytes([out_width % 256])

    def move_to(self, x, y):
        self.moves.append((x, y))

    def cursor(self):
        return (5, 6)


@pytest.fixture
def running(tmp_path, monkeypatch):
    """A helper serving its real pipe (named for this test) with its key in a data folder of the test."""
    monkeypatch.setenv("TADAMOO_DATA", str(tmp_path / "data"))
    name = "t" + secrets.token_hex(6)
    monkeypatch.setattr(desktop.getpass, "getuser", lambda: name)
    opened, fake = [], FakeBackend()
    monkeypatch.setattr(helper.os, "startfile", lambda target: opened.append(target), raising=False)
    h = helper.Helper()
    monkeypatch.setattr(h, "backend", lambda choice: fake)
    threading.Thread(target=h.serve, daemon=True).start()
    end = time.monotonic() + 10
    while not desktop.key_file().exists() and time.monotonic() < end:
        time.sleep(0.05)
    return opened, fake


def test_a_request_goes_over_the_real_pipe_with_the_key_the_helper_wrote(running):
    opened, _ = running
    assert bridge.call("ping")["session"] == desktop.session_id()
    assert bridge.call("open_url", {"url": "https://accounts.google.com/o/oauth2/auth?x=1"}) == "opened"
    assert opened == ["https://accounts.google.com/o/oauth2/auth?x=1"]
    for op, args, why in (("open_url", {"url": "file:///C:/Windows/system32/calc.exe"}, "only http"), ("open_path", {"path": "C:/no/such/thing"}, "no file"),
                          ("run_visible", {"command": "calc.exe"}, "a list"), ("format_disk", {}, "not something"),
                          ("computer", {"method": "__class__"}, "not a computer primitive")):
        with pytest.raises(bridge.DesktopError, match=why):
            bridge.call(op, args)
    assert opened == ["https://accounts.google.com/o/oauth2/auth?x=1"]                      # nothing refused was opened


def test_a_wrong_key_is_refused_and_no_helper_says_how_it_starts(running, monkeypatch):
    desktop.key_file().write_bytes(b"not the key")
    with pytest.raises(bridge.DesktopUnavailable, match="key"):
        bridge.call("ping")
    nobody = "nobody" + secrets.token_hex(4)
    monkeypatch.setattr(desktop.getpass, "getuser", lambda: nobody)                     # a pipe nobody serves
    with pytest.raises(bridge.DesktopUnavailable, match="TaDaMoo Desktop Helper"):
        bridge.call("ping")


def test_outside_the_desktop_the_computer_tools_work_through_the_helper(running, monkeypatch):
    _, fake = running
    from tadamoo.computer.backend import pick_backend
    monkeypatch.setenv(desktop.FORCE_ENV, "1")
    backend = pick_backend("auto")
    assert isinstance(backend, bridge.BridgeBackend) and backend.unavailable() == ""
    assert backend.monitors() == [Monitor(1, 0, 0, 1920, 1080, True)]
    assert backend.windows()[0].title == "Inbox" and backend.cursor() == (5, 6)
    assert backend.capture(0, 0, 100, 100, 50, 50) == b"\x89PNG-2"
    backend.move_to(40, 50)
    assert fake.moves == [(40, 50)]
    monkeypatch.setenv(desktop.FORCE_ENV, "0")
    assert not isinstance(pick_backend("native"), bridge.BridgeBackend)


def test_the_agents_tool_and_the_sign_in_open_pages_through_the_helper(running, monkeypatch):
    opened, _ = running
    from tadamoo.desktop.tools import register_desktop_tools
    from tadamoo.tools.registry import ToolRegistry
    monkeypatch.setenv(desktop.FORCE_ENV, "1")
    registry = ToolRegistry()
    register_desktop_tools(registry)
    assert "open on the person's screen" in registry.execute("open_on_desktop", {"target": "https://example.com/login"})
    assert "no file or folder" in registry.execute("open_on_desktop", {"target": "relative/path.txt"})
    assert desktop.open_url("https://example.com/second") and opened[-2:] == ["https://example.com/login", "https://example.com/second"]
    with pytest.raises(ValueError):
        desktop.open_url("javascript:alert(1)")


def test_the_scheduled_task_starts_it_at_this_users_logon_in_their_session_and_again_after_a_failure():
    xml = helper.task_xml(r"C:\TaDaMoo\.venv\Scripts\pythonw.exe", r"C:\TaDaMoo", r"PLUTO\anna & co")
    assert "<LogonTrigger><Enabled>true</Enabled><UserId>PLUTO\\anna &amp; co</UserId></LogonTrigger>" in xml
    assert "<LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel>" in xml
    assert "<RestartOnFailure><Interval>PT1M</Interval>" in xml and "<MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>" in xml
    assert "<Arguments>-m tadamoo.desktop.helper</Arguments>" in xml and "<ExecutionTimeLimit>PT0S</ExecutionTimeLimit>" in xml


def test_registering_the_task_reads_the_answer_of_schtasks_in_any_code_page(monkeypatch):
    # The setup runs Python in UTF-8 mode while schtasks answers in the console's code page: a byte that is not UTF-8 must not break the reading.
    import subprocess
    import types
    seen = []
    real_run = subprocess.run

    def fake_run(command, **kwargs):
        seen.append(kwargs)
        raw = real_run([sys.executable, "-c", "import sys; sys.stdout.buffer.write(b'ok \x85')"], capture_output=True).stdout
        return types.SimpleNamespace(returncode=0, stdout=raw.decode("utf-8", kwargs.get("errors", "strict")), stderr="")

    monkeypatch.setattr(helper.subprocess, "run", fake_run)
    assert "ready for" in helper.register(start=True)
    assert len(seen) == 2 and all(k.get("errors") == "replace" for k in seen)
