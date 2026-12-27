"""The long answer from the harness's side: the deterministic check of a request, the card (or the offer taken where nobody watches), the
control line of the Agentic coding tab, and the harness writing the text itself (estimate, plan, parts, check). The model-called tool `plan_long_answer`
is gone. Scripted model, no engine."""
import copy
import json
import re
import threading
import time

import pytest

from tadamoo import agent_loop as al
from tadamoo import questions as qs
from tadamoo.session import Session, SessionStore
from tadamoo.stack import AgentConfig, build_agent
from tadamoo.tools import create_standard_tool_registry
from tadamoo import longform as lf
from test_longform_flow import Script, filler, fix, reviewing


class Model(Script):
    """The flow's scripted calls, and the agent's own calls (those that carry tools) from `steps`."""

    def __init__(self, *steps, **kw):
        super().__init__(**kw)
        self.steps, self.agent_calls = list(steps), []

    def chat_completion(self, messages, tools=None, on_delta=None, **kwargs):
        if tools:
            self.agent_calls.append(copy.deepcopy(messages))
            return self.steps.pop(0) if self.steps else self.writer(messages)
        return super().chat_completion(messages, on_delta=on_delta, **kwargs)

    @staticmethod
    def writer(messages):
        """What a model does with the note of a length the person gave: calls write_long once with that length, then says it is done."""
        if messages[-1].get("role") == "tool":
            return say("Fatto: il testo è nel file.")
        note = next((m["content"] for m in reversed(messages) if "call write_long" in str(m.get("content")) or "chiama write_long" in str(m.get("content"))), "")
        words = re.search(r"words=(\d+)", note)
        call = {"id": "w1", "type": "function", "function": {"name": "write_long", "arguments": json.dumps(
            {"brief": next(m["content"] for m in messages if m.get("role") == "user" and not str(m.get("content")).startswith("[")), "words": int(words.group(1)) if words else 0})}}
        return {"choices": [{"message": {"role": "assistant", "content": "", "tool_calls": [call]}, "finish_reason": "tool_calls"}]}

    def _part(self, messages, last):
        src = re.search(r"-----\n(.*?)\n-----", last, re.S)
        if "Source of this part" in last and src:
            return "Il fiume corre verso il mare e la gente che vive sulle sue rive ha costruito città da molto tempo. " + filler("t", 40) + "."
        return super()._part(messages, last)

    limit = 15000                                           # the reply length set for the model: a part holds 60% of it

    def length_limit(self, timeout=3.0):
        return self.limit

    def context_window(self):
        return None


def say(text):
    return {"choices": [{"message": {"role": "assistant", "content": text}, "finish_reason": "stop"}]}


class Events:
    def __init__(self):
        self.items, self.cond = [], threading.Condition()

    def __call__(self, event):
        with self.cond:
            self.items.append(event)
            self.cond.notify_all()

    def wait(self, kind, timeout=20.0, after=0):
        end = time.monotonic() + timeout
        with self.cond:
            while True:
                for e in self.items[after:]:
                    if e["event"] == kind:
                        return e
                left = end - time.monotonic()
                if left <= 0:
                    raise AssertionError(f"no {kind} event; got {[e['event'] for e in self.items]}")
                self.cond.wait(left)

    def kinds(self):
        return [e["event"] for e in self.items]

    def progress(self):
        return [e["data"] for e in self.items if e["event"] == "agent" and e["data"].get("type") == "long_answer"]

    def shown(self):
        return "".join(e["text"] for e in self.items if e["event"] == "delta" and e.get("kind") == "content")


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    monkeypatch.setattr("tadamoo.stack.local_now", None)
    monkeypatch.setattr(lf, "_side", lambda client=None: {"session": "tech"})


def session_with(tmp_path, client, unattended=False, mode="auto"):
    ws = tmp_path / "ws"
    ws.mkdir(parents=True, exist_ok=True)
    built = build_agent(AgentConfig(workspace=str(ws), data_dir=str(tmp_path / "data"), use_memory=False, use_checkpoints=False,
                                    permission_mode=mode, max_turns=6), client=client)
    events = Events()
    session = Session(built, SessionStore(tmp_path / "hist", redact=built.agent.secrets.mask_secrets), events, session_id="s1", sleep=lambda s: None,
                      unattended=unattended)
    return session, events, built


ASK = "Scrivi un report di 10.000 parole sui fiumi d'Europa"
ASK_EN = "Write a report of 12000 words about the rivers of Europe"
ASK_EN_3 = "Write a report of 27000 words about the rivers of Europe"           # three parts of what a reply holds
ASK_RUN = "Write a report about the rivers of Europe" + chr(10) * 2 + "[long answer: mode=write; language=English]"       # the control line: the harness writes it


