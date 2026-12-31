"""The diary: a page for each day that is over, each line with its conversation, private and deleted ones out, encrypted, read by the tool and at the start of a conversation."""
import json
import time

import pytest

from serve.diary_api import DiaryApi
from serve.diary_worker import DiaryWorker
from tadamoo.diary import Diary, DiaryError, bounds, day_of, next_day, register_diary_tool, transcript_of
from tadamoo.forget import Forgetter
from tadamoo.tools.registry import ToolRegistry

NOON = time.mktime((2026, 12, 30, 12, 0, 0, 0, 0, -1))
TODAY, YESTERDAY = "2026-12-30", "2026-12-29"


class Model:
    """Answers with one line for each conversation and an opening; `fail` answers come first."""
    def __init__(self, *fail):
        self.fail, self.calls = list(fail), []

    def chat_completion(self, messages, **more):
        body = json.loads(messages[1]["content"].split("\n", 1)[1])
        self.calls.append(body)
        if self.fail:
            bad = self.fail.pop(0)
            if isinstance(bad, Exception):
                raise bad
            return {"choices": [{"message": {"content": bad}}]}
        if "said" in body:
            got = {"lines": [{"section": "open", "text": f"I still have to finish {body['conversation']}"}, {"section": "facts", "text": "password: hunter2"}, {"section": "gossip", "text": "x"}]}
        else:
            got = {"opening": f"A day of {len(body['lines'])} lines.", "closed": [x["id"] for x in body["open_before"]]}
        return {"choices": [{"message": {"content": json.dumps(got)}}]}


def said(cid, day=YESTERDAY, title=""):
    at = bounds(day)[0] + 3600
    return {"id": cid, "title": title or f"the {cid}", "messages": [{"role": "user", "content": f"words of {cid}", "ts": at}, {"role": "assistant", "content": "done", "ts": at + 1}]}


def make(tmp_path, talks, model=None, free=lambda: True, **more):
    now = [NOON]
    diary = Diary(tmp_path / "pm", key=bytes(range(32)), clock=lambda: now[0])
    model = model or Model()
    worker = DiaryWorker(diary, lambda: model, free, lambda a, b: [c for c in talks if a <= c["messages"][0]["ts"] < b], clock=lambda: now[0], **more)
    return diary, worker, model, now


def run(worker):
    n = 0
    while worker.step():
        n += 1
        assert n < 100
    return n


def test_a_page_for_each_day_that_is_over_and_none_for_today(tmp_path):
    talks = [said("boat", next_day(YESTERDAY, -1)), said("tax"), said("house"), said("now", TODAY)]
    diary, worker, model, now = make(tmp_path, talks, changes=lambda a, b: ["I changed my own code: a fix."] if a == bounds(YESTERDAY)[0] else [])
    run(worker)
    assert [p["day"] for p in diary.pages()] == [YESTERDAY, next_day(YESTERDAY, -1)] and diary.day_to_write() is None
    page = diary.pages()[0]
    assert [(x["section"], x["conversation"]) for x in page["lines"]] == [("open", "tax"), ("open", "house"), ("self", "self")] and page["opening"] == "A day of 3 lines."
    assert diary.pages()[1]["lines"][0]["closed"] == YESTERDAY                          # what was open was done the day after
    assert not any("hunter2" in json.dumps(p) for p in diary.pages()) and b"finish" not in diary.path.read_bytes()
    assert not any("words of now" in json.dumps(c) for c in model.calls)
    now[0] = bounds(next_day(TODAY))[0] + 60
    assert worker.step() is False                                                       # just after midnight: not yet
    now[0] += 3600
    run(worker)
    assert diary.pages()[0]["day"] == TODAY


def test_an_interrupted_page_goes_on_and_a_failed_call_waits(tmp_path):
    diary, worker, model, now = make(tmp_path, [said("a"), said("b")], Model(ConnectionError("gone"), "no page"))
    for _ in range(2):
        run(worker)
        assert worker.error and diary.day_to_write() == YESTERDAY and diary.pages() == []
        now[0] += 700
    while diary.read_already(YESTERDAY) != ["a"]:
        assert worker.step()
    again = DiaryWorker(Diary(tmp_path / "pm", key=bytes(range(32)), clock=lambda: now[0]), lambda: model, lambda: True, worker.said_between, clock=lambda: now[0])
    run(again)
    assert [x["conversation"] for x in diary.pages()[0]["lines"]] == ["a", "b"] and sum("words of a" in json.dumps(c) for c in model.calls) == 3
    busy = make(tmp_path / "2", [said("a")], free=lambda: False)
    run(busy[1])
    assert busy[2].calls == [] and busy[1].error == ""


