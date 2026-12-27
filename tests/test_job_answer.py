"""A question the agent puts to the person is settled without them when their own words already answer it, or when it is a fact the agent can
read by itself (tadamoo/job/answer.py): what the look is shown, what plain code refuses of its answer, and what the agent loop and the
`ask_user` tool do with it. Scripted models, no engine."""
import json

import pytest

from test_agent_loop import ScriptedClient, call, make, say, ws        # noqa: F401

from tadamoo import course, side_uses
from tadamoo.agent_loop import ASKED, FINAL, MAX_QUESTION_LOOKS
from tadamoo.job import answer
from tadamoo.job.record import Job
from tadamoo.permissions import PermissionLevel, PermissionManager
from tadamoo.planner_tools import register_ask_tool
from tadamoo.target import LOOP_MARK

REQUEST = "Write the report on the March sales in Italian, as a Word file, and keep it under two pages."
LANGUAGE = {"id": "lang", "kind": "single", "text": "Which language should the report be in?",
            "options": [{"id": "o1", "label": "Italian"}, {"id": "o2", "label": "English"}]}
WHERE = {"id": "where", "kind": "free", "text": "Which folder holds the sales data?", "options": []}
TONE = {"id": "tone", "kind": "single", "text": "Which tone do you prefer?", "options": [{"id": "o1", "label": "Formal"}, {"id": "o2", "label": "Friendly"}]}
IN_WORDS = {"source": answer.PERSON_WORDS, "answer": "Italian", "quote": "the report on the March sales in Italian", "first_step": "", "why": "said"}
BY_WORK = {"source": answer.OWN_WORK, "answer": "", "quote": "", "first_step": "list the working folder and look for the sales files", "why": "a fact"}
THEIRS = {"source": answer.PERSON_ONLY, "answer": "", "quote": "", "first_step": "", "why": "a taste"}


class Looker:
    """The model the look is asked of: `said` is question id -> the fields it gives; it records what it read."""

    def __init__(self, said=None, fail=None, raw=None, window=30000):
        self.said, self.fail, self.raw, self.calls, self.window = said or {}, fail, raw, [], window

    def side_context(self):
        return self.window

    def chat_completion(self, messages, **kw):
        self.calls.append((messages, kw))
        if self.fail:
            raise self.fail
        text = self.raw if self.raw is not None else json.dumps({"answers": [{"id": k, **v} for k, v in self.said.items()]})
        return {"choices": [{"message": {"content": text}}]}


def on():
    return True


# ---------------------------------------------------------------------------------------------------------------- what plain code decides

def test_a_quote_is_the_persons_own_words_as_they_wrote_them_and_about_the_question():
    assert answer.quoted("the report on the March sales in Italian", REQUEST, LANGUAGE, "Italian")
    assert answer.quoted("  The REPORT on the March sales in “Italian”. ", REQUEST, LANGUAGE, "Italian")      # case, marks and spaces do not make it other words
    assert not answer.quoted("the report must be written in Italian", REQUEST, LANGUAGE, "Italian")           # near it is not it
    assert not answer.quoted("in Italian", REQUEST, LANGUAGE, "Italian")                                      # too few words to mean something
    assert not answer.quoted("keep it under two pages", REQUEST, LANGUAGE, "Italian")                         # theirs, but about something else


@pytest.mark.parametrize("question", [
    {"id": "a", "kind": "confirm", "text": "Is Italian right?", "options": []},
    {"id": "a", "kind": "secret", "text": "The key of the service", "options": []},
    {"id": "a", "kind": "free", "text": "Who should receive it?", "options": [], "involves": ["people: the sales team"]},
    {"id": "a", "kind": "free", "text": "May I delete the old report first?", "options": []},
    {"id": "a", "kind": "single", "text": "What next?", "options": [{"id": "o1", "label": "Send it to the client"}, {"id": "o2", "label": "Wait"}]},
    {"id": "a", "kind": "free", "text": "Posso sovrascrivere il file che c'è già?", "options": []},
    {"id": "a", "kind": "free", "text": "Quale carta uso per il pagamento?", "options": []}])
def test_what_is_the_persons_to_decide_is_never_settled_whatever_the_look_says(question):
    assert answer.reserved(question)
    assert answer.settle(question, {**IN_WORDS, "answer": "Send it to the client"}, REQUEST) is None
    looker = Looker({"a": IN_WORDS})
    assert answer.make_answerer(on, looker)([question], REQUEST) == {} and looker.calls == []                 # the look is not even asked


def test_an_answer_to_a_choice_is_one_of_the_options_offered():
    assert answer.fitted(LANGUAGE, "italian") == {"picked": ["o1"], "text": ""}
    assert answer.fitted(LANGUAGE, "Italian, I think") is None and answer.fitted(LANGUAGE, "French") is None and answer.fitted(LANGUAGE, "") is None
    several = {**LANGUAGE, "kind": "multi"}
    assert answer.fitted(several, "Italian ; English") == {"picked": ["o1", "o2"], "text": ""}
    assert answer.fitted(several, "Italian ; Italian") is None
    assert answer.fitted(WHERE, "  the folder   data ") == {"picked": [], "text": "the folder data"}


