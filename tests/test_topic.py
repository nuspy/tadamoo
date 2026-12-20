"""What a conversation is about, and the notes and earlier conversations that follow it: set once there are enough words, changed only by a
long message on something else, never by a short one; the notes come once per subject and replace the ones before."""
from tadamoo.memory import MemoryStore
from tadamoo.topic import CHANGE_SHARED, Topic, key_words, related

BOOK = ("scrivi un libro di circa 180000-200000 parole riguardo alla demonolatria in Europa dal 476 a oggi, un capitolo per paese. Prima fammi "
        "delle domande, poi fai una ricerca e un piano editoriale, e parti solo al mio via. Il libro va in inglese e in italiano.")
PAIN = ("mi fa male la pancia da due giorni dopo cena, ho nausea e un po' di febbre: cosa posso fare per far diminuire il dolore, quali farmaci "
        "da banco posso prendere e quando devo andare dal medico?")


def test_a_message_that_names_its_subject_sets_it_at_once_and_short_ones_never_change_it():
    t = Topic()
    assert t.update(BOOK) and "demonolatria" in t.words and "europa" in t.words
    assert "scrivi" not in t.words and "parole" not in t.words and not any(w.isdigit() for w in t.words)
    for short in ("stato??", "passami il file su tailscale", "ok vai", "dimmi dove sono stati salvati i due files"):
        assert not t.update(short)
    assert "demonolatria" in t.query()


def test_the_words_of_how_a_text_is_asked_are_not_its_subject():
    t = Topic()
    t.update("scrivi un saggio di 15.000 parole sulla storia della stregoneria in Ucraina, un capitolo per secolo. Prima fammi delle domande, "
             "poi fai un piano, e parti solo al mio via. Lo voglio in italiano e in inglese, in due file separati.")
    assert {"stregoneria", "ucraina", "storia"} <= set(t.words)
    assert not set(t.words) & {"saggio", "capitolo", "domande", "piano", "parti", "solo", "via", "italiano", "inglese", "separati"}


def test_an_answer_with_reasoning_or_a_fence_around_its_json_still_names_the_subject():
    class Tech:
        def chat_completion(self, **kw):
            return {"choices": [{"message": {"content": '<think>the subject is witchcraft</think>\n```json\n{"subject": "stregoneria in Ucraina", '
                                                        '"keywords": ["strega", "processi"]}\n```'}}]}
    import tadamoo.topic as topic
    t = Topic(lambda: Tech())
    real = topic.side_extra_for
    topic.side_extra_for = lambda client, use, chars, answer: {"session": "tech"}
    try:
        assert t.update(BOOK)
    finally:
        topic.side_extra_for = real
    assert t.label == "stregoneria in Ucraina" and t.words[:2] == ["strega", "processi"]


def test_short_first_messages_wait_for_the_answers_before_the_subject_is_set():
    t = Topic()
    assert not t.update("ciao") and not t.update("stato??") and t.words == []
    t.heard("Il libro sulla demonolatria in Europa è a metà: scritti i capitoli su Italia, Francia, Spagna e Germania, manca la versione inglese.")
    assert t.update("e adesso?") and "demonolatria" in t.words


def test_a_long_message_on_something_else_starts_a_new_subject():
    t = Topic()
    t.update(BOOK)
    assert t.update(PAIN) and "pancia" in t.words and "demonolatria" not in t.words
    assert len(set(key_words(BOOK)) & set(t.words)) < CHANGE_SHARED


def test_the_technical_session_names_the_subject_when_it_can():
    class Tech:
        stays_local = staticmethod(lambda: True)

        def chat_completion(self, **kw):
            return {"choices": [{"message": {"content": '{"subject": "storia della demonolatria", "keywords": ["demoni", "culto", "inquisizione"]}'}}]}
    import tadamoo.topic as topic
    t = Topic(lambda: Tech())
    real = topic.side_extra_for
    topic.side_extra_for = lambda client, use, chars, answer: {"session": "tech"}
    try:
        assert t.update(BOOK)
    finally:
        topic.side_extra_for = real
    assert t.label == "storia della demonolatria" and t.words[:3] == ["demoni", "culto", "inquisizione"] and "demonolatria" in t.words


