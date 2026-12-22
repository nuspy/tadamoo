"""Choosing the brain: the voice commands in Italian and English, the mode of a session's brain, the hotkeys of the two brains, and that what is
spoken never carries code whichever brain answers."""
import collections

import pytest

from callbridge import spoken
from callbridge.brains import DirectBrain, HarnessBrain, ModeBrain, make_brain
from callbridge.config import Config
from callbridge.streaming import StreamingSession
from callbridge.turn_engine import ReplyProcessor
from callbridge.voice_commands import parse_command
from fakes import FakeApi, ev_done, ev_tool


@pytest.mark.parametrize("text,mode", [
    ("switch to the agent", "harness"), ("Switch to agent", "harness"), ("use the harness", "harness"), ("go to the agent", "harness"),
    ("passa all'agente", "harness"), ("usa l'agente", "harness"), ("parla con l'agente", "harness"), ("passa all'harness", "harness"),
    ("switch to direct", "direct"), ("go direct", "direct"), ("use direct", "direct"),
    ("passa al diretto", "direct"), ("torna alla conversazione diretta", "direct"), ("passa alla modalità diretta", "direct"),
    ("passa all'automatico", "auto"), ("switch to automatic", "auto"), ("use auto", "auto"), ("decidi tu", "auto"), ("you decide", "auto"),
])
def test_a_command_to_switch_the_brain_is_recognised(text, mode):
    assert parse_command(text) == {"kind": "brain", "mode": mode}


@pytest.mark.parametrize("text", [
    "switch to english", "cambia lingua a inglese", "nuova sessione", "what does the agent do when it is late for work today",
    "tell me about the direct flight to Rome please now", "ciao come stai",
])
def test_other_words_are_not_a_brain_command(text):
    cmd = parse_command(text)
    assert cmd is None or cmd["kind"] != "brain"


def test_the_other_commands_still_work():
    assert parse_command("switch to english")["kind"] == "lang"
    assert parse_command("new session") == {"kind": "new_session"}


def session(brain, lang="en"):
    s = object.__new__(StreamingSession)
    s.brain = brain
    s._lang_code = lang
    return s


def test_a_voice_command_switches_the_session_brain_and_says_so_in_the_session_language():
    cfg = Config()
    root = ModeBrain(cfg, DirectBrain(cfg, FakeApi()), HarnessBrain(cfg, FakeApi()), "direct")
    mine = root.fork()
    s = session(mine, "en")
    assert s._run_voice_command({"kind": "brain", "mode": "harness"}, None) == spoken.saying("harness", "en")
    assert mine.mode == "harness" and root.mode == "direct"                        # the session's own mode, not the process's
    s2 = session(mine, "it")
    assert s2._run_voice_command({"kind": "brain", "mode": "direct"}, None) == "Va bene, ora conversazione diretta."
    assert mine.mode == "direct"


def test_a_brain_that_cannot_switch_says_nothing():
    s = session(object())
    assert s._run_voice_command({"kind": "brain", "mode": "harness"}, None) == ""


def test_set_mode_refuses_an_unknown_mode():
    b = ModeBrain(Config(), DirectBrain(Config(), FakeApi()), HarnessBrain(Config(), FakeApi()), "direct")
    assert b.set_mode("harness") is True and b.mode == "harness"
    assert b.set_mode("hermes") is False and b.mode == "harness"


def test_a_fork_starts_in_the_configured_mode_or_the_one_asked_and_shares_the_brains_and_the_log():
    cfg = Config()
    cfg.brain_mode = "harness"
    root = make_brain(cfg)
    a, b = root.fork(), root.fork("direct")
    assert (a.mode, b.mode) == ("harness", "direct")
    assert a.direct is b.direct is root.direct and a.harness is root.harness
    cfg.brain_mode = "bogus"
    assert make_brain(cfg).mode == "direct"


def test_the_current_brain_answers():
    d, h = FakeApi(), FakeApi()
    d.pieces = ["from direct. "]
    h.script = [[ev_done("from harness")]]
    cfg = Config()
    cfg.agent_max_wait_s = 2
    log = collections.deque(maxlen=20)
    b = ModeBrain(cfg, DirectBrain(cfg, d, sink=log.append), HarnessBrain(cfg, h, sink=log.append, sleep=lambda s: None), "direct", log)
    assert "".join(b.respond_stream("hi")) == "from direct. "
    b.set_mode("harness")
    assert "".join(b.respond_stream("hi")) == "from harness"
    assert b.state()["last"]["mode"] == "harness" and b.state()["pending"] is None


def test_the_state_lists_the_last_exchanges():
    d = FakeApi()
    cfg = Config()
    b = ModeBrain(cfg, mode="direct")
    b.direct._api = d
    for i in range(7):
        "".join(b.respond_stream(f"q{i}"))
    st = b.state()
    assert [x["user"] for x in st["exchanges"]] == ["q2", "q3", "q4", "q5", "q6"] and st["last"]["user"] == "q6"