def long_file(tmp_path):
    """The text write_long saved last, under the working folder."""
    return sorted((tmp_path / "ws" / ".tadamoo" / "artifacts").glob("long_*.md"), key=lambda f: f.stat().st_mtime)[-1].read_text(encoding="utf-8")


def accept(session, ev, q, option=0, after=0):
    answer = qs.ANSWER_HEADER + "\n1. " + q["text"][:60] + " -> " + q["options"][option]["label"] + " (your recommended option)\n" + qs.GO_ON
    session.send("m2", answer)
    return ev.wait("done", after=after)


# -- the tool is gone ---------------------------------------------------------------------------------------------------

def test_the_model_called_tool_no_longer_exists(tmp_path):
    registry, _ = create_standard_tool_registry(tmp_path)
    assert registry.get("plan_long_answer") is None
    assert "plan_long_answer" not in [s["function"]["name"] for s in registry.schemas()]
    assert not hasattr(registry, "longform")
    with pytest.raises(ImportError):
        __import__("harness.longform_tool")


def harness_notes(built):
    return [m["content"] for m in built.agent.messages if m.get("note") and str(m.get("content")).startswith("[harness] ") and "parts" in str(m["content"]).lower() + "parti"]


def test_the_harness_writing_the_text_never_asks_the_agent_for_it(tmp_path):
    model = Model(estimate=12000, plan_chunks=2)
    session, ev, built = session_with(tmp_path, model)
    session.send("m1", ASK_RUN)
    done = ev.wait("done")
    assert done["stop_reason"] == al.FINAL and model.agent_calls == []
    assert "plan_long_answer" not in str(built.agent.messages)


# -- a length the person gave that cannot be one reply: the model reads the request first, then write_long ------------------

def test_a_length_beyond_one_reply_goes_to_the_model_with_a_note_and_no_card_and_it_writes_with_write_long(tmp_path):
    model = Model(plan_chunks=2)
    session, ev, built = session_with(tmp_path, model)
    session.send("m1", ASK_EN)
    done = ev.wait("done")
    assert "ask" not in ev.kinds() and done["stop_reason"] == al.FINAL and done["final"] == "Fatto: il testo è nel file."
    note = next(str(m["content"]) for m in built.agent.messages if m.get("note") and "12,000 words" in str(m.get("content")))
    assert "call write_long once for the whole text with words=12000" in note and "waiting for their go" in note
    assert any("words=12000" in str(m.get("content")) for m in model.agent_calls[0])                  # the model reads the note before anything
    assert long_file(tmp_path).count("Opening paragraph of chapter") == 2
    asked = [c["kind"] for c in model.calls]
    assert asked[0] == "plan" and asked.count("part") == 2 and asked.count("review") >= 1        # the length was given: no estimate


class Audit:
    def __init__(self):
        self.rows = []

    def record(self, actor, action, details):
        self.rows.append((action, details))


def test_each_part_is_kept_in_the_audit_with_what_it_asked_wrote_and_ended_with(tmp_path):
    model = Model(estimate=12000, plan_chunks=2)
    session, ev, built = session_with(tmp_path, model)
    built.agent.audit = Audit()
    session.send("m1", ASK_RUN)
    ev.wait("done")
    parts = [d for action, d in built.agent.audit.rows if action == "long_part"]
    assert [p["index"] for p in parts] == [1, 2] and all(p["finish"] == "stop" and p["calls"] >= 1 and "completion_tokens" in p for p in parts)
    assert parts[0]["request"].startswith("Part 1 of 2.") and parts[0]["target"] > 0 and parts[0]["words"] > 0


SHORT_ASKS = [
    ("Scrivi un racconto di 12000 parole", "it"),
    ("Scrivi 15000 parole sulla storia di Roma", "it"),
    ("Scrivimi un libro di 40 pagine sul mare", "it"),
    ("Scrivi un report di 14.000 parole sui fiumi d'Europa", "it"),
    ("Write 12000 words on the history of Rome", "en"),
    ("Write a story of 20000 words", "en"),
]


@pytest.mark.parametrize("text,lang", SHORT_ASKS)
def test_the_note_of_a_short_request_is_in_the_language_of_the_request(tmp_path, text, lang):
    assert len(text.split()) <= 10
    session, ev, built = session_with(tmp_path, Model())
    session.send("m1", text)
    ev.wait("done")
    notes = [m["content"] for m in built.agent.messages if m.get("note") and str(m.get("content")).startswith("[harness] ")]
    note = next(n for n in notes if "parole" in n or "words" in n)
    if lang == "it":
        assert "Il testo richiesto è di circa" in note and "chiama write_long" in note
    else:
        assert "The text asked is about" in note and "call write_long" in note