def test_in_a_conversation_the_name_is_given_beside_the_work_and_used_from_the_next_request():
    import threading
    import tadamoo.topic as topic
    go = threading.Event()

    class Tech:
        stays_local = staticmethod(lambda: True)

        def chat_completion(self, **kw):
            go.wait(10)                                                       # the technical session is slow
            return {"choices": [{"message": {"content": '{"subject": "storia della demonolatria", "keywords": ["demoni", "culto"]}'}}]}
    t = Topic(lambda: Tech(), background=True)
    real = topic.side_extra_for
    topic.side_extra_for = lambda client, use, chars, answer: {"session": "tech"}
    try:
        assert t.update(BOOK) and t.label == "" and "demonolatria" in t.words     # the first request does not wait: the words plain code found
        go.set()
        t.wait()
    finally:
        topic.side_extra_for = real
    assert t.label == "storia della demonolatria" and t.words[:2] == ["demoni", "culto"] and "demonolatria" in t.words
    assert t.update("ok vai") is True                                         # the next request takes the notes of the named subject, once
    assert t.update("stato??") is False and not Topic(background=True).update("ciao")


class Index:
    def __init__(self, hits):
        self.hits = hits

    def search(self, query, limit=5):
        return self.hits


def test_the_earlier_conversations_that_come_are_those_on_the_subject_and_never_this_one():
    words = Topic()
    words.update(BOOK)
    hits = [{"session": "now", "title": "Libro demonolatria", "snippet": "demonolatria libro", "at": 0},
            {"session": "a1", "title": "Demonology QW 4", "snippet": "la demonolatria in Europa, capitolo Italia", "at": 1795000000},
            {"session": "b2", "title": "mal di pancia", "snippet": "il libro di ricette", "at": 1795000000}]
    text = related(Index(hits), words.words, "now")
    assert "a1" in text and "now" not in text and "b2" not in text and "open_past" in text
    assert related(Index([]), words.words, "now") == "" and related(None, words.words, "now") == ""


def test_notes_come_once_per_subject_and_replace_the_ones_before(tmp_path):
    import test_longform_session as tls
    from tadamoo.memory import default_db_path
    from tadamoo.stack import AgentConfig, build_agent
    from tadamoo.session import Session, SessionStore
    ws = tmp_path / "ws"
    ws.mkdir()
    model = tls.Model(tls.say("Va bene."), tls.say("Ecco."), tls.say("Fatto."), tls.say("Ok."))
    built = build_agent(AgentConfig(workspace=str(ws), data_dir=str(tmp_path / "data"), use_memory=True, use_checkpoints=False,
                                    permission_mode="auto", max_turns=6), client=model)
    built.memory.add_memory("Libro sulla demonolatria in Europa: capitoli per paese, versione italiana e inglese", "decision")
    built.memory.add_memory("Mal di pancia e nausea: il medico consiglia dieta leggera e farmaci da banco per il dolore", "fact")
    built.memory.add_memory("STATO PSLLMKit: skill coordinate-claude-code creata", "status")
    events = tls.Events()
    session = Session(built, SessionStore(tmp_path / "hist", redact=built.agent.secrets.mask_secrets), events, session_id="s1", sleep=lambda s: None)
    session.send("m1", BOOK)
    events.wait("done")
    notes = [m for m in built.agent.messages if m.get("memories")]
    assert len(notes) == 1 and "demonolatria" in notes[0]["content"] and "PSLLMKit" not in notes[0]["content"]
    n = len(events.items)
    session.send("m2", "stato??")
    events.wait("done", after=n)
    assert [m for m in built.agent.messages if m.get("memories")] == notes                    # a short message brings nothing
    n = len(events.items)
    session.send("m3", PAIN)
    events.wait("done", after=n)
    now = [m for m in built.agent.messages if m.get("memories")]
    assert len(now) == 1 and "pancia" in now[0]["content"] and "demonolatria" not in now[0]["content"]
    assert all("memories" not in m for call in model.agent_calls for m in call)                # the mark never reaches the model
