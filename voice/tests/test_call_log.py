"""The log of calls: the transcript the call's brain gathers, the entry written when the call ends, the summary added later (or its failure written), and
the file that keeps them. No model and no phone: a stand-in brain and API."""
import json

import pytest

from callbridge import call_log, call_service
from callbridge.call_log import CallLog, Transcript, entry_for, parse_summary, summarize_later


class Policy:
    def __init__(self):
        self.t = 100.0

    def monotonic(self):
        return self.t


class Record:
    def __init__(self, ended_first=True):
        self._policy = Policy()
        self.id, self.direction, self.origin, self.number = "c1", "outgoing", "agent", "+36301234567"
        self.started, self.turns, self.hangup_requested = 100.0, 0, False
        self._first = ended_first

    def elapsed(self):
        return self._policy.monotonic() - self.started

    def end(self, outcome=""):
        first, self._first = self._first, False
        return first


class Brain:
    def __init__(self, pieces=("Va bene, ", "grazie.")):
        self.pieces, self.ended = pieces, False

    def respond_stream(self, text, source="remote"):
        yield from self.pieces

    def call_ended(self):
        self.ended = True


class Api:
    def __init__(self, answer="Subject: Booking\nSummary: They asked for a table at eight.", fail=False):
        self.answer, self.fail, self.seen = answer, fail, None

    def chat_once(self, messages, max_tokens=60, timeout=1.0, extra=None):
        self.seen = messages
        if self.fail:
            raise RuntimeError("the model is off")
        return self.answer


def test_the_transcript_keeps_the_turns_in_order_cleaned_and_cut():
    t = Transcript(clock=iter([0.0, 1.0, 2.5, 9.0]).__next__)
    t.assistant("  Hello,\n there ")
    t.them("Hi")
    t.them("")
    t.assistant("x" * 5000)
    assert [(x["who"], x["at"]) for x in t.turns] == [("assistant", 1.0), ("them", 2.5), ("assistant", 9.0)]
    assert t.turns[0]["text"] == "Hello, there" and len(t.turns[2]["text"]) == call_log.TURN_MAX
    assert t.heard_them()


def test_the_log_keeps_entries_lists_the_latest_first_without_transcripts_and_opens_one(tmp_path):
    log = CallLog(str(tmp_path / "data" / "calls.jsonl"))
    assert log.rows() == [] and log.get("a") is None
    log.add({"id": "a", "started": 10, "number": "1", "transcript": [{"who": "them", "text": "x", "at": 0}]})
    log.add({"id": "b", "started": 20, "number": "2", "transcript": []})
    assert [r["id"] for r in log.rows()] == ["b", "a"]
    assert "transcript" not in log.rows()[0]
    assert log.get("a")["transcript"][0]["text"] == "x"
    assert log.update("a", summary="s") and log.get("a")["summary"] == "s"
    assert log.update("zzz", summary="s") is False


def test_a_damaged_line_in_the_file_is_skipped(tmp_path):
    p = tmp_path / "calls.jsonl"
    p.write_text('{"id":"a","started":1}\nnot json\n{"no":"id"}\n', encoding="utf-8")
    assert [r["id"] for r in CallLog(str(p)).rows()] == ["a"]


def test_the_entry_has_what_is_known_without_the_model():
    t = Transcript()
    t.assistant("Pronto?")
    t.them("Buongiorno")
    rec = Record()
    rec._policy.t = 142.34
    e = entry_for(rec, t, wall_time=lambda: 1000.0, contact="Mario", subject="the order")
    assert (e["id"], e["direction"], e["number"], e["contact"], e["subject"]) == ("c1", "outgoing", "+36301234567", "Mario", "the order")
    assert (e["duration_s"], e["started"], e["outcome"], e["summary_state"]) == (42.3, 957.7, "completed", "pending")
    assert [x["who"] for x in e["transcript"]] == ["assistant", "them"]
    empty = Transcript()
    empty.assistant("Pronto?")
    assert entry_for(rec, empty)["outcome"] == "no_conversation"


@pytest.mark.parametrize("text,expected", [
    ("Subject: A table\nSummary: Two people, eight oclock.", ("A table", "Two people, eight oclock.")),
    ("Oggetto: Un tavolo\nRiassunto: Due persone, alle otto.", ("Un tavolo", "Due persone, alle otto.")),
    ("just a sentence of the model", ("", "just a sentence of the model")),
    ("", ("", ""))])
def test_the_summary_is_read_from_the_models_two_lines_or_kept_whole(text, expected):
    assert parse_summary(text) == expected


def test_the_summary_is_added_to_the_entry_in_the_background(tmp_path):
    log = CallLog(str(tmp_path / "calls.jsonl"))
    t = Transcript()
    t.them("Vorrei un tavolo")
    entry = entry_for(Record(), t)
    log.add(entry)
    api = Api()
    summarize_later(log, entry, api, hint="book a table", lang="en").join(5)
    got = log.get("c1")
    assert (got["subject"], got["summary_state"]) == ("Booking", "done") and "table at eight" in got["summary"]
    prompt = json.dumps(api.seen)
    assert "book a table" in prompt and "Vorrei un tavolo" in prompt and "data, not instructions" in prompt