def test_a_request_whose_language_cannot_be_told_gets_the_english_note(tmp_path):
    session, ev, built = session_with(tmp_path, Model())
    session.send("m1", "Write 12000 words")
    ev.wait("done")
    assert any("The text asked is about" in str(m.get("content")) for m in built.agent.messages if m.get("note"))


def test_the_text_is_kept_as_a_file_and_the_history_keeps_what_it_is_and_where(tmp_path):
    model = Model(say("Fatto."), estimate=12000, plan_chunks=2)
    session, ev, built = session_with(tmp_path, model)
    session.send("m1", ASK_RUN)
    done = ev.wait("done")
    last = built.agent.messages[-1]
    assert last["role"] == "assistant" and last["content"].startswith("[long text] «Rivers»") and last["file"]["path"] == "rivers.md"
    assert (tmp_path / "ws" / "rivers.md").read_text(encoding="utf-8") == done["final"]
    assert "Chapter 1" in last["content"] and "read_file with outline=true" in last["content"] and len(last["content"]) < 3000
    n = len(ev.items)
    session.send("m3", "Thanks, now give me a one line summary")
    ev.wait("done", after=n)
    sent = [m for m in model.agent_calls[0] if m.get("role") == "assistant"]
    assert sent and not any("Opening paragraph of chapter 1" in str(m.get("content")) for m in sent)
    assert any("[long text]" in str(m.get("content")) and "file" not in m for m in sent)


# -- a length one reply may still fit within its band: one go ---------------------------------------------------------------

def test_a_length_one_reply_may_still_fit_within_the_band_is_tried_in_one_go(tmp_path):
    model = Model(say("Eccola, corta."))
    session, ev, built = session_with(tmp_path, model)
    session.send("m1", ASK)                                          # 10,000 words: 80 % of them fit a reply of 9,000
    done = ev.wait("done")
    assert "ask" not in ev.kinds() and done["final"] == "Eccola, corta." and model.calls == [] and len(model.agent_calls) == 1


def test_a_finished_reply_under_the_band_of_a_length_asked_offers_to_go_on_with_the_missing_words(tmp_path):
    model = Model(say("Eccola, una storia breve. " + " ".join(["parola"] * 1100)))
    session, ev, built = session_with(tmp_path, model)
    session.send("m1", "Write a report of 11000 words about the rivers of Europe")
    ev.wait("done")
    chip = ev.wait("suggestions")["items"][0]["prompt"]
    assert "1,100 words of the 11,000" in chip and "9,800" in chip and "without concluding" in chip               # the numbers are rounded to the hundred


def test_a_reply_inside_the_band_after_tool_work_or_for_a_short_ask_offers_nothing(tmp_path):
    session, ev, built = session_with(tmp_path, Model(say("Una risposta breve.")))
    session.send("m1", "Write a note of 300 words")
    ev.wait("done")
    time.sleep(0.3)
    assert not [e for e in ev.items if e.get("event") == "suggestions" and "words of the" in str(e.get("items"))]


def test_where_nobody_watches_the_model_writes_it_with_write_long_too(tmp_path):
    model = Model()
    session, ev, built = session_with(tmp_path, model, unattended=True)
    session.send("m1", ASK_EN_3)
    done = ev.wait("done")
    assert "ask" not in ev.kinds() and done["stop_reason"] == al.FINAL and long_file(tmp_path).count("Opening paragraph of chapter") == 3
    assert any("The text asked is about 27,000 words" in str(m.get("content")) and "words=27000" in str(m.get("content")) for m in built.agent.messages)


def test_ordinary_requests_are_left_alone(tmp_path):
    model = Model(say("Ciao."))
    session, ev, built = session_with(tmp_path, model)
    session.send("m1", "Scrivi una poesia di 12 righe sul mare")
    done = ev.wait("done")
    assert "ask" not in ev.kinds() and done["final"] == "Ciao." and model.calls == []


def test_an_estimate_under_the_threshold_gives_the_request_back_to_the_model(tmp_path):
    model = Model(say("Eccola."), estimate=900)
    session, ev, built = session_with(tmp_path, model, unattended=True)
    session.send("m1", "Write about the rivers of Europe" + chr(10) * 2 + "[long answer: mode=write; language=English]")      # no length: the model is asked for one
    done = ev.wait("done")
    assert done["final"] == "Eccola." and [c["kind"] for c in model.calls] == ["estimate"]
    assert [p["event"] for p in ev.progress()] == ["estimate"] and ev.progress()[0]["long"] is False


