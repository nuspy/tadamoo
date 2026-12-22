"""The voice's control of the desktop: the tools, and the automatic mode that sends a request to the direct brain or the harness and asks before a risky one."""
import json

from callbridge.brains import ModeBrain
from callbridge.config import Config
from callbridge.desktop_tools import SCHEMAS, DesktopTools
from tadamoo.computer.backend import ComputerError, Window


def window(id, title, app="notepad.exe", front=False):
    return Window(id, title, app, 0, 0, 800, 600, foreground=front)


class FakeComputer:
    def __init__(self, windows):
        self.windows, self.done = windows, []

    def sleep(self, seconds):
        pass

    def list_windows(self):
        return list(self.windows)

    def launch(self, target):
        self.done.append(("launch", target))
        return f"Started {target}."

    def close_window(self, id):
        w = next(w for w in self.windows if w.id == id)
        self.done.append(("close", id))
        return w

    def focus_window(self, id):
        w = next(w for w in self.windows if w.id == id)
        self.done.append(("focus", id))
        return w

    def type_text(self, text):
        self.done.append(("type", text))
        return f"Typed {len(text)} character(s)."

    def key(self, combo, times=1):
        self.done.append(("key", combo))
        return f"Pressed {combo}."


def tools(windows=(), may_act=True):
    computer = FakeComputer(list(windows))
    return DesktopTools(may_act, computer), computer


def test_the_tools_open_close_focus_type_and_press():
    t, c = tools([window(10, "Untitled - Notepad", front=True), window(20, "Docs - Chrome", "chrome.exe")])
    assert json.loads(t.run("open_program", {"name": "calc"})) == {"done": "Started calc."}
    assert "done" in json.loads(t.run("close_window", json.dumps({"window": "chrome"})))
    assert "done" in json.loads(t.run("focus_window", {"window": "10"}))
    assert "done" in json.loads(t.run("type_text", {"text": "ciao"}))
    assert "done" in json.loads(t.run("press_keys", {"keys": "Ctrl+S"}))
    assert c.done == [("launch", "calc"), ("close", 20), ("focus", 10), ("type", "ciao"), ("key", "Ctrl+S")]
    listed = json.loads(t.run("list_windows", {}))["windows"]
    assert [w["window"] for w in listed] == [10, 20] and listed[0]["in_front"] is True


def test_a_word_that_names_several_windows_or_none_is_said_and_nothing_is_closed():
    t, c = tools([window(1, "Report - Word", "winword.exe"), window(2, "Report - Notepad")])
    many = json.loads(t.run("close_window", {"window": "report"}))
    assert "several windows" in many["error"] and "1 " in many["error"] and "2 " in many["error"]
    assert "no window matches" in json.loads(t.run("close_window", {"window": "excel"}))["error"]
    assert c.done == []


def test_below_the_acting_levels_the_brain_can_only_look():
    t, c = tools([window(1, "A")], may_act=False)
    assert t.names == ("list_windows", "hand_to_agent") and [s["function"]["name"] for s in t.schemas()] == ["list_windows", "hand_to_agent"]
    assert "no tool named" in json.loads(t.run("close_window", {"window": "A"}))["error"] and c.done == []
    assert "cannot open, close or type" in t.note


def test_a_failure_of_the_computer_is_a_line_not_an_exception():
    class Broken(FakeComputer):
        def launch(self, target):
            raise ComputerError("Windows could not start the program")
    t = DesktopTools(True, Broken([]))
    assert "could not start" in json.loads(t.run("open_program", {"name": "nothing"}))["error"]
    assert "say which program" in json.loads(t.run("open_program", {}))["error"]


# ---- the automatic mode -----------------------------------------------------------------------------------------------------

class Recorder:
    def __init__(self, name):
        self.name, self.calls = name, []

    def respond_stream(self, text, source="mic", **kw):
        self.calls.append((text, source, kw))
        return iter([f"{self.name}:{text}"])

    pending = None

    def set_reply_language(self, name):
        pass


def auto(decisions):
    asked = []

    def decide(text):
        asked.append(text)
        return decisions(text)
    brain = ModeBrain(Config(), Recorder("direct"), Recorder("harness"), "auto", decide=decide)
    brain.set_reply_language("English", "en")
    return brain, asked


def said(it):
    return "".join(it)


RISKY = lambda t: {"route": "direct", "ask": t.startswith("elimina"), "may_act": True}  # noqa: E731


def test_a_simple_request_goes_to_the_direct_brain_with_the_desktop_tools():
    brain, _ = auto(lambda t: {"route": "direct", "ask": False, "may_act": True})
    assert said(brain.respond_stream("apri il blocco note")) == "direct:apri il blocco note"
    kw = brain.direct.calls[0][2]
    assert kw["tools"].names == tuple(SCHEMAS) and "desktop" in kw["context_note"] and brain.harness.calls == []