def test_a_conversation_that_goes_takes_its_lines_and_the_opening_is_written_again(tmp_path):
    talks = [said("a"), said("b")]
    diary, worker, model, _ = make(tmp_path, talks)
    run(worker)
    assert diary.pages()[0]["opening"] == "A day of 2 lines."
    Forgetter(None, None, diary=diary).forget("a")
    assert diary.pages()[0]["opening"] == "" and "the a" not in json.dumps(diary._read())
    talks.pop(0)
    run(worker)
    assert diary.pages()[0]["opening"] == "A day of 1 lines." and [x["conversation"] for x in diary.pages()[0]["lines"]] == ["b"]
    Forgetter(None, None, diary=diary).keep_out("b")                                    # marked private
    assert diary.pages() == [] and diary.day_to_write() is None


def test_a_conversation_deleted_while_it_is_read_leaves_nothing(tmp_path):
    talks = [said("a")]
    diary, worker, model, _ = make(tmp_path, talks)
    ask = model.chat_completion
    model.chat_completion = lambda messages, **more: (ask(messages, **more), talks.clear())[0]
    run(worker)
    assert diary.pages() == []


def test_the_model_sees_the_tools_by_name_and_not_what_they_returned():
    text = transcript_of([{"role": "user", "content": "Fix it"}, {"role": "tool", "name": "edit_file", "content": '{"success": false, "x": "from a page"}'}, {"role": "tool", "name": "edit_file", "content": "ok"},
                          {"role": "assistant", "content": [{"type": "text", "text": "Fixed"}]}, {"role": "user", "content": "note", "note": True}])
    assert text == "Person: Fix it\n\n[TaDaMoo used: edit_file x2 (1 failed)]\n\nTaDaMoo: Fixed"


def test_a_long_conversation_is_read_in_parts(tmp_path):
    long = said("a")
    long["messages"][0]["content"] = "\n\n".join(f"paragraph {i} " + "word " * 60 for i in range(200))
    diary, worker, model, _ = make(tmp_path, [long])
    run(worker)
    parts = [c for c in model.calls if "said" in c]
    assert len(parts) >= 3 and parts[1]["already_written"] and "paragraph 199 " in parts[-1]["said"] and diary.read_already(YESTERDAY)[0] == "a"


def test_the_tool_the_start_of_a_conversation_and_the_switches(tmp_path):
    diary, worker, _, _ = make(tmp_path, [said("a")])
    run(worker)
    registry, here = ToolRegistry(), [True]
    register_diary_tool(registry, diary, allowed=lambda: here[0])
    read = registry._tools["read_diary"].handler
    assert read()["pages"][0]["lines"][0]["conversation"] == "a" and read(day=TODAY, days=2)["pages"][0]["day"] == YESTERDAY and read(day=TODAY)["pages"] == []
    assert read(query="nothing alike")["pages"] == [] and "2026-12-31" in read(day="yesterday")["error"]
    assert "A day of 1 lines." in diary.recent_message() and "still open: I still have to finish the a" in diary.recent_message()
    here[0] = False
    assert read()["pages"] == []
    here[0] = True
    diary.set_settings({"use": False})
    assert diary.recent_message() is None and read()["pages"] == []
    diary.set_settings({"write": False})
    worker.said_between = None
    assert worker.step() is False


def test_the_page_s_side(tmp_path):
    diary, worker, _, _ = make(tmp_path, [said("a", next_day(TODAY, -i)) for i in range(1, 4)])
    run(worker)
    api = DiaryApi(diary, worker)
    got = api.overview()
    assert len(got["pages"]) == 3 and got["settings"] == {"write": True, "use": True} and got["worker"] == {"writing": None, "error": ""} and got["older"] == ""
    assert api.post("delete", {"id": got["pages"][0]["lines"][0]["id"]}) == {"deleted": 1} and len(api.overview()["pages"]) == 2
    for action, req in (("delete", {"id": "x"}), ("clear", {}), ("settings", {"write": "yes"}), ("else", {})):
        with pytest.raises(DiaryError):
            api.post(action, req)
    assert api.post("clear", {"confirm": True})["deleted"] >= 2 and api.overview()["pages"] == [] and diary.day_to_write() is None      # and the days gone by are not written again
    assert day_of(bounds(TODAY)[0]) == TODAY