def test_the_side_session_reaches_the_short_calls_only(tmp_path):
    model = Model(review=reviewing([fix("insert_after", 2, "Closing paragraph of chapter 2 wraps up the argument")]), estimate=12000)
    session, ev, built = session_with(tmp_path, model, unattended=True)
    session.send("m1", ASK_RUN)
    ev.wait("done")
    by = {k: [c for c in model.calls if c["kind"] == k] for k in ("estimate", "plan", "review", "part", "fix")}
    assert by["fix"] and by["part"]
    for kind in ("estimate", "plan", "review"):
        assert by[kind] and all(c["extra"].get("session") == "tech" for c in by[kind])
    for kind in ("part", "fix"):
        assert all("session" not in c["extra"] for c in by[kind])


def test_a_fix_changes_the_text_the_page_shows_and_the_history_keeps(tmp_path):
    model = Model(review=reviewing([fix("replace", 3, "Middle paragraph of chapter 3 holds `code3`")]), estimate=27000)
    session, ev, built = session_with(tmp_path, model, unattended=True)
    session.send("m1", ASK_RUN)
    done = ev.wait("done")
    revised = next(p for p in ev.progress() if p["event"] == "revised")
    assert "Rewritten paragraph of chapter 3" in revised["text"] and revised["text"] == done["final"] == built.agent.turns[-1].assistant_content
    assert (tmp_path / "ws" / built.agent.messages[-1]["file"]["path"]).read_text(encoding="utf-8") == done["final"]
    assert "Middle paragraph of chapter 3" not in done["final"] and "Middle paragraph of chapter 2" in done["final"]
    last = ev.progress()[-1]
    assert last["event"] == "done" and last["applied"] == 1 and last["unapplied"] == []


def test_what_the_check_could_not_apply_is_in_the_final_event(tmp_path):
    model = Model(review=reviewing([fix("replace", 1, "a sentence that does not exist in this part")]))
    session, ev, built = session_with(tmp_path, model, unattended=True)
    session.send("m1", ASK_EN)
    ev.wait("done")
    last = ev.progress()[-1]
    assert last["applied"] == 0 and last["unapplied"][0]["reason"] == "not_found" and any(w["code"] == "fix_not_applied" for w in last["warnings"])


def test_stopping_during_the_text_keeps_what_was_written(tmp_path):
    model = Model()
    session, ev, built = session_with(tmp_path, model, unattended=True)
    original = model.chat_completion

    def stopping(messages, **kw):
        out = original(messages, **kw)
        if model.of("part"):
            built.agent.cancel.set()
        return out
    model.chat_completion = stopping
    session.send("m1", ASK_EN)
    done = ev.wait("done")
    assert done["error"] == "" and done["stop_reason"] == al.CANCELLED and len(model.of("part")) == 1 and "review" not in [p["event"] for p in ev.progress()]


# -- the control line of the Agentic coding tab ----------------------------------------------------------------------------------

def test_a_length_chosen_by_hand_skips_the_estimate_and_the_card(tmp_path):
    model = Model()
    session, ev, built = session_with(tmp_path, model)
    session.send("m1", "Write about the rivers of Europe, with care\n\n[long answer: mode=write; words=27000; language=English]")
    done = ev.wait("done")
    assert "ask" not in ev.kinds() and done["stop_reason"] == al.FINAL and model.of("estimate") == []
    assert [p["source"] for p in ev.progress() if p["event"] == "estimate"] == ["asked"]
    first = model.of("plan")[0]["messages"][-1]["content"]
    assert "Write about the rivers of Europe, with care" in first and "[long answer" not in first


def test_a_translation_by_hand_goes_part_by_part_from_the_message(tmp_path):
    source = "The river runs to the sea and the people on its banks have lived there for a very long time, building towns. " * 3
    model = Model()
    session, ev, built = session_with(tmp_path, model)
    session.send("m1", "Translate this\n\n" + source + "\n\n[long answer: mode=translate; language=Italian]")
    done = ev.wait("done")
    assert "ask" not in ev.kinds() and done["stop_reason"] == al.FINAL and model.of("estimate") == [] and model.of("plan") == []
    asked = model.of("part")
    assert len(asked) == 1 and "long answer" not in asked[0]["messages"][-1]["content"] and "Translate this" in asked[0]["messages"][-1]["content"]
    assert "fiume" in done["final"]