def test_a_request_for_the_agent_goes_to_the_harness_and_at_a_low_level_the_direct_brain_only_looks():
    brain, _ = auto(lambda t: {"route": "agent", "ask": False, "may_act": True})
    assert said(brain.respond_stream("cerca il prezzo della scheda")) == "harness:cerca il prezzo della scheda" and brain.direct.calls == []
    brain, _ = auto(lambda t: {"route": "direct", "ask": False, "may_act": False})
    said(brain.respond_stream("chiudi la finestra"))
    assert brain.direct.calls[0][2]["tools"].names == ("list_windows", "hand_to_agent")


def test_a_risky_request_is_asked_first_and_done_only_after_a_yes_from_the_microphone():
    brain, asked = auto(RISKY)
    assert "yes or no" in said(brain.respond_stream("elimina il file")) and brain.direct.calls == []
    assert said(brain.respond_stream("sì", "mic")) == "direct:elimina il file"
    assert asked == ["elimina il file"]                                                  # the yes was not judged as a command


def test_a_no_drops_it_and_other_words_are_a_new_request():
    brain, asked = auto(RISKY)
    brain.respond_stream("elimina il file")
    assert "not do it" in said(brain.respond_stream("no", "mic")) and brain.direct.calls == []
    brain.respond_stream("elimina il file")
    assert said(brain.respond_stream("che ore sono", "mic")) == "direct:che ore sono" and asked[-1] == "che ore sono"
    assert said(brain.respond_stream("sì", "mic")) == "direct:sì"                          # nothing is pending any more: a plain request


def test_only_the_microphone_can_confirm_and_a_risky_request_from_elsewhere_is_not_done():
    brain, _ = auto(lambda t: {"route": "direct", "ask": True, "may_act": True})
    assert "out loud" in said(brain.respond_stream("elimina il file", "remote")) and brain.direct.calls == []
    brain.respond_stream("elimina il file", "mic")
    said(brain.respond_stream("sì", "remote"))                                           # a yes from a screen or a phone does not count
    assert all(call[0] != "elimina il file" for call in brain.direct.calls)


def test_a_server_that_does_not_answer_is_said_and_nothing_is_done():
    from callbridge.tadamoo_api import ApiError

    def down(text):
        raise ApiError("TaDaMoo does not answer", 0)
    brain = ModeBrain(Config(), Recorder("direct"), Recorder("harness"), "auto", decide=down)
    assert said(brain.respond_stream("apri il blocco note")) and brain.direct.calls == [] and brain.harness.calls == []


# ---- quiet, and the hand-over to the agent ------------------------------------------------------------------------------------------

class ScriptedApi:
    """TaDaMoo's API for a direct brain: each request answers with the next scripted turn, a list of ("text", piece) and ("tool_calls", [...])."""

    def __init__(self, turns):
        self.turns, self.requests = list(turns), []

    def chat_events(self, messages, max_tokens=400, timeout=120.0, temperature=None, extra=None):
        self.requests.append((messages, extra))
        yield from self.turns.pop(0)


def test_a_desktop_turn_ends_with_the_instruction_to_stay_quiet_and_a_hand_over_stops_the_direct_brain():
    from callbridge.brains import DirectBrain
    api = ScriptedApi([[("tool_calls", [{"id": "c1", "name": "hand_to_agent", "arguments": "{}"}])]])
    t, c = tools([window(1, "Untitled - Notepad")])
    out = "".join(DirectBrain(Config(default_lang="en"), api).respond_stream("leggi cosa ho scritto", tools=t))
    assert out == "" and t.handed_over and c.done == []
    assert len(api.requests) == 1                                            # no second round: what follows is the agent's
    last = api.requests[0][0][-1]["content"]
    assert last.rstrip().endswith("]") and "say nothing" in last and "leggi cosa ho scritto" in last
    assert "hand_to_agent" in [s["function"]["name"] for s in api.requests[0][1]["tools"]]


def test_a_request_the_direct_brain_hands_over_is_answered_by_the_agent_told_to_be_brief():
    from callbridge.desktop_tools import QUIET_AGENT

    class Hands(Recorder):
        def respond_stream(self, text, source="mic", **kw):
            kw["tools"].handed_over = True
            return super().respond_stream(text, source, **kw)
    brain = ModeBrain(Config(), Hands("direct"), Recorder("harness"), "auto", decide=lambda t: {"route": "direct", "ask": False, "may_act": True})
    brain.set_reply_language("English", "en")
    assert said(brain.respond_stream("leggi cosa ho scritto")) == "direct:leggi cosa ho scritto" + "harness:leggi cosa ho scritto"
    assert QUIET_AGENT in brain.harness.calls[0][2]["state"]
