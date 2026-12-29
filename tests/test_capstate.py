"""The note about settings that changed during a conversation: only what changed, once, and everything again after a fold."""
from types import SimpleNamespace

from tadamoo import capstate
from tadamoo.permissions import PermissionLevel, PermissionManager


class Tools:
    def __init__(self, names=()):
        self.names = set(names)

    def get(self, name):
        return object() if name in self.names else None


def agent(effort="", level=PermissionLevel.AUTO, plan_mode=False, steps=40, tools=()):
    return SimpleNamespace(sampling={"reasoning_effort": effort} if effort else {}, permissions=PermissionManager(level=level, plan_mode=plan_mode),
                           max_turns=steps, tools=Tools(tools))


def test_read_gives_plain_values():
    state = capstate.read(agent("high", PermissionLevel.AUTO, True, 0, ("session_spawn",)), window=32768, unattended=True)
    assert state == {"window": 32768, "effort": "high", "level": "auto", "plan_mode": True, "unattended": True, "steps": "unlimited", "max_tokens": "the server's own", "orchestration": True, "long_answer": "off", "compaction": "unknown", "reader": "this PC", "sampling": "the model file's own"}
    assert capstate.read(agent(), window=1000, unattended=False)["effort"] == "default"


def test_compaction_is_read_from_the_context_with_its_numbers():
    class Comp:
        enabled, threshold = True, 0.85

    a = agent()
    a.context = SimpleNamespace(mask_at=0.7, compaction=Comp())
    on = capstate.read(a, window=1000, unattended=False)["compaction"]
    assert on == "on (old results masked from 70% of the context, older steps folded from 85%)"
    Comp.enabled = False
    assert capstate.read(a, window=1000, unattended=False)["compaction"].startswith("off (old results masked from 70%")


def test_the_first_note_names_what_the_prompt_does_not_and_leaves_out_the_window():
    state = capstate.read(agent("low"), window=8192, unattended=False)
    teller = capstate.Teller({"window": 8192})
    note = teller.note(state)
    assert note.startswith("[state] ") and "effort=low" in note and "level=auto" in note and "window" not in note
    assert teller.note(state) == ""                                       # nothing changed: nothing said


def test_only_the_changed_field_comes_the_next_time():
    teller = capstate.Teller({"window": 8192})
    teller.note(capstate.read(agent("low"), window=8192, unattended=False))
    assert teller.note(capstate.read(agent("high"), window=8192, unattended=False)) == "[state] effort=high"
    assert teller.note(capstate.read(agent("high"), window=65536, unattended=False)) == ""             # the window is not told
    assert teller.note(capstate.read(agent("high", plan_mode=True), window=65536, unattended=False)) == "[state] plan_mode=on"


def test_after_a_fold_everything_is_told_again_once():
    state = capstate.read(agent("low"), window=8192, unattended=False)
    teller = capstate.Teller({"window": 8192})
    teller.note(state, folds=0)
    again = teller.note(state, folds=1)
    assert "effort=low" in again and "window" not in again
    assert teller.note(state, folds=1) == ""


def test_long_answer_is_read_from_the_control_line_of_the_latest_message():
    on = SimpleNamespace(incoming="Write about rivers\n\n[long answer: mode=write; words=3000]")
    assert capstate.long_answer(on.incoming).startswith("on (write, about 3000 words)")
    assert "write_long" in capstate.long_answer(on.incoming)
    assert capstate.long_answer("[long answer: mode=translate; language=it]").startswith("on (translate)")
    assert capstate.long_answer("Write about rivers") == "off" and capstate.long_answer("") == "off" and capstate.long_answer(None) == "off"
    state = capstate.read(SimpleNamespace(incoming=on.incoming, sampling={}, permissions=None, max_turns=0, tools=None), window=1000, unattended=False)
    assert state["long_answer"].startswith("on (write")


def test_the_note_names_long_answer_only_when_it_changes():
    teller = capstate.Teller()
    base = {"window": 1000, "long_answer": "off"}
    assert "long_answer=off" in teller.note(base)
    assert teller.note(base) == ""
    assert teller.note({**base, "long_answer": "on (write)"}) == "[state] long_answer=on (write)"


def test_the_most_a_reply_may_write_is_told_when_it_changes():
    a = agent("low")
    teller = capstate.Teller({"window": 8192})
    teller.note(capstate.read(a, window=8192, unattended=False))
    a.max_tokens = 4000
    assert teller.note(capstate.read(a, window=8192, unattended=False)) == "[state] max_tokens=4000"
    a.max_tokens = None
    assert teller.note(capstate.read(a, window=8192, unattended=False)) == "[state] max_tokens=the server's own"


def test_the_reader_is_this_pc_until_the_agent_is_told_otherwise_and_is_told_when_it_changes():
    a = agent()
    assert capstate.read(a, window=1000, unattended=False)["reader"] == "this PC"
    teller = capstate.Teller({"window": 1000})
    teller.note(capstate.read(a, window=1000, unattended=False))
    a.reader = "phone"
    assert teller.note(capstate.read(a, window=1000, unattended=False)) == "[state] reader=phone"


def test_an_archive_that_cannot_be_reached_does_not_stop_the_reading():
    def broken():
        raise RuntimeError("the database could not be reached")

    a = agent()
    a.knowledge_index = broken
    assert capstate.read(a, window=1000, unattended=False)["knowledge"] == "not available now (RuntimeError)"


def test_the_note_names_the_folder_the_files_handed_over_and_the_last_long_text_and_again_when_a_file_is_added():
    a = agent()
    a.folder = "C:/data/chat-workspace/abc"
    cards = [{"id": "aaa111aaa111", "name": "a.md"}]
    a.delivered = lambda: list(cards)
    a.messages = [{"role": "assistant", "content": "[long text] ...", "file": {"path": "libro.md"}}]
    teller = capstate.Teller()
    first = teller.note(capstate.read(a, window=1000, unattended=False))
    assert "folder=C:/data/chat-workspace/abc" in first and "[a.md](tadamoo-file:aaa111aaa111)" in first and "last long text: libro.md" in first
    assert teller.note(capstate.read(a, window=1000, unattended=False)) == ""
    cards.append({"id": "bbb222bbb222", "name": "b.md"})
    again = teller.note(capstate.read(a, window=1000, unattended=False))
    assert again.startswith("[state] files=") and "b.md" in again and "folder=" not in again
    assert "files" not in capstate.read(agent(), window=1000, unattended=False)