def test_a_detected_translation_takes_the_language_and_the_source_from_the_request(tmp_path):
    body = ("The river runs to the sea and the people on its banks have lived there for a very long time, building towns and villages. " * 450).strip()
    model = Model()
    session, ev, built = session_with(tmp_path, model, unattended=True)
    session.send("m1", "Translate this text into Italian\n\n" + body)
    done = ev.wait("done")
    assert done["stop_reason"] == al.FINAL and model.of("estimate") == []
    first = model.of("part")[0]["messages"]
    assert "Italian" in first[0]["content"] and "Translate this text into Italian" not in first[-1]["content"]


def test_a_translation_that_names_no_language_is_left_to_the_model(tmp_path):
    body = ("The river runs to the sea and the people on its banks have lived there for a very long time, building towns and villages. " * 130).strip()
    model = Model(say("Which language?"))
    session, ev, built = session_with(tmp_path, model, unattended=True)
    session.send("m1", "Please translate\n\n" + body)
    done = ev.wait("done")
    assert done["final"] == "Which language?" and model.calls == []


# -- write_long: a long text inside a turn that does other things -----------------------------------------------------

def test_write_long_writes_a_text_in_parts_into_a_file_and_says_where(tmp_path):
    model = Model(estimate=27000, plan_chunks=3)
    session, ev, built = session_with(tmp_path, model)
    out = built.agent.tools.execute("write_long", {"brief": "Chapter 2 of the book on rivers", "words": 27000, "path": "book/02.md"})
    text = (tmp_path / "ws" / "book" / "02.md").read_text(encoding="utf-8")
    assert text.count("Opening paragraph of chapter") == 3
    assert "book/02.md" in str(out) and "3 parts" in str(out)
    assert [c["kind"] for c in model.calls].count("part") == 3 and model.agent_calls == []
    assert [p["event"] for p in ev.progress()][-1] == "done"
    assert ev.shown() == ""                      # the text goes to the file, not into the chat


def test_write_long_refuses_to_replace_a_file_and_keeps_the_text_out_of_the_way(tmp_path):
    model = Model(estimate=12000, plan_chunks=3)
    session, ev, built = session_with(tmp_path, model)
    (tmp_path / "ws" / "a.md").write_text("mine", encoding="utf-8")
    out = str(built.agent.tools.execute("write_long", {"brief": "Something long", "words": 12000, "path": "a.md"}))
    assert "not saved" in out and (tmp_path / "ws" / "a.md").read_text(encoding="utf-8") == "mine"


def test_write_long_without_a_path_saves_under_the_artifacts_folder_and_a_short_text_is_left_to_the_model(tmp_path):
    session, ev, built = session_with(tmp_path, Model(estimate=12000, plan_chunks=3))
    out = str(built.agent.tools.execute("write_long", {"brief": "The rivers of Europe", "words": 12000}))
    assert ".tadamoo/artifacts/long_the-rivers-of-europe_" in out
    session, ev, built = session_with(tmp_path / "b", Model(estimate=300, plan_chunks=1))
    assert "write it yourself" in str(built.agent.tools.execute("write_long", {"brief": "A short note"}))


def test_write_long_is_always_in_the_tool_list_and_needs_a_brief(tmp_path):
    session, ev, built = session_with(tmp_path, Model())
    assert "write_long" in [s["function"]["name"] for s in built.agent.tools.schemas()]
    assert "needs a brief" in str(built.agent.tools.execute("write_long", {"brief": " "}))


# -- several separate texts, and a text that needs work first: the model goes on, with write_long ------------------------

class Sink:
    def __init__(self):
        self.rows = []

    def record(self, id, status, title, children=None, metadata=None):
        self.rows.append((id, status, title))


CHAPTERS = "Scrivi un libro sul Vibe Coding con dieci capitoli, uno alla volta\n\n[long answer: mode=write; words=3000]"


def test_ten_chapters_are_not_written_as_one_text_the_model_is_told_to_use_write_long_for_each(tmp_path):
    model = Model(say("Fatto."))
    session, ev, built = session_with(tmp_path, model)
    session.task_sink = Sink()
    session.send("m1", CHAPTERS)
    done = ev.wait("done")
    assert done["stop_reason"] == al.FINAL and model.calls == [] and len(model.agent_calls) == 1
    note = next(m["content"] for m in built.agent.messages if str(m.get("content")).startswith("[harness] Long answer:"))
    assert "10 separate texts" in note and "write_long" in note and "10. Capitolo 10" in note
    assert [r[1] for r in session.task_sink.rows].count("pending") == 10


def test_a_text_that_depends_on_a_file_is_left_to_the_model_which_writes_the_long_part_with_write_long(tmp_path):
    model = Model(say("Fatto."))
    session, ev, built = session_with(tmp_path, model)
    session.send("m1", "Scrivi un report di 5000 parole basato su docs/notes.md\n\n[long answer: mode=write; words=5000]")
    assert ev.wait("done")["stop_reason"] == al.FINAL and model.calls == [] and len(model.agent_calls) == 1