def test_each_source_is_believed_only_with_what_it_must_show():
    assert answer.settle(LANGUAGE, IN_WORDS, REQUEST) == {"source": answer.PERSON_WORDS, "answer": {"picked": ["o1"], "text": ""}, "quote": IN_WORDS["quote"]}
    assert answer.settle(LANGUAGE, {**IN_WORDS, "quote": "the person wants Italian for the report"}, REQUEST) is None     # words the person never wrote
    assert answer.settle(LANGUAGE, {**IN_WORDS, "answer": "French"}, REQUEST) is None
    assert answer.settle(WHERE, BY_WORK, REQUEST) == {"source": answer.OWN_WORK, "first_step": BY_WORK["first_step"]}
    assert answer.settle(WHERE, {**BY_WORK, "first_step": "look"}, REQUEST) is None                                        # no step to take
    assert answer.settle(TONE, THEIRS, REQUEST) is None and answer.settle(TONE, {}, REQUEST) is None


def test_the_look_reads_the_persons_words_and_the_questions_and_nothing_else():
    looker = Looker({"lang": IN_WORDS, "tone": THEIRS})
    found = answer.make_answerer(on, looker)([LANGUAGE, TONE], REQUEST)
    assert list(found) == ["lang"] and found["lang"]["answer"] == {"picked": ["o1"], "text": ""}
    messages, kw = looker.calls[0]
    assert len(messages) == 2 and messages[0]["content"] == answer.SYSTEM and "tools" not in kw
    body = messages[1]["content"]
    assert REQUEST in body and "id lang (single): Which language should the report be in?" in body and "option: Italian" in body and "id tone" in body
    assert kw["response_format"]["json_schema"]["name"] == "question_sources" and kw["temperature"] == 0.0
    assert kw["extra"]["cache_slot"] == "side_only"                         # it runs in the technical session or not at all


def test_no_look_without_the_switch_the_use_a_model_or_the_persons_words_and_a_failed_look_settles_nothing():
    looker = Looker({"lang": IN_WORDS})
    assert answer.make_answerer(lambda: False, looker)([LANGUAGE], REQUEST) == {}
    assert answer.make_answerer(on, None)([LANGUAGE], REQUEST) == {}
    assert answer.make_answerer(on, looker)([LANGUAGE], "  ") == {}
    side_uses.save(answer.USE, on=False)
    try:
        assert answer.make_answerer(on, looker)([LANGUAGE], REQUEST) == {}
    finally:
        side_uses.save(answer.USE, on=True)
    assert looker.calls == []
    none = Looker({"lang": IN_WORDS}, window=0)                             # no technical session: the conversation's own slot is never taken for the look
    assert answer.make_answerer(on, none)([LANGUAGE], REQUEST) == {} and none.calls == []
    assert answer.make_answerer(on, Looker(fail=TimeoutError("slow")))([LANGUAGE], REQUEST) == {}
    assert answer.make_answerer(on, Looker(raw="Italian, surely."))([LANGUAGE], REQUEST) == {}


# ---------------------------------------------------------------------------------------------------------------- the agent and its ask tool

def asking(ws, client, looker):
    """An agent with `ask_user`, a person who is there, and the look; what was put to the person and the events are kept."""
    agent, _ = make(ws, client, permissions=PermissionManager(level=PermissionLevel.AUTO), max_turns=12)
    shown, seen = [], []
    register_ask_tool(agent.tools, agent, lambda payload: shown.append(payload))             # None comes back: the card is on the person's screen
    agent.answerer = answer.make_answerer(on, looker)
    agent.on_event = seen.append
    return agent, shown, seen


def ask(*questions, call_id="q1"):
    return call("ask_user", {"questions": [{k: v for k, v in q.items() if k != "id"} | {"options": [{"label": o["label"]} for o in q["options"]]} for q in questions]}, call_id)


def test_a_question_the_request_already_answers_is_answered_from_it_and_the_agent_goes_on(ws):
    client = ScriptedClient(ask(LANGUAGE), say("The report is written, in Italian."))
    looker = Looker({"q1": IN_WORDS})
    agent, shown, seen = asking(ws, client, looker)
    agent.run(REQUEST)
    assert agent.stop_reason == FINAL and shown == [] and len(looker.calls) == 1
    result = next(m["content"] for m in client.sent[-1] if m["role"] == "tool")
    assert "were not put to the user" in result and '-> Italian (the person already said it: "the report on the March sales in Italian")' in result
    assert "ask that question again and the user will be asked" in result
    settled = [e for e in seen if e.get("type") == "question_settled"]
    assert len(settled) == 1 and settled[0]["source"] == answer.PERSON_WORDS and settled[0]["answer"] == "Italian" and settled[0]["quote"] == IN_WORDS["quote"]