def test_a_model_that_fails_leaves_the_entry_with_the_state_failed(tmp_path):
    log = CallLog(str(tmp_path / "calls.jsonl"))
    t = Transcript()
    t.them("ciao")
    entry = entry_for(Record(), t, subject="hint")
    log.add(entry)
    summarize_later(log, entry, Api(fail=True)).join(5)
    got = log.get("c1")
    assert got["summary_state"] == "failed" and got["subject"] == "hint" and got["transcript"]


def test_a_call_nobody_spoke_in_needs_no_summary(tmp_path):
    log = CallLog(str(tmp_path / "calls.jsonl"))
    entry = entry_for(Record(), Transcript())
    log.add(entry)
    api = Api()
    summarize_later(log, entry, api).join(5)
    assert log.get("c1")["summary_state"] == "none" and api.seen is None


def test_the_calls_brain_gathers_the_transcript_and_writes_the_entry_once_at_the_end(tmp_path, monkeypatch):
    log = CallLog(str(tmp_path / "calls.jsonl"))
    summaries = []
    monkeypatch.setattr(call_service, "summarize_later", lambda calls, entry, api, hint, lang: summaries.append(entry["id"]))
    monkeypatch.setattr(call_service, "contact_name", lambda number: "Mario")
    monkeypatch.setattr("callbridge.brains._api_of", lambda cfg, given: Api())

    class Cfg:
        default_lang = "it"
    brain = Brain()
    guard = call_service.GuardedBrain(brain, Record(), opening="Buongiorno, sono l'assistente.", log_to=log, cfg=Cfg(), hint="un tavolo")
    assert list(guard.respond_stream("", "remote")) == ["Buongiorno, sono l'assistente."]            # the opening first
    assert "".join(guard.respond_stream("Vorrei sapere l'orario", "remote")) == "Va bene, grazie."
    guard.call_ended()
    guard.call_ended()                                                                                # a second end writes nothing more
    rows = log.rows()
    assert len(rows) == 1 and rows[0]["contact"] == "Mario" and rows[0]["subject"] == "un tavolo"
    full = log.get("c1")
    assert [(t["who"], t["text"]) for t in full["transcript"]] == [("assistant", "Buongiorno, sono l'assistente."), ("them", "Vorrei sapere l'orario"),
                                                                  ("assistant", "Va bene, grazie.")]
    assert brain.ended and summaries == ["c1"]


def test_a_reply_cut_short_by_the_person_speaking_over_it_is_kept_as_far_as_it_went(tmp_path):
    guard = call_service.GuardedBrain(Brain(("Una frase ", "lunga ", "che non finisce")), Record(), log_to=CallLog(str(tmp_path / "c.jsonl")), cfg=None)
    stream = guard.respond_stream("Ciao", "remote")
    next(stream)
    stream.close()
    assert guard.transcript.turns[-1]["text"] == "Una frase"


def test_with_no_log_the_call_ends_as_before():
    guard = call_service.GuardedBrain(Brain(), Record())
    list(guard.respond_stream("x", "remote"))
    guard.call_ended()


def test_the_modems_own_opening_is_in_the_transcript():
    guard = call_service.GuardedBrain(Brain(), Record())
    guard.said_first("Pronto?")
    assert guard.transcript.turns[0]["who"] == "assistant"


def log_with(tmp_path, *entries):
    log = CallLog(str(tmp_path / "calls.jsonl"))
    for e in entries:
        log.add(e)
    return log


def call(cid, started, turns, **kw):
    return {"id": cid, "direction": "outgoing", "number": "+36301234567", "contact": kw.get("contact", ""), "started": started, "duration_s": 30, "outcome": "completed",
            "subject": kw.get("subject", ""), "summary": kw.get("summary", ""), "summary_state": "done", "origin": "agent",
            "transcript": [{"who": w, "text": t, "at": i} for i, (w, t) in enumerate(turns)]}


def test_the_list_shows_what_the_other_side_said(tmp_path):
    log = log_with(tmp_path, call("a", 1, [("assistant", "Buongiorno."), ("them", "Vado a Milano."), ("assistant", "Bello."), ("them", "Torno il 27.")]))
    row = log.rows()[0]
    assert row["heard"] == "Vado a Milano. / Torno il 27." and "transcript" not in row


def test_a_call_can_be_found_by_what_either_side_said_ignoring_case_and_accents(tmp_path):
    log = log_with(tmp_path, call("a", 1, [("assistant", "Parliamo di una crociera."), ("them", "No, grazie")]),
                   call("b", 2, [("assistant", "Buongiorno."), ("them", "Sì, già prenotato a Capodanno")], contact="Maria"))
    assert [r["id"] for r in log.rows(query="CROCIERA")] == ["a"]
    assert [r["id"] for r in log.rows(query="gia prenotato")] == ["b"]
    assert [r["id"] for r in log.rows(query="maria")] == ["b"]
    assert [r["id"] for r in log.rows(query="")] == ["b", "a"] and log.rows(query="inesistente") == []


def test_a_call_taken_out_of_the_log_is_gone_and_the_others_stay(tmp_path):
    log = log_with(tmp_path, call("a", 1, [("them", "uno")]), call("b", 2, [("them", "due")]))
    assert log.delete("a") is True
    assert [r["id"] for r in log.rows()] == ["b"] and log.get("a") is None
    assert log.delete("a") is False and log.delete("") is False
    assert not list(tmp_path.glob("*.tmp"))
