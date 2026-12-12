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


def test_turn_on_brings_back_the_clipboard_history_that_turn_off_everything_ended():
    """"Turn off everything" stops the clipboard history and says it stays off until Turn on: Turn on starts it again when its switch is on."""
    tray = (Path(__file__).resolve().parents[2] / "tools" / "windows" / "tray" / "TrayApp.cs").read_text(encoding="utf-8")
    assert re.search(r'Tr\.T\("Accendi", "Turn on"\), supOk, \(\) => Do\(TurnOn\)\)', tray)
    turn_on = tray[tray.index("async Task TurnOn()"):]
    turn_on = turn_on[:turn_on.index("bool ClipboardOn")]
    assert "voice.Start" in turn_on and "if (ClipboardOn && !clip.Running) _ = Task.Run(clip.Start);" in turn_on
    assert "if (everything) clip.Stop();" in tray