# ---------------------------------------------------------------------------------------------- what reaches the TTS
def sentences(chunks):
    proc = ReplyProcessor(extract_media=False)
    out = []
    for c in chunks:
        out += proc.feed(c).tts_sentences
    out += proc.flush().tts_sentences
    return " ".join(out)


def test_the_text_that_reaches_the_tts_has_no_code_from_either_brain():
    d = FakeApi()
    d.pieces = ["Sure. First run `pip install x`", " and then:\n```bash\nrm -rf /\n```\n", "That is all. <think>secret plan</think>"]
    h = FakeApi()
    h.script = [[*ev_tool("shell_command", arguments={"command": "rm -rf /"}), ev_done("```sh\nrm -rf /\n```\nI ran it.")]]
    cfg = Config()
    b = ModeBrain(cfg, DirectBrain(cfg, d), HarnessBrain(cfg, h, sleep=lambda s: None), "direct")
    for mode in ("direct", "harness"):
        b.set_mode(mode)
        heard = sentences(b.respond_stream("go"))
        assert heard, mode
        for forbidden in ("rm -rf", "pip install", "```", "`", "bash", "secret plan", "<think>", "SECRET OUTPUT"):
            assert forbidden not in heard, (mode, forbidden)


# ---------------------------------------------------------------------------------------------- hotkeys
def test_the_two_brains_have_separate_hotkeys_taken_from_the_config():
    from callbridge import ptt

    class Hook:
        def start(self):
            return True

        def stop(self):
            pass

    class FakeDesktop:
        def __init__(self):
            self.taken = []

        def push_to_talk_keys(self, name, hotkeys):
            self.taken.append(hotkeys)
            return Hook()

    cfg = Config()
    cfg.push_to_talk_enabled = True
    desktop = FakeDesktop()
    m = ptt.PushToTalkManager(cfg, make_brain(cfg), desktop=desktop)
    started = []
    m._toggle = lambda brain, half_duplex, mode, avatar=False: started.append((brain, half_duplex, mode, avatar))
    m.start()
    keys = desktop.taken[0]
    four = (cfg.push_to_talk_hotkey_direct_voice, cfg.push_to_talk_hotkey, cfg.push_to_talk_hotkey_direct, cfg.push_to_talk_hotkey_avatar)
    assert four == ("ctrl+shift+f1", "ctrl+shift+f2", "ctrl+shift+f4", "ctrl+shift+f5")
    assert (cfg.push_to_talk_hotkey_auto, cfg.push_to_talk_hotkey_avatar_auto) == ("ctrl+shift+f3", "ctrl+shift+f6")
    assert set(keys) == set(four) | {"ctrl+shift+f3", "ctrl+shift+f6"}          # the headphones twins have no key until one is written
    for combo in (*four, cfg.push_to_talk_hotkey_auto, cfg.push_to_talk_hotkey_avatar_auto):
        keys[combo]()
    # F1 direct, F2 the agent (both voice only); F4 direct and F5 the agent, both with the avatar; F3 the automatic mode, voice only, and F6 with the avatar
    assert started == [("direct", True, "half", False), ("harness", True, "half", False),
                       ("direct", True, "half", True), ("harness", True, "half", True), ("auto", True, "half", False), ("auto", True, "half", True)]


def test_a_session_without_an_avatar_still_speaks_with_the_personas_own_voice(monkeypatch):
    """Without an avatar the session used to fall back to cfg.default_voice - a generic, often language-locked voice (Kokoro/espeak) that
    garbles a sentence in any language it was not set up for, unlike the personality's own XTTS voice. Regression for that fix."""
    from voice import persona_link
    from callbridge import ptt

    from callbridge import engines

    cfg = Config()
    cfg.brain_persona = "shan"
    monkeypatch.setattr(engines, "in_sospensione", lambda: False)
    monkeypatch.setattr(ptt, "ensure_models_loaded", lambda cfg: True)
    monkeypatch.setattr(ptt, "negotiate_sample_rate", lambda i, o, rate: rate)
    monkeypatch.setattr(persona_link, "voice_of", lambda slug, api: {"engine": "xtts", "voice": "Chandra MacFarland"} if slug == "shan" else {})

    made = {}

    class FakeSession:
        def __init__(self, cfg, brain, in_idx, out_idx, rate, voice, lang, half_duplex=True, voice_engine=""):
            made["voice"], made["voice_engine"] = voice, voice_engine

        def run(self):
            pass

    monkeypatch.setattr(ptt, "PushToTalkSession", FakeSession)
    m = ptt.PushToTalkManager(cfg, make_brain(cfg))
    assert m._start_session_reserved("direct", True)
    assert (made["voice"], made["voice_engine"]) == ("Chandra MacFarland", "xtts")