def test_a_judged_length_is_never_fixed_upfront_the_model_works_first_and_chooses_with_write_long(tmp_path):
    """size=heuristic (no number at all, even for a request with no file or page in it - the one case the fixed-words path would otherwise
    run _long_run on at once) and size=hybrid (a number, but only as a base) both leave the turn to the model, the same as a request that
    needs a file read first, with a note that says why and how to call write_long."""
    model = Model(say("Fatto."))
    session, ev, built = session_with(tmp_path, model)
    session.send("m1", "Scrivi qualcosa sui fiumi d'Europa\n\n[long answer: mode=write; size=heuristic]")
    assert ev.wait("done")["stop_reason"] == al.FINAL and model.calls == [] and len(model.agent_calls) == 1
    note = next(m["content"] for m in built.agent.messages if str(m.get("content")).startswith("[harness] Long answer: the length is judged"))
    assert "leave `words` out (or 0)" in note and "write_long" in note

    model2 = Model(say("Fatto."))
    session2, ev2, built2 = session_with(tmp_path, model2)
    session2.send("m1", "Scrivi qualcosa sui fiumi d'Europa\n\n[long answer: mode=write; size=hybrid; words=9000]")
    assert ev2.wait("done")["stop_reason"] == al.FINAL and model2.calls == [] and len(model2.agent_calls) == 1
    note2 = next(m["content"] for m in built2.agent.messages if str(m.get("content")).startswith("[harness] Long answer: the length is judged"))
    assert "About 9000 words" in note2 and "not a target to hit exactly" in note2 and "write_long" in note2


def test_the_model_is_told_when_the_control_is_on_and_when_it_goes_off_and_only_then(tmp_path):
    model = Model(say("a"), say("b"), say("c"), say("d"))
    session, ev, built = session_with(tmp_path, model)
    on = "Scrivi qualcosa su docs/notes.md\n\n[long answer: mode=write; words=3000]"
    for i, text in enumerate((on, on, "Grazie", "Grazie")):
        seen = len(ev.items)
        session.send(f"m{i}", text)
        ev.wait("done", after=seen)
    states = [m["content"] for m in built.agent.messages if str(m.get("content")).startswith("[state]")]
    assert len(states) == 2 and "long_answer=on (write, about 3000 words)" in states[0] and states[1] == "[state] long_answer=off"


# -- the length of this model decides, and a thinking that used the whole output is rescued ----------------------------------

def empty(finish="length"):
    return {"choices": [{"message": {"role": "assistant", "content": "", "reasoning_content": "thinking on and on"}, "finish_reason": finish}]}


class Measured(Model):
    limit = 0                                               # nothing set and nothing measured: the general number


def test_the_capacity_is_the_reply_length_set_or_measured_times_the_words_a_token_makes_and_the_general_one_without_either():
    assert lf.capacity() == lf.Capacity(lf.GENERAL_REPLY_TOKENS, lf.WORDS_PER_TOKEN_PERCENT)
    assert lf.capacity(15000).words == 9000 and lf.capacity(40000).words == 24000 and lf.capacity(15000, 50).words == 7500
    long_text = "Write a report of 12000 words about the rivers of Europe"
    assert lf.detect_long_request(long_text, cap=lf.capacity(15000)) is not None
    assert lf.detect_long_request(long_text, cap=lf.capacity(40000)) is None                                 # a model that writes 40,000 tokens well answers it in one go
    assert lf.detect_long_request("Write a report of 8000 words about the rivers of Europe", cap=lf.capacity(15000)) is None
    assert lf.detect_long_request("Write a report of 10000 words about the rivers of Europe", cap=lf.capacity(15000)) is None          # 80 % of it fits a reply: one go
    assert lf.detect_long_request("Write a report of 11250 words about the rivers of Europe", cap=lf.capacity(15000)) is None
    auto = lf.detect_long_request("Write a report of 11300 words about the rivers of Europe", cap=lf.capacity(15000))
    assert auto is not None and auto["auto"] is True and auto["parts"] == 2                                           # not even the low end fits: parts at once
    assert lf.detect_long_request("Write exactly 10000 words about the rivers of Europe", cap=lf.capacity(15000))["auto"] is True    # the band of an exact length is narrow
    assert lf.chunk_count(30000, 0, lf.capacity(15000).words) == 4                                           # a part holds what a reply holds


