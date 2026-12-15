"""The parts that live without TaDaMoo's server: the clipboard history as a program of its own (one copy only), and the voice service that lets
the voice of the personality and the avatar go when the server is off, keeping the speech to text for dictation."""
import re
import threading
import uuid
from pathlib import Path

from callbridge import clipboard_history
from test_service_desktop import FakeDesktop
from voice import clipboard_service, server_watch


def test_the_clipboard_history_runs_on_its_own_takes_its_keys_once_and_a_second_copy_leaves(tmp_path, monkeypatch):
    monkeypatch.setattr(clipboard_history, "_default_dir", lambda: tmp_path / "clip")
    monkeypatch.setattr(clipboard_history, "_current", None)
    monkeypatch.setattr(clipboard_service, "MUTEX", "Local\\TaDaMooClipboardTest-" + uuid.uuid4().hex)
    desk = FakeDesktop()
    import callbridge.desktop as desktop_pkg
    monkeypatch.setattr(desktop_pkg, "platform", lambda: desk)
    result = []
    first = threading.Thread(target=lambda: result.append(clipboard_service.main([])), daemon=True)
    first.start()
    assert desk.overlay.entered.wait(10)
    assert [h.name for h in desk.hooks] == ["appunti"] and desk.hooks[0].started
    assert clipboard_service.main([]) == 0 and len(desk.hooks) == 1                  # the second copy leaves without taking the keys again
    desk.overlay.quit()
    first.join(10)
    assert result == [0] and desk.hooks[0].stopped


class Functions:
    def __init__(self):
        self.released = []

    def release(self, names):
        self.released.append(tuple(names))
        return list(names)


def _watch(answers, talking=lambda: False):
    """Run the watch over a list of server answers, one per check, and stop when they are used up."""
    stop, f, seen = threading.Event(), Functions(), iter(answers)

    def up(_url):
        try:
            return next(seen)
        except StopIteration:
            stop.set()
            return True
    server_watch.run(f, lambda: "http://127.0.0.1:1", talking, stop, up=up, every=0)
    return f.released


def test_the_voice_and_the_avatar_go_once_the_server_is_off_for_two_checks_and_the_speech_to_text_stays():
    assert _watch([True, False, True, False]) == []                                     # one missed answer is not off
    assert _watch([True, False, False, False, False]) == [("tts", "avatar")]          # off: released once, not at every check
    assert "stt" not in server_watch.WAITING


def test_an_open_conversation_keeps_the_voice_until_it_ends():
    open_now = iter([True, True, False])
    assert _watch([False, False, False, False], talking=lambda: next(open_now, False)) == [("tts", "avatar")]


TRAY = Path(__file__).resolve().parents[2] / "tools" / "windows" / "tray" / "TrayApp.cs"


def _between(text, start, end):
    text = text[text.index(start):]
    return text[:text.index(end)]


def test_turn_on_brings_back_the_clipboard_history_that_turn_off_everything_ended():
    """"Turn off everything" stops the clipboard history and says it stays off until Turn on: Turn on starts it again when it was on."""
    tray = TRAY.read_text(encoding="utf-8")
    assert re.search(r'Tr\.T\("Accendi", "Turn on"\), supOk, \(\) => Do\(TurnOn\)\)', tray)
    turn_on = _between(tray, "async Task TurnOn()", "bool ClipboardOn")
    assert "voice.Start" in turn_on and "if (TakeBackClipboard() || ClipboardOn) _ = Task.Run(StartClipboard);" in turn_on
    assert "clip.Stop();" in _between(tray, "void TurnOff(bool everything)", "async Task TurnOn()")


def test_turn_off_everything_marks_the_clipboard_switch_off_and_turn_on_or_the_next_start_puts_it_back():
    tray = TRAY.read_text(encoding="utf-8")
    off = _between(tray, "if (everything)\n", "async Task TurnOn()")
    assert 'WriteState("clipboard_resume", ClipboardOn ? "on" : "off");' in off and 'WriteState("clipboard", "off");' in off and "clip.Stop();" in off
    take_back = _between(tray, "bool TakeBackClipboard()", "void StartClipboard()")
    assert 'ReadState("clipboard_resume") != "on") return false;' in take_back and 'WriteState("clipboard", "on");' in take_back
    assert "if (TakeBackClipboard() || ClipboardOn) _ = Task.Run(StartClipboard);" in _between(tray, "public TrayApp()", "static Icon LoadIcon()")
    assert 'WriteState("clipboard_resume", "off");' in _between(tray, "void SetClipboard(bool on)", "bool WindowOpen()")      # the person's own switch wins


def test_the_tray_checks_that_the_clipboard_history_runs_and_says_so_when_it_does_not():
    tray = TRAY.read_text(encoding="utf-8")
    start = _between(tray, "void StartClipboard()", "// dictation on or off")
    assert "clip.StartAndCheck()" in start and "Say(" in start and "clipboard.log" in start
    assert "if (on) StartClipboard(); else clip.Stop();" in tray
    service = (TRAY.parents[1] / "desktop" / "ClipboardService.cs").read_text(encoding="utf-8")
    assert 'MutexName = "Local\\\\TaDaMooClipboardHistory"' in service
    assert 'MUTEX = "Local\\\\TaDaMooClipboardHistory"' in (Path(__file__).resolve().parents[1] / "clipboard_service.py").read_text(encoding="utf-8")