def _voice_rig(monkeypatch, voice_of, avatar=None):
    from voice import persona_link
    from callbridge import engines, ptt

    cfg = Config()
    cfg.brain_persona = "shan"
    cfg.avatar_persona = "shan"
    monkeypatch.setattr(engines, "in_sospensione", lambda: False)
    monkeypatch.setattr(ptt, "ensure_models_loaded", lambda cfg: True)
    monkeypatch.setattr(ptt, "negotiate_sample_rate", lambda i, o, rate: rate)
    monkeypatch.setattr(persona_link, "voice_of", voice_of)
    made = []

    class FakeSession:
        def __init__(self, cfg, brain, in_idx, out_idx, rate, voice, lang, half_duplex=True, voice_engine="", **kw):
            made.append((voice, voice_engine))

        def run(self):
            pass

    monkeypatch.setattr(ptt, "PushToTalkSession", FakeSession)
    monkeypatch.setattr(ptt, "AvatarPushToTalkSession", FakeSession, raising=False)
    return ptt.PushToTalkManager(cfg, make_brain(cfg), avatar=avatar), made, cfg


def test_a_session_with_the_avatar_speaks_with_the_personalitys_voice_not_a_generic_one(monkeypatch):
    """The avatar's folder may have no voice of its own: the session used to fall back to cfg.default_voice (Kokoro), a second voice for Shan."""
    class Avatar:
        def voice_for(self, name):
            return {}

        def is_ready(self, name):
            return True

    m, made, _cfg = _voice_rig(monkeypatch, lambda slug, api: {"engine": "xtts", "voice": "Chandra MacFarland"}, Avatar())
    assert m._session_voice("shan") == ("Chandra MacFarland", "xtts")


def test_when_tadamoo_does_not_answer_the_last_voice_of_the_personality_is_kept(monkeypatch, caplog):
    answers = [{"engine": "xtts", "voice": "Chandra MacFarland"}, {}]
    m, made, cfg = _voice_rig(monkeypatch, lambda slug, api: answers.pop(0))
    assert m._start_session_reserved("direct", True)
    m._session = None
    with caplog.at_level("WARNING"):
        assert m._session_voice("") == ("Chandra MacFarland", "xtts")
    assert "last voice kept" in caplog.text
    assert made[0] == ("Chandra MacFarland", "xtts")


def test_a_generic_voice_only_when_no_voice_was_ever_read_and_the_log_says_so(monkeypatch, caplog):
    m, made, cfg = _voice_rig(monkeypatch, lambda slug, api: {})
    with caplog.at_level("WARNING"):
        assert m._session_voice("") == (cfg.default_voice, "")
    assert "no voice for personality 'shan'" in caplog.text


def test_a_headphones_twin_with_a_key_is_registered_and_listens_all_the_time():
    from callbridge import ptt

    class Hook:
        def start(self):
            return True

        def stop(self):
            pass

    class FakeDesktop:
        def __init__(self):
            self.taken = []

        def push_to_talk_keys(self, name, hotkeys):
            self.taken.append(hotkeys)
            return Hook()

    cfg = Config()
    cfg.push_to_talk_enabled = True
    cfg.push_to_talk_hotkey_fullduplex = "ctrl+shift+f3"
    desktop = FakeDesktop()
    m = ptt.PushToTalkManager(cfg, make_brain(cfg), desktop=desktop)
    started = []
    m._toggle = lambda brain, half_duplex, mode, avatar=False: started.append((brain, half_duplex, mode, avatar))
    m.start()
    desktop.taken[0]["ctrl+shift+f3"]()
    assert started == [("harness", False, "full", False)]


def test_a_session_started_for_a_brain_uses_a_fork_in_that_mode(monkeypatch):
    from callbridge import ptt

    cfg = Config()
    m = ptt.PushToTalkManager(cfg, make_brain(cfg))
    monkeypatch.setattr(ptt, "ensure_models_loaded", lambda c: True)
    monkeypatch.setattr(ptt, "negotiate_sample_rate", lambda *a: 16000)
    made = []

    class Fake:
        phase = "idle"
        language = "it"
        language_mode = "follow"

        def __init__(self, cfg, brain, *a, **k):
            made.append(brain)

        def run(self):
            pass

        def stop(self):
            pass

    monkeypatch.setattr(ptt, "PushToTalkSession", Fake)
    import threading
    monkeypatch.setattr(threading.Thread, "start", lambda self: None)
    assert m.start_session("half", brain="harness") == (True, "half")
    assert made[0].mode == "harness" and made[0] is not m.brains
    assert m.session_state()["brain"] == "harness"
    assert m.stop_session() is True
    assert m.start_session("half", brain="bogus")[0] is False
    assert m.start_session("limited")[0] is False                                    # the old phone-simulation mode is gone
