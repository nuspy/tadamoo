"""What a long task with many small steps needs to stay on course: the work named by its whole request, a fold that frees room, facts that last, one step to
act and look, a page that never ends loading, a program with windows started by a command."""
import json
import sys
from types import SimpleNamespace

import pytest

from tadamoo import codeblocks, compaction_facts as cf
from tadamoo.agent_loop import AgentLoop
from tadamoo.computer import register_computer_tools
from tadamoo.course import STANDSTILL_CALLS, Watcher
from tadamoo.llm.profile import ASSUMED_WINDOW
from tadamoo.repeat_guard import RepeatGuard
from tadamoo.tools import windowed
from tadamoo.tools.registry import EffectClass, ToolRegistry
from tadamoo.vision_tool import positions_note
from tests.test_computer import FakeBackend


# -- the mission -------------------------------------------------------------------------------------------------------

def agent():
    return AgentLoop(client=SimpleNamespace(), tool_registry=ToolRegistry())


def test_the_mission_card_keeps_the_order_when_a_later_message_corrects_it():
    a = agent()
    a.add_user_message("Publish the novel on my store account, and when it is done promote it")
    a.add_user_message("The English version. If the browser is closed, open it")
    card = a._mission_note()
    assert "Request: The English version" in card
    assert "- Publish the novel on my store account" in card and card.index("The English version") < card.index("- Publish the novel")


def test_the_card_of_one_request_names_it_once():
    a = agent()
    a.add_user_message("write a.txt")
    assert a._mission_note().count("write a.txt") == 1


def test_the_objective_is_written_from_the_whole_work():
    a, seen = agent(), []
    a.objective = lambda text: seen.append(text) or []
    a.add_user_message("Publish the novel on my store account")
    a._objective_writer.join(5)
    a.add_user_message("The English version, and close the other windows when the browser is open: only that one stays")
    a._objective_writer.join(5)
    assert seen[1].startswith("The English version") and "Publish the novel" in seen[1]


def test_a_checklist_that_stands_still_brings_the_mission_back_and_again_later():
    a, w = agent(), Watcher()
    a.add_user_message("Publish the novel")
    step = {"type": "tool_end", "name": "computer_scroll", "status": "completed", "output": "ok"}
    for _ in range(STANDSTILL_CALLS):
        w.observe(step)
    said = w.check(a, 1)
    assert said.kind == "standstill" and "Publish the novel" in said.note
    assert w.check(a, 5) is None
    for _ in range(STANDSTILL_CALLS):
        w.observe(step)
    assert w.check(a, 9).kind == "standstill"
    w.observe({"type": "tool_end", "name": "todo_write", "status": "completed", "output": "ok"})
    assert w.still == 0 and w.check(a, 20) is None


# -- what a fold leaves ------------------------------------------------------------------------------------------------

def test_an_answer_with_a_diagram_is_prose_and_one_with_source_is_code():
    prose = {"role": "assistant", "content": "The plot.\n```mermaid\nflowchart TD\n  A[\"Sees\"] --> B[\"Points that are lines\"]\n  B --> C[\"End\"]\n```\nMore words."}
    code = {"role": "assistant", "content": "Here:\n```python\ndef add(a, b):\n    return a + b  # the sum of the two numbers given\n```"}
    assert not codeblocks.is_code_message(prose, {}) and codeblocks.is_code_message(code, {})
    quoted = "```\nThe diary of seven days in a place nobody chose\nOne week, all included, a surprise\nThe notice was at the foot of the page\nIt was not the name of the agency\n```"
    assert not codeblocks.has_code(quoted)


def test_the_facts_section_takes_facts_and_gives_back_the_rest():
    text = ("Facts:\n- isbn: 978-1\nNOTES (part 5 of 5)\n- a long run of notes\n[part 2 of 5]\n- more: words\n\nGoal: publish")
    facts, rest = cf.split(text)
    assert facts == ["isbn: 978-1"] and "a long run of notes" in rest and "Goal: publish" in rest
    facts, rest = cf.split("Facts:\nid_1: ok\nthis line is prose with no value\nid_2: ok\nGoal: x")
    assert facts == ["id_1: ok", "id_2: ok"] and "this line is prose" in rest


def test_what_held_for_a_screen_only_is_no_lasting_fact():
    kept = cf.lasting(["isbn: 978-1", "save button: (1240, 799)", "field: element 86", "picture: output:695ae125cb10", "trim size: 6x9 in"])
    assert kept == ["isbn: 978-1", "trim size: 6x9 in"]


# -- act and look in one step --------------------------------------------------------------------------------------------

class Live(FakeBackend):
    """A screen that turns white when something is clicked while `answers` is on."""
    def __init__(self):
        super().__init__()
        self.answers, self.lit = True, False

    def button(self, name, down):
        super().button(name, down)
        self.lit = self.lit or self.answers

    def capture(self, left, top, width, height, out_width, out_height):
        from tadamoo.computer.png import encode_rgb
        self.captured.append((left, top, width, height, out_width, out_height))
        return encode_rgb((b"\xff" if self.lit else b"\0") * (out_width * out_height * 3), out_width, out_height)


