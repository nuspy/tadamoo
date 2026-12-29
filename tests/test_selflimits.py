"""The limits of TaDaMoo itself that the model reports: the switch, the list that only grows, the question put to the person, the tool and the line of the prompt."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from tadamoo import awareness, selflimits
from tadamoo.stack import AgentConfig, build_agent
from tadamoo.tools.registry import ToolRegistry


@pytest.fixture(autouse=True)
def unconfigured():
    yield
    selflimits.configure(None)


def clock():
    clock.now += 1.0
    return clock.now


clock.now = 1000.0


def test_it_is_on_until_the_person_turns_it_off_and_off_where_nothing_is_configured(tmp_path):
    selflimits.configure(None)
    assert not selflimits.enabled()                                     # a library caller, a test
    selflimits.configure(tmp_path)
    assert selflimits.enabled()                                         # nothing chosen yet: on
    selflimits.prefs(tmp_path).write(False)
    assert (tmp_path / selflimits.SWITCH).is_file() and not selflimits.enabled()
    assert not selflimits.prefs(tmp_path).read()                        # another conversation, or the next start, reads the person's choice
    assert selflimits.prefs(tmp_path).write(True) and selflimits.enabled()


def test_reports_of_the_same_limit_add_up_and_the_last_words_are_kept(tmp_path):
    limits = selflimits.Limits(tmp_path, clock)
    first = limits.report("missing", "Add a contact to the phone book", "phonebook_add", "wrote phonebook.json from the shell")
    assert (first["times"], first["state"], first["kind"]) == (1, "open", "missing")
    again = limits.report("missing", "Add Salvatore to the contacts", "Phonebook_Add", "")
    assert again["key"] == first["key"] and again["times"] == 2
    assert again["what"] == "Add Salvatore to the contacts" and again["alternative"] == "wrote phonebook.json from the shell"       # an empty one does not erase what was said
    assert again["first_at"] < again["last_at"]
    limits.report("better", "search_code could search files over 1 MB", "search_code")
    limits.report("unfit", "Rename forty files by a pattern in one go")            # no tool named: the first words of the sentence make the key
    limits.report("unfit", "Rename forty files by a pattern in one call, as before")
    rows = limits.rows()
    assert [r["times"] for r in rows] == [2, 2, 1] and {r["kind"] for r in rows} == {"missing", "unfit", "better"}
    assert len((tmp_path / selflimits.LOG).read_text(encoding="utf-8").splitlines()) == 5                # nothing is rewritten: one line for each report


def test_a_limit_the_person_removed_leaves_the_listed_ones_and_can_come_back(tmp_path):
    limits = selflimits.Limits(tmp_path, clock)
    key = limits.report("missing", "Add a contact", "phonebook_add")["key"]
    other = limits.report("better", "A faster search", "search_code")["key"]
    assert limits.decide(key, "dismissed")["state"] == "dismissed"
    assert [r["key"] for r in limits.listed()] == [other]
    assert limits.report("missing", "Add a contact", "phonebook_add")["state"] == "dismissed"            # reported again: counted, still off the list
    assert limits.decide(key, "open")["times"] == 2 and len(limits.listed()) == 2
    with pytest.raises(KeyError):
        limits.decide("missing.nothing", "dismissed")
    with pytest.raises(ValueError):
        limits.decide(key, "installed")


def test_a_wrong_report_is_refused_and_a_damaged_line_is_skipped(tmp_path):
    limits = selflimits.Limits(tmp_path, clock)
    with pytest.raises(ValueError, match="kind"):
        limits.report("broken", "x")
    with pytest.raises(ValueError, match="what"):
        limits.report("missing", "   ")
    limits.report("missing", "Add a contact", "phonebook_add")
    with open(tmp_path / selflimits.LOG, "a", encoding="utf-8") as f:
        f.write('{"type": "report", "key": "missing.cut\n[1, 2]\n')
    assert [r["key"] for r in limits.rows()] == ["missing.phonebook_add"]
    assert selflimits.Limits(tmp_path / "nothing-here").rows() == []


CONTACT = {"kind": "missing", "what": "Add a contact to the phone book.", "tool": "phonebook_add", "alternative": "write phonebook.json from the shell"}


def call(registry, arguments):
    out = registry.execute("self_report_limit", arguments)
    return json.loads(out) if isinstance(out, str) else out


def asking(tmp_path, answers):
    """A registry whose question is answered from `answers`, and the questions that were put."""
    registry, put = ToolRegistry(), []
    asker = selflimits.register(registry, selflimits.Limits(tmp_path, clock), request=lambda: "Add Mario to my phone book")

    def ask(payload):
        put.append(payload)
        return answers.pop(0)
    asker.ask, asker.session = ask, "s1"
    return registry, put


def test_where_nobody_can_be_asked_the_limit_waits_on_the_list(tmp_path):
    registry = ToolRegistry()
    assert selflimits.register(registry, selflimits.Limits(tmp_path, clock)).ask is None
    out = call(registry, CONTACT)
    assert (out["asked"], out["person"], out["times_reported"]) == (False, "", 1) and "Nobody can be asked" in out["next"]
    row = selflimits.Limits(tmp_path).rows()[0]
    assert (row["tool"], row["state"], row["alternative"]) == ("phonebook_add", "open", "write phonebook.json from the shell")


def test_the_person_is_asked_to_develop_it_or_to_use_the_other_way(tmp_path):
    registry, put = asking(tmp_path, [selflimits.OTHER])
    out = call(registry, CONTACT)
    assert (out["asked"], out["person"]) == (True, "other") and "other way now" in out["next"]
    q = put[0]
    assert (q["mode"], q["kind"]) == ("confirm", "self_limit") and [o["value"] for o in q["options"]] == ["develop", "other"]
    assert q["facts"] == {"limit": "missing", "what": "Add a contact to the phone book.", "tool": "phonebook_add", "alternative": "write phonebook.json from the shell", "times": 1,
                          "step": "choice"}
    assert "no tool for this" in q["question"] and "write phonebook.json" in q["question"] and ".." not in q["question"]
    assert selflimits.Limits(tmp_path).rows()[0]["state"] == "other"                                     # the other way goes on the person's list


def test_a_choice_on_the_list_is_not_asked_again_until_the_person_takes_it_off(tmp_path):
    registry, put = asking(tmp_path, [selflimits.OTHER, selflimits.DEVELOP, selflimits.YES])
    call(registry, CONTACT)
    again = call(registry, {**CONTACT, "what": "Add Salvatore to the contacts"})
    assert (again["asked"], again["person"], again["times_reported"]) == (False, "other", 2) and len(put) == 1
    limits = selflimits.Limits(tmp_path)
    limits.decide(limits.rows()[0]["key"], "dismissed")
    out = call(registry, CONTACT)                                                                        # off the list: put to them again
    assert (out["asked"], out["person"]) == (True, "develop") and len(put) == 3
    assert limits.rows()[0]["state"] == "study"


def test_after_develop_the_harness_asks_whether_to_use_the_other_way_in_the_meantime(tmp_path):
    registry, put = asking(tmp_path, [selflimits.DEVELOP, selflimits.YES, selflimits.NO])
    out = call(registry, CONTACT)
    assert (out["person"], out["meanwhile"]) == ("develop", True) and "not there yet" in out["next"] and "do it the other way now" in out["next"]
    q = put[1]
    assert (q["kind"], q["facts"]["step"]) == ("self_limit", "meanwhile") and [o["value"] for o in q["options"]] == ["confirm", "cancel"]
    assert "in the meantime" in q["question"] and "write phonebook.json" in q["question"]
    limits = selflimits.Limits(tmp_path)
    assert limits.rows()[0]["state"] == "study" and limits.rows()[0]["waiting"] == []                    # done the other way: nothing waits for the tool
    later = call(registry, CONTACT)                                                                      # met again: only the meantime is asked
    assert (later["asked"], later["person"], later["meanwhile"]) == (True, "develop", False) and len(put) == 3 and put[2]["facts"]["step"] == "meanwhile"
    assert "Do not do this request another way" in later["next"] and "tried again with the new tool" in later["next"]
    waiting = limits.rows()[0]["waiting"]
    assert [(w["session"], w["request"]) for w in waiting] == [("s1", "Add Mario to my phone book")]     # the request left for the tool, to be tried again with it


def test_a_limit_with_no_other_way_waits_for_the_tool_without_a_second_question(tmp_path):
    registry, put = asking(tmp_path, [selflimits.DEVELOP])
    out = call(registry, {"kind": "missing", "what": "Send a fax", "tool": "fax_send"})
    assert (out["person"], out["meanwhile"]) == ("develop", False) and len(put) == 1
    assert selflimits.Limits(tmp_path).rows()[0]["waiting"][0]["request"] == "Add Mario to my phone book"


def test_develop_with_the_meantime_left_unanswered_does_nothing_more(tmp_path):
    registry, put = asking(tmp_path, [selflimits.DEVELOP, ""])
    out = call(registry, CONTACT)
    assert out["person"] == "develop" and "meanwhile" not in out and "do not do it" in out["next"]
    row = selflimits.Limits(tmp_path).rows()[0]
    assert row["state"] == "study" and row["waiting"] == []


def test_a_question_left_without_an_answer_leaves_the_limit_to_be_chosen(tmp_path):
    registry, put = asking(tmp_path, ["", selflimits.OTHER])
    out = call(registry, CONTACT)
    assert (out["asked"], out["person"]) == (True, "") and selflimits.Limits(tmp_path).rows()[0]["state"] == "open"
    assert call(registry, CONTACT)["person"] == "other" and len(put) == 2                                # still to be chosen: asked the next time


def test_the_prompt_names_the_tool_only_when_the_switch_is_on(tmp_path):
    facts = dict(model="m", window=32000, mask_at=0.5, compaction_at=0.85, compaction=True, max_turns=10, max_tokens=None, max_seconds=None, absent=[], lessons="")
    assert "self_report_limit" not in awareness.self_model(**facts)
    habit = selflimits.PROMPT_LINE + "\n" + selflimits.IDEA_LINE
    assert selflimits.prompt_lines() == habit == selflimits.prompt_lines(selflimits.Limits(tmp_path))      # nothing decided: the two habits alone
    assert selflimits.PROMPT_LINE in awareness.self_model(**facts, limits=selflimits.prompt_lines())


def test_the_prompt_tells_what_the_person_already_decided_so_it_is_not_put_to_them_again(tmp_path):
    limits = selflimits.Limits(tmp_path, clock)
    other = limits.report("missing", "Add a contact to the phone book.", "contacts_add", "write a vCard file")["key"]
    study = limits.report("better", "Search files over 1 MB", "search_code")["key"]
    waiting = limits.report("unfit", "Rename forty files in one go", "rename_files")["key"]
    gone = limits.report("missing", "Read a fax", "fax_read")["key"]
    limits.decide(other, "other")
    limits.decide(study, "study")
    limits.decide(gone, "dismissed")
    text = selflimits.prompt_lines(limits)
    assert text.startswith(selflimits.PROMPT_LINE) and "Do not report them again" in text
    lines = text.splitlines()
    assert lines[1] == selflimits.IDEA_LINE
    assert lines[3] == "  - contacts_add: Add a contact to the phone book. The other way: write a vCard file." and "already chose the other way" in lines[2]
    assert lines[5] == "  - search_code: Search files over 1 MB." and "Report them with the same name" in lines[4]       # so the meantime is asked each time
    assert "rename_files" not in text and "fax_read" not in text and waiting and gone      # not chosen yet, or taken off the list: still to be asked


def test_the_same_tool_named_with_other_words_in_brackets_is_the_same_limit():
    a = selflimits.key_of("missing", "contacts (rubrica dei contatti)", "Add a contact")
    assert a == selflimits.key_of("missing", "Contacts (rubrica contatti)", "Add Luisa") == "missing.contacts"
    assert selflimits.key_of("missing", "(no name)", "Add a contact to the book") == "missing.add-a-contact-to-the-book"


class Silent:
    def chat_completion(self, *args, **kwargs):
        return {"choices": [{"message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}], "usage": {}}


def test_a_conversation_has_the_tool_and_the_line_unless_the_person_turned_the_switch_off(tmp_path):
    folder = tmp_path / "self"

    def built():
        return build_agent(AgentConfig(workspace=str(tmp_path / "ws"), data_dir=str(tmp_path / "data"), use_memory=False, use_checkpoints=False, self_dir=str(folder)), client=Silent())

    (tmp_path / "ws").mkdir()
    selflimits.prefs(folder).write(False)
    off = built()
    try:
        assert "self_report_limit" not in off.agent.tools.names()
    finally:
        off.close()
    selflimits.prefs(folder).write(True)
    on = built()
    try:
        assert "self_report_limit" in on.agent.tools.names()
        assert on.agent.tools.limit_ask.ask is None                                    # the conversation points it at its own questions (tadamoo/session.py)
        assert any(selflimits.PROMPT_LINE in str(m.get("content")) for m in on.agent.messages) or selflimits.PROMPT_LINE in on.agent.context.builder.render()
    finally:
        on.close()
    limits = selflimits.Limits(folder)
    limits.decide(limits.report("missing", "Add a contact", "contacts_add", "write a vCard file")["key"], "other")
    later = built()                                                                    # a conversation started after the choice reads it
    try:
        said = " ".join(str(m.get("content")) for m in later.agent.messages)
        assert "contacts_add: Add a contact. The other way: write a vCard file." in said
    finally:
        later.close()


def test_a_request_left_to_wait_is_brought_back_once_when_its_tool_is_there(tmp_path):
    limits = selflimits.Limits(tmp_path)
    key = limits.report("missing", "Add a contact", "contacts_add", "write a file", "s1")["key"]
    limits.decide(key, "accepted")
    limits.wait(key, "s1", "Aggiungi Anna Gialli ai Contatti")
    assert selflimits.waiting_note(limits, [], {}) == "" and limits.rows()[0]["waiting"]            # the tool is not there yet: nothing is said, the request still waits
    note = selflimits.waiting_note(limits, [key], {key: ["contacts_add"]})
    assert note.startswith("[harness] TaDaMoo now has tools") and "- `contacts_add`: the person had asked: «Aggiungi Anna Gialli ai Contatti»" in note
    assert "ask whether to do that request" in note and "only when they say yes" in note
    assert limits.rows()[0]["waiting"] == [] and selflimits.waiting_note(limits, [key], {key: ["contacts_add"]}) == ""      # said once


def test_a_limit_that_keeps_coming_back_after_the_other_way_is_put_to_the_person_once_more(tmp_path):
    limits, registry, asked, started = selflimits.Limits(tmp_path), ToolRegistry(), [], []
    asker = selflimits.register(registry, limits, request=lambda: "add Anna")
    answers = [selflimits.OTHER]
    asker.ask, asker.study = (lambda payload: asked.append(payload) or answers.pop(0)), started.append
    report = lambda: registry.get("self_report_limit").handler(kind="missing", what="Add a contact", tool="contacts_add", alternative="write a file")      # noqa: E731
    assert report()["person"] == selflimits.OTHER and len(asked) == 1
    for _ in range(selflimits.AGAIN_AFTER):
        assert report()["asked"] is False                                         # the choice stands: not asked again
    assert len(asked) == 1
    answers.append(selflimits.OTHER)
    said = report()                                                               # met more than three times since the choice: asked once more
    assert len(asked) == 2 and asked[1]["facts"]["step"] == "again" and "more times since you chose the other way" in asked[1]["question"] and said["person"] == selflimits.OTHER
    for _ in range(selflimits.AGAIN_AFTER):
        report()
    assert len(asked) == 2                                                        # the count started again
    answers.extend([selflimits.DEVELOP, selflimits.NO])
    said = report()
    assert len(asked) == 4 and started == ["missing.contacts_add"] and limits.rows()[0]["state"] == "study" and said["meanwhile"] is False


MERGE = {"what": "Join two contacts that are the same person.", "why": "TaDaMoo can add and change a contact and cannot join two.", "reason": "follows", "tool": "contacts_merge"}


def proposing(folder, answers):
    registry, put, started = ToolRegistry(), [], []
    asker = selflimits.register(registry, selflimits.Limits(folder, clock))

    def ask(payload):
        put.append(payload)
        return answers.pop(0)
    asker.ask, asker.session, asker.study = ask, "s1", started.append
    return registry, put, started


def test_the_model_proposes_a_capability_by_itself_and_its_study_starts_only_with_the_persons_yes(tmp_path):
    registry, put, started = proposing(tmp_path, [selflimits.DEVELOP])
    out = registry.execute("self_propose_capability", MERGE)
    assert (out["asked"], out["person"], out["study_started"]) == (True, "develop", True) and "nothing of TaDaMoo has changed" in out["next"]
    q = put[0]
    assert (q["kind"], q["facts"]["step"], q["facts"]["limit"], q["facts"]["reason"]) == ("self_limit", "idea", "idea", "follows")
    assert [o["value"] for o in q["options"]] == ["develop", "other"] and "Have it studied?" in q["question"] and "cannot join two" in q["question"]
    row = selflimits.Limits(tmp_path).rows()[0]
    assert (row["key"], row["kind"], row["state"], row["why"], row["reason"]) == ("idea.contacts_merge", "idea", "study", MERGE["why"], "follows") and started == ["idea.contacts_merge"]
    again = registry.execute("self_propose_capability", MERGE)
    assert again["asked"] is False and "already asked for this to be studied" in again["next"] and len(put) == 1      # proposed once
    text = selflimits.prompt_lines(selflimits.Limits(tmp_path))
    assert "Do not propose them again." in text and "  - contacts_merge: Join two contacts that are the same person." in text and "Report them with the same name" not in text


def test_a_proposal_the_person_refuses_is_not_made_again_and_one_nobody_can_answer_waits_on_the_list(tmp_path):
    registry, put, started = proposing(tmp_path / "a", [selflimits.OTHER])
    out = registry.execute("self_propose_capability", MERGE)
    assert (out["asked"], out["person"]) == (True, "other") and started == [] and selflimits.Limits(tmp_path / "a").rows()[0]["state"] == "other"
    assert registry.execute("self_propose_capability", MERGE)["asked"] is False and len(put) == 1
    alone = ToolRegistry()
    selflimits.register(alone, selflimits.Limits(tmp_path / "b", clock))
    out = alone.execute("self_propose_capability", {**MERGE, "reason": "general"})
    assert out["asked"] is False and "waits on the person's list" in out["next"] and selflimits.Limits(tmp_path / "b").rows()[0]["state"] == "open"
    with pytest.raises(ValueError):
        alone.execute("self_propose_capability", {**MERGE, "why": "  "})