def test_a_fact_the_agent_can_read_comes_back_as_the_step_to_read_it(ws):
    client = ScriptedClient(ask(WHERE), say("Found it and wrote the report."))
    agent, shown, seen = asking(ws, client, Looker({"q1": BY_WORK}))
    agent.run(REQUEST)
    result = next(m["content"] for m in client.sent[-1] if m["role"] == "tool")
    assert shown == [] and "a fact you can read yourself. First step: list the working folder" in result
    assert [e["source"] for e in seen if e.get("type") == "question_settled"] == [answer.OWN_WORK]


def test_the_same_question_asked_again_goes_to_the_person(ws):
    client = ScriptedClient(ask(LANGUAGE), ask(LANGUAGE, call_id="q2"))
    looker = Looker({"q1": IN_WORDS})
    agent, shown, _ = asking(ws, client, looker)
    agent.run(REQUEST)
    assert agent.stop_reason == ASKED and len(shown) == 1 and shown[0]["questions"][0]["text"] == LANGUAGE["text"]
    assert len(looker.calls) == 1                                           # the second time nobody is asked but the person


def test_a_card_with_one_question_that_is_theirs_goes_to_the_person_whole(ws):
    client = ScriptedClient(ask(LANGUAGE, TONE))
    agent, shown, seen = asking(ws, client, Looker({"q1": IN_WORDS, "q2": THEIRS}))
    agent.run(REQUEST)
    assert agent.stop_reason == ASKED and [q["text"] for q in shown[0]["questions"]] == [LANGUAGE["text"], TONE["text"]]
    assert not [e for e in seen if e.get("type") == "question_settled"]


def test_the_card_of_the_course_watch_is_the_harness_own_and_always_reaches_the_person(ws):
    miss = lambda n: call("read_file", {"path": f"missing{n}.txt"}, f"r{n}")            # noqa: E731
    client = ScriptedClient(*[miss(n) for n in range(8)], say("never reached"))
    looker = Looker({"q1": BY_WORK})
    agent, shown, seen = asking(ws, client, looker)
    agent.permissions = PermissionManager(level=PermissionLevel.DEFAULT)                 # at this level the card goes to the person
    agent.course = course.Watcher()
    agent.run("Read the missing files")
    assert [e["stage"] for e in seen if e.get("type") == "course_check"][-1] == "card"
    assert agent.stop_reason == ASKED and len(shown) == 1 and looker.calls == []


def test_an_answer_that_ends_on_a_question_the_request_answers_sends_the_agent_back_once(ws):
    client = ScriptedClient(say("I can start now.\nWhich language should the report be in?"), say("Done, in Italian."))
    looker = Looker({"q1": {**IN_WORDS, "answer": "Italian"}})
    agent, _, seen = asking(ws, client, looker)
    agent.run(REQUEST)
    assert agent.stop_reason == FINAL and len(agent.turns) == 2
    note = client.sent[-1][-1]["content"]
    assert note.startswith("[harness] Your answer ended on a question for the person.") and '-> Italian (the person already said it:' in note
    assert "id q1 (free): Which language should the report be in?" in looker.calls[0][0][1]["content"]
    job = Job(turn="t1", origin="person", request=REQUEST)
    for e in seen:
        job.see(e)
    assert job.passes == 1 and job.sent_back == ["a question that did not need the person"]


def test_an_answer_that_is_not_a_question_or_whose_question_is_theirs_ends_as_it_did(ws):
    for final, said in (("The report is written.", {"q1": IN_WORDS}), ("The report is written.\nDo you prefer a formal tone?", {"q1": THEIRS})):
        client = ScriptedClient(say(final))
        looker = Looker(said)
        agent, _, seen = asking(ws, client, looker)
        agent.run(REQUEST)
        assert agent.stop_reason == FINAL and len(agent.turns) == 1 and len(looker.calls) == (0 if final.endswith(".") else 1)
        assert not [e for e in seen if e.get("type") == "question_settled"]


def test_a_request_gets_a_few_looks_and_then_every_question_is_the_persons(ws):
    finals = [say(f"Step {n}.\nWhere is the data file number {n}?") for n in range(MAX_QUESTION_LOOKS + 1)]
    client = ScriptedClient(*finals)
    looker = Looker({"q1": BY_WORK})
    agent, _, _ = asking(ws, client, looker)
    agent.run(REQUEST)
    assert len(looker.calls) == MAX_QUESTION_LOOKS and len(agent.turns) == MAX_QUESTION_LOOKS + 1 and agent.stop_reason == FINAL


def test_a_step_of_the_target_loop_and_an_agent_without_the_look_ask_as_before(ws):
    client = ScriptedClient(say("Which language should the report be in?"))
    looker = Looker({"q1": IN_WORDS})
    agent, _, _ = asking(ws, client, looker)
    agent.run(LOOP_MARK + "task 1 of 3\n" + REQUEST)
    assert looker.calls == [] and len(agent.turns) == 1
    client = ScriptedClient(ask(LANGUAGE))
    agent, shown, _ = asking(ws, client, looker)
    agent.answerer = None
    agent.run(REQUEST)
    assert agent.stop_reason == ASKED and len(shown) == 1 and looker.calls == []