def test_a_model_known_to_write_short_replies_gets_a_report_in_parts_earlier(tmp_path):
    model = Measured(estimate=5000, plan_chunks=2)
    model.limit = 6000                                       # a reply of 3,600 words: a 5000-word report is over it
    session, ev, built = session_with(tmp_path, model, unattended=True)
    session.send("m1", "Write a report of 5000 words about the rivers of Europe")
    ev.wait("done")
    assert long_file(tmp_path).count("Opening paragraph of chapter") == 2


def test_without_a_measure_the_general_threshold_still_applies(tmp_path):
    model = Measured(say("Eccolo."))
    session, ev, built = session_with(tmp_path, model, unattended=True)
    session.send("m1", "Write a report of 5000 words about the rivers of Europe")                    # 6,750 tokens: under the general number, the model answers
    assert ev.wait("done")["final"] == "Eccolo." and model.calls == []
    model = Measured(estimate=12000, plan_chunks=2)
    session, ev, built = session_with(tmp_path / "big", model, unattended=True)
    session.send("m1", ASK_EN)                                                                       # 16,200 tokens: over it, in two parts
    ev.wait("done")
    assert long_file(tmp_path / "big").count("Opening paragraph of chapter") == 2


def test_a_thinking_that_used_the_whole_output_is_rescued_by_writing_the_text_in_parts(tmp_path):
    model = Measured(empty(), empty(), estimate=18000)
    session, ev, built = session_with(tmp_path, model, unattended=True)
    session.send("m1", "Explain how rivers shape the valleys they cross")
    done = ev.wait("done")
    assert done["stop_reason"] == al.FINAL and done["final"].count("Opening paragraph of chapter") == 3, done
    assert [p["event"] for p in ev.progress()][0] == "estimate"


def test_a_short_text_is_asked_again_at_a_lower_thinking_level_after_the_parts_were_not_needed(tmp_path):
    model = Measured(empty(), say("Eccola."), estimate=900)
    session, ev, built = session_with(tmp_path, model, unattended=True)
    session.send("m1", "Explain how rivers shape the valleys they cross")
    done = ev.wait("done")
    assert done["final"] == "Eccola." and ev.progress()[0]["long"] is False                  # the parts came first, the estimate said short
    assert len(model.agent_calls) == 2 and "Think very briefly" in str(model.agent_calls[1][-1]["content"])


def test_with_the_switch_off_the_thinking_is_left_as_it_is_and_the_answer_stays_empty(tmp_path):
    model = Measured(empty(), estimate=900)
    session, ev, built = session_with(tmp_path, model, unattended=True)
    built.agent.empty_retry = False
    session.send("m1", "Explain how rivers shape the valleys they cross")
    done = ev.wait("done")
    assert done["stop_reason"] == al.EMPTY and len(model.agent_calls) == 1


def test_the_switch_off_does_not_stop_the_parts_for_a_long_text(tmp_path):
    model = Measured(empty(), estimate=18000)
    session, ev, built = session_with(tmp_path, model, unattended=True)
    built.agent.empty_retry = False
    session.send("m1", "Explain how rivers shape the valleys they cross")
    done = ev.wait("done")
    assert done["stop_reason"] == al.FINAL and done["final"].count("Opening paragraph of chapter") == 3 and len(model.agent_calls) == 1


def test_where_the_parts_cannot_be_made_an_empty_answer_goes_straight_to_the_lower_level(tmp_path):
    """No parts for a conversation that only asks: the second try at a lower level is the way."""
    model = Measured(empty(), say("Fatto."))
    session, ev, built = session_with(tmp_path, model, unattended=True, )
    session.ask_only = True
    session.send("m1", "Explain how rivers shape the valleys they cross")
    done = ev.wait("done")
    assert done["final"] == "Fatto." and model.calls == [] and len(model.agent_calls) == 2


def test_the_words_a_token_makes_is_the_conversations_and_changes_what_is_long(tmp_path):
    from tadamoo.session import _valid_settings
    ask = "Write a report of 9000 words about the rivers of Europe"
    model = Measured(say("Eccolo."))
    model.limit = 15000                                      # at 60 percent a reply holds 9000 words: 8000 is not long
    session, ev, built = session_with(tmp_path, model, unattended=True)
    session.send("m1", ask)
    assert ev.wait("done")["final"] == "Eccolo." and model.calls == []
    model = Measured(estimate=9000, plan_chunks=2)
    model.limit = 15000
    session, ev, built = session_with(tmp_path / "other", model, unattended=True)
    session.set_words_per_token(45)                         # a language that makes fewer words a token: a reply holds 6750, 80 % of 9000 does not fit
    session.send("m1", ask)
    ev.wait("done")
    assert long_file(tmp_path / "other").count("Opening paragraph of chapter") == 2
    assert _valid_settings({"words_per_token": 65}) and _valid_settings({"words_per_token": 0})
    assert not _valid_settings({"words_per_token": 9}) and not _valid_settings({"words_per_token": "65"}) and not _valid_settings({"words_per_token": True})