@pytest.fixture
def screen():
    registry, backend, asked = ToolRegistry(), Live(), []
    register_computer_tools(registry, backend=backend, screenshots=lambda data, name: {"id": "abc123def456", "name": name}, sleep=lambda s: None)
    registry.register("analyze_image", "looks", {"type": "object", "properties": {}}, EffectClass.PURE, lambda path, question: asked.append((path, question)) or "The form is saved.")
    return SimpleNamespace(backend=backend, asked=asked, call=lambda name, **kw: registry.get(name).handler(**kw))


def test_an_action_says_whether_the_screen_changed_and_what_is_in_front(screen):
    pytest.importorskip("PIL")
    screen.call("computer_ui_tree")
    out = screen.call("computer_click", element=2)
    assert "The screen changed (about 100% of it)." in out and "In front: 'Notepad' (notepad.exe)." in out
    screen.call("computer_ui_tree")
    assert "Nothing visible changed on the screen." in screen.call("computer_click", element=2)


def test_a_question_is_answered_in_the_result_of_the_action(screen):
    screen.call("computer_ui_tree")
    out = screen.call("computer_click", element=2, question="Is it saved?")
    assert "What it shows: The form is saved." in out and screen.asked == [("output:abc123def456", "Is it saved?")]
    assert "What it shows: The form is saved." in screen.call("computer_screenshot", question="What is open?")


def test_positions_run_from_0_to_1000_whatever_the_picture(screen):
    screen.call("computer_screenshot", window=10)                       # 800x600 at 100,100
    screen.call("computer_click", x=500, y=500)
    assert ("move", 500, 400) in screen.backend.events
    assert "they are not pixels" in screen.call("computer_click", x=1240, y=10)["error"]
    assert "x = 500 + x * 0.500" in positions_note([0.5, 0.0, 1.0, 1.0])


def test_the_tree_lists_one_element_by_its_text(screen):
    out = screen.call("computer_ui_tree", contains="save")
    assert "[2] Button 'Save'" in out and "Edit" not in out
    assert "scroll" in screen.call("computer_ui_tree", contains="upload manuscript")


# -- the browser and the shell --------------------------------------------------------------------------------------------

def test_a_page_opened_again_is_pointed_at_and_opened_when_it_was_acted_on_or_asked():
    guard, args = RepeatGuard(), {"url": "u"}
    guard.remember("browser_open", args, "a", "text", 0)
    held = [{"role": "tool", "tool_call_id": "a", "content": "text"}]
    said = guard.again("browser_open", args, held)
    assert "browser_click" in said and "reload=true" in said
    assert guard.again("browser_open", {**args, "reload": True}, held) is None
    guard.remember("browser_click", {"ref": 1}, "b", "text", 1)
    assert guard.again("browser_open", args, held) is None


def test_a_page_that_never_ends_loading_is_read_when_it_stands_still(monkeypatch):
    from tadamoo import browser as br
    clock = SimpleNamespace(now=0.0)
    monkeypatch.setattr(br.time, "monotonic", lambda: clock.now)

    class Page:
        events, leaving, closed = [], False, False
        def call(self, *a, **k): return {}
        def saw(self, name, since): return name == "Page.domContentEventFired" and clock.now >= 1
        def pump(self, s): clock.now += s
    b = br.Browser.__new__(br.Browser)
    b.pages = [Page()]
    monkeypatch.setattr(br.Browser, "cdp", property(lambda self: self.pages[0]), raising=False)
    for name, value in {"start": lambda: None, "_private_free": lambda: True, "_js": lambda code, **k: "120:30", "_consent_pass": lambda: None, "snapshot": lambda: {"ok": True}}.items():
        setattr(b, name, value)
    assert b.open("https://example.org/") == {"ok": True}
    assert clock.now < 5                                                  # not the 20 seconds of a load that never comes


def test_a_program_with_windows_is_told_from_the_others(monkeypatch, tmp_path):
    monkeypatch.setattr(windowed.sys, "platform", "win32")
    monkeypatch.setattr(windowed, "find_program", lambda name: name if name in ("chrome", "python") else "")
    monkeypatch.setattr(windowed, "is_window_program", lambda path: path == "chrome")
    monkeypatch.setattr("tadamoo.desktop.outside_desktop", lambda: True)
    found = windowed.window_program("cd x && chrome https://a.example")
    assert found.waits and "open_on_desktop" in found.note()
    assert windowed.window_program('start "" chrome x').waits is False
    assert windowed.window_program("chrome --headless --print-to-pdf=a.pdf x") is None
    assert windowed.window_program("python a.py") is None


# -- the context of a provider that does not state it ----------------------------------------------------------------------

def test_a_provider_with_no_context_is_planned_by_the_assumed_one():
    from tadamoo.llm.client import RoutedClient
    from tadamoo.llm.profile import RouteProfile
    c = RoutedClient.__new__(RoutedClient)
    c._route_now = lambda: "p"
    c.profile, c._loaded_with = lambda pid=None: RouteProfile(), lambda pid: 0
    assert c.context_window() == ASSUMED_WINDOW == 232_000
    c._loaded_with = lambda pid: 131072
    assert c.context_window() == 131072
    c.profile = lambda pid=None: RouteProfile(context_window=1_000_000)
    assert c.context_window() == 1_000_000