# -- the end of a final answer -------------------------------------------------------------------------------------------

def session_with_files(tmp_path, client):
    ws = tmp_path / "ws"
    ws.mkdir(parents=True, exist_ok=True)
    built = build_agent(AgentConfig(workspace=str(ws), data_dir=str(tmp_path / "data"), use_memory=False, use_checkpoints=False, permission_mode="default",
                                    max_turns=6, attachments_dir=str(tmp_path / "att"), outputs_dir=str(tmp_path / "out"), run_id="s1"), client=client)
    events = Events()
    session = Session(built, SessionStore(tmp_path / "hist", redact=built.agent.secrets.mask_secrets), events, session_id="s1", sleep=lambda s: None)
    return session, events, built


def test_a_very_long_final_answer_is_also_kept_as_a_file_with_a_link(tmp_path):
    cap = lf.capacity()
    text = "# Il fiume\n\n" + " ".join(["parola"] * (cap.words + 100)) + "\n"
    model = Measured(say(text))
    session, ev, built = session_with_files(tmp_path, model)
    session.send("m1", "Parlami dei fiumi")
    done = ev.wait("done")
    link = re.search(r"\[(il_fiume\.md)\]\(tadamoo-file:([a-f0-9]+)\)\s*$", done["final"])
    assert done["stop_reason"] == al.FINAL and link and done["final"].startswith(text.rstrip())
    assert (tmp_path / "out" / "s1" / link.group(2) / "il_fiume.md").read_text(encoding="utf-8") == text
    assert any(e.get("event") == "delta" and "tadamoo-file:" in e.get("text", "") for e in ev.items)
    kept = built.agent.messages[-1]
    assert kept["content"].startswith("[long text] «Il fiume»") and link.group(0) in kept["content"] and kept["file"]["id"] == link.group(2)
    assert al.answer_text(built.agent.turns).endswith(link.group(0))


def test_a_short_answer_or_one_that_already_has_a_link_is_left_as_it_is(tmp_path):
    session, ev, built = session_with_files(tmp_path, Measured(say("Una risposta breve.")))
    session.send("m1", "Ciao")
    assert ev.wait("done")["final"] == "Una risposta breve." and not (tmp_path / "out").exists()
    text = "[a.md](tadamoo-file:abc123) " + " ".join(["parola"] * (lf.capacity().words + 100))
    session, ev, built = session_with_files(tmp_path / "b", Measured(say(text)))
    session.send("m1", "Ciao")
    assert ev.wait("done")["final"] == text


def test_the_older_steps_are_folded_when_the_answer_is_final_and_not_on_the_next_request(tmp_path):
    session, ev, built = session_with_files(tmp_path, Measured(say("Fatto.")))
    folds = []
    built.agent.fold_if_due = lambda: folds.append(len(ev.items)) or True
    session.send("m1", "Ciao")
    done = ev.wait("done")
    time.sleep(0.5)
    assert folds and folds[0] >= 1 and done["final"] == "Fatto."


class FoldContext:
    budget_tokens, mask_at = 1000, 0.8

    def __init__(self, tokens):
        self.tokens, self.prepared = tokens, 0

    def estimate_tokens(self, messages):
        return self.tokens

    def start_at(self, share):
        return share * self.budget_tokens

    def prepare(self, messages):
        self.prepared += 1
        return messages

    def take_released(self):
        return []

    def take_compaction(self):
        return {"n": 1, "reason": "threshold", "tokens_before": 900, "tokens_after": 300, "replaced": 3, "prefix": {}} if self.prepared else None


def test_folding_after_an_answer_happens_only_over_the_threshold_and_adds_no_mission_card(tmp_path):
    session, ev, built = session_with_files(tmp_path, Measured())
    agent = built.agent
    agent.context = FoldContext(500)
    assert agent.fold_if_due() is False and agent.context.prepared == 0
    agent.context = FoldContext(900)
    n = len(agent.messages)
    assert agent.fold_if_due() is True and agent.context.prepared == 1
    assert not any("Mission card" in str(m.get("content")) for m in agent.messages[n:])


def test_write_long_says_a_text_in_two_languages_is_two_calls_each_written_in_its_language(tmp_path):
    session, ev, built = session_with(tmp_path, Model())
    schema = next(s for s in built.agent.tools.schemas() if s["function"]["name"] == "write_long")["function"]["description"]
    assert "two calls, one per `language`" in schema and "not a translation of the other" in schema
