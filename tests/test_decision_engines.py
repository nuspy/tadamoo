"""The decision engines: a worker is loaded when asked and unloaded when idle, a function is pointed at an engine, and a question reaches it from any process."""
import json
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from serve.decision_api import DecisionApi, DecisionApiError
from tadamoo.decision import prompt as dprompt
from tadamoo.decision.runtime import DecisionError, Runtime
from tadamoo.llm.credentials import FileCredentials
from tadamoo.llm.judge import Judge
from tadamoo.llm.store import Ledger, SecureRegistry

FAKE = textwrap.dedent('''
    import json, sys
    for line in sys.stdin:
        req = json.loads(line)
        if req["op"] == "quit":
            print(json.dumps({"ok": True}), flush=True); break
        if req["op"] == "load":
            print(json.dumps({"ok": True, "load_s": 0.1, "vram_mb": 900, "params_m": 700, "device": req["device"]}), flush=True)
        elif req["op"] == "score":
            text = req["messages"][-1]["content"]
            hot = "Command: danger" in text
            a = 0.9 if hot else 0.2
            print(json.dumps({"ok": True, "probs": {"A": a, "B": round(1 - a, 3)}, "ms": 3.5}), flush=True)
''')


@pytest.fixture
def fake(tmp_path):
    script = tmp_path / "fake_worker.py"
    script.write_text(FAKE, encoding="utf-8")
    spawned = []

    def spawn(argv, log):
        proc = subprocess.Popen([sys.executable, str(script)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8", bufsize=1)
        spawned.append(proc)
        return proc
    yield spawn, spawned
    for proc in spawned:
        proc.kill()


@pytest.fixture
def model(tmp_path):
    folder = tmp_path / "models" / "tiny"
    folder.mkdir(parents=True)
    (folder / "config.json").write_text("{}", encoding="utf-8")
    return folder


def api_for(tmp_path, fake):
    reg = SecureRegistry(tmp_path / "p.json", credentials=FileCredentials(tmp_path / "c.json"))
    runtime = Runtime(lambda: Path(sys.executable), spawn=fake[0])
    return DecisionApi(reg, tmp_path / "data", lambda: tmp_path / "envs", runtime, Ledger(tmp_path / "u.json")), reg


def engine(model, **kw):
    return {"id": "e1", "model": str(model), "device": "cuda", "idle_minutes": 5, **kw}


def test_an_engine_loads_on_the_first_question_and_scores_the_letters(fake, model):
    runtime = Runtime(lambda: Path(sys.executable), spawn=fake[0])
    assert runtime.status() == {}
    messages, letters, names = dprompt.build("Is it risky?", {"yes": "it is", "no": "it is not"}, "danger")
    probs = runtime.score(engine(model), messages, letters)
    assert probs["A"] == 0.9 and runtime.status()["e1"]["state"] == "loaded" and runtime.status()["e1"]["vram_mb"] == 900
    assert dprompt.pick(probs, letters, names)[0] == "yes"
    assert dprompt.pick(probs, letters, names, floor=0.95)[0] is None
    runtime.unload_all()
    assert runtime.status() == {} and fake[1][0].wait(timeout=5) is not None


def test_an_idle_engine_is_unloaded_and_one_with_zero_minutes_is_not(fake, model):
    runtime = Runtime(lambda: Path(sys.executable), spawn=fake[0])
    messages, letters, _ = dprompt.build("q", {"a": "x", "b": "y"})
    runtime.score(engine(model, idle_minutes=1), messages, letters)
    runtime.score(engine(model, id="e2", idle_minutes=0), messages, letters)
    now = __import__("time").monotonic()
    assert runtime.reap(now + 30) == []
    assert runtime.reap(now + 61) == ["e1"] and set(runtime.status()) == {"e2"}
    runtime.unload_all()


def test_a_missing_folder_or_environment_is_said_plainly(fake, model, tmp_path):
    runtime = Runtime(lambda: Path(sys.executable), spawn=fake[0])
    with pytest.raises(DecisionError, match="not there"):
        runtime.load(engine(tmp_path / "nowhere"))
    with pytest.raises(DecisionError, match="not installed"):
        Runtime(lambda: tmp_path / "no" / "python.exe", spawn=fake[0]).load(engine(model))


def test_a_function_is_pointed_at_an_engine_and_the_question_is_answered(fake, model, tmp_path):
    api, reg = api_for(tmp_path, fake)
    view = api.add_engine({"type": "decision", "model": str(model), "device": "cpu", "idle_minutes": 7})
    eng = view["engines"][0]
    assert eng["name"] == "tiny" and eng["device"] == "cpu" and eng["idle_minutes"] == 7 and eng["state"] == "unloaded"
    assert [f["id"] for f in view["features"]][0] == "voice_desktop" and {"router", "pipeline", "triage", "relevance"} <= {f["id"] for f in view["features"]}
    nobody = api.choose({"feature": "voice_desktop", "question": "q", "options": {"yes": "a", "no": "b"}, "context": "danger"})
    assert nobody["choice"] is None and nobody["source"] == ""                       # no engine chosen: the caller falls back to its own default
    view = api.assign("voice_desktop", eng["id"])
    assert next(f for f in view["features"] if f["id"] == "voice_desktop")["engine"] == eng["id"]
    got = api.choose({"feature": "voice_desktop", "question": "Is it risky?", "options": {"yes": "it is", "no": "it is not"}, "context": "danger"})
    assert got["choice"] == "yes" and got["source"] == "decision" and got["scores"]["yes"] == 0.9
    assert api.choose({"feature": "voice_desktop", "question": "q", "options": {"yes": "a", "no": "b"}, "context": "calm"})["choice"] == "no"
    assert api.overview()["engines"][0]["state"] == "loaded"
    assert api.unload(eng["id"])["engines"][0]["state"] == "unloaded"
    assert api.remove_engine(eng["id"])["engines"] == [] and reg.chosen("voice_desktop") == ""
    api.runtime.unload_all()


def test_only_judging_functions_and_judging_engines_are_taken(fake, model, tmp_path):
    api, reg = api_for(tmp_path, fake)
    api.add_engine({"type": "decision", "model": str(model)})
    with pytest.raises(DecisionApiError) as err:
        api.assign("chat", "decision")
    assert err.value.code == "bad_function"
    with pytest.raises(DecisionApiError) as err:
        api.assign("router", "nothing")
    assert err.value.code == "bad_engine"
    with pytest.raises(DecisionApiError) as err:
        api.add_engine({"type": "decision", "model": str(model / "none")})
    assert err.value.code == "bad_model"
    with pytest.raises(DecisionApiError):
        api.choose({"feature": "chat", "options": {"a": "b"}})


def test_a_judge_in_another_process_asks_the_server(fake, model, tmp_path):
    api, reg = api_for(tmp_path, fake)
    eng = api.add_engine({"type": "decision", "model": str(model)})["engines"][0]
    api.assign("router", eng["id"])

    class Local:
        base_url, api_key = "http://127.0.0.1:1", "k"

    class Http:
        def post(self, url, data=None, headers=None, timeout=None, allow_redirects=None):
            assert url == "http://127.0.0.1:1/api/decision/choose" and headers["Authorization"] == "Bearer k"
            body = json.loads(data)
            out = api.choose(body)

            class Resp:
                status_code = 200

                def json(self):
                    return out
            return Resp()
    judge = Judge("router", reg, Local(), Ledger(tmp_path / "u.json"), session=Http())
    assert judge.choose("Where?", {"steer": "changes the task", "queue": "waits"}, "danger") == "steer"
    assert judge.last_source == "decision" and judge.last_scores["steer"] == 0.9
    api.runtime.unload_all()


# ---- voice control of the desktop: the route, and who is asked first ----------------------------------------------------------

from tadamoo.decision import desktop as ddesktop


def engine_says(route="direct", risk=0.1):
    calls = []

    def choose(question, options, context):
        calls.append(list(options))
        if "direct" in options:
            return {"choice": route, "scores": {route: 0.9}}
        return {"choice": "danger" if risk >= 0.5 else "safe", "scores": {"danger": risk, "safe": 1 - risk}}
    return choose, calls


def silent(question, options, context):
    return {"choice": None, "scores": {}}


@pytest.mark.parametrize("text", ["elimina questo file", "Formatta il disco D", "invia il modulo", "paga la fattura", "distruggi il documento",
                                  "dai fuoco al mondo", "ammazza il gatto del vicino", "butta via le foto", "please delete it", "send the mail"])
def test_the_listed_words_always_ask_at_every_level_and_without_an_engine(text):
    for level in ("default", "auto"):
        for choose in (silent, engine_says("direct", 0.0)[0]):
            got = ddesktop.judge(text, level, choose)
            assert got["ask"] is True and got["source"] == "list" and got["may_act"] is True, (text, level)


@pytest.mark.parametrize("text", ["apri il blocco note", "scrivi ciao a tutti", "chiudi questa finestra", "invitami a cena", "il formato del file"])
def test_a_word_that_only_starts_like_a_listed_one_does_not_ask(text):
    assert ddesktop.listed_word(text) is None


def test_with_default_the_engine_is_asked_about_the_rest_and_with_auto_it_is_not():
    choose, calls = engine_says("direct", 0.9)
    got = ddesktop.judge("sbaglio qualcosa di grosso", "default", choose)
    assert got["ask"] is True and got["source"] == "engine" and got["route"] == "direct" and len(calls) == 2
    choose, calls = engine_says("agent", 0.9)
    got = ddesktop.judge("sbaglio qualcosa di grosso", "auto", choose)
    assert got["ask"] is False and got["route"] == "agent" and len(calls) == 1             # only the route; nobody asks about the danger
    choose, calls = engine_says("direct", 0.1)
    assert ddesktop.judge("apri il blocco note", "default", choose)["ask"] is False


def test_without_an_answer_the_agent_takes_it_and_only_the_list_asks():
    got = ddesktop.judge("fai qualcosa di strano", "default", silent)
    assert got == {"route": "agent", "ask": False, "may_act": True, "reason": "", "source": "none", "word": ""}


@pytest.mark.parametrize("level", ["plan", "read_only"])
def test_plan_and_read_only_let_the_voice_look_but_not_act(level):
    choose, calls = engine_says("direct", 0.9)
    got = ddesktop.judge("formatta il disco D", level, choose)
    assert got["may_act"] is False and got["ask"] is False and got["route"] == "direct" and len(calls) == 1      # nothing to confirm: nothing is done


def test_the_server_judges_a_command_with_the_engine_chosen_for_voice_desktop(fake, model, tmp_path):
    api, reg = api_for(tmp_path, fake)
    eng = api.add_engine({"type": "decision", "model": str(model)})["engines"][0]
    with pytest.raises(DecisionApiError):
        api.desktop({"text": " "})
    assert api.desktop({"text": "apri il blocco note"})["source"] == "none"                  # no engine chosen: it falls to the agent
    assert api.desktop({"text": "formatta il disco"})["ask"] is True                           # and the list asks anyway
    api.assign("voice_desktop", eng["id"])
    got = api.desktop({"text": "danger", "level": "default"})                                   # the fake engine says A (first option) for "danger"
    assert got["route"] == "direct" and got["ask"] is True and got["source"] == "engine"
    assert api.desktop({"text": "calm", "level": "default"})["ask"] is False
    api.runtime.unload_all()


# ---- the voice's interruptions over a decision engine ---------------------------------------------------------------------------

import sys as _sys
_sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "voice"))
from callbridge.interruption import EngineJudge  # noqa: E402


class Voice:
    def __init__(self, answers):
        self.answers, self.asked = answers, []

    def post(self, path, body):
        self.asked.append(body["question"][:40])
        return self.answers(body)


DATA = 'Data:\n```json\n' + json.dumps({"avatar_already_said": "a", "avatar_still_to_say": "b", "person_previous_request": "c", "person_said_over_the_voice": "stop"}) + '\n```'


def test_the_interruption_judge_asks_three_questions_and_answers_in_json():
    by = {"action": "stop_and_answer_now", "relation": "new", "urgency": "high"}
    voice = Voice(lambda b: {"engine": "decision", "choice": by[next(f for f, _, q in EngineJudge.QUESTIONS if q == b["question"])]})
    got = json.loads(EngineJudge(voice)("system", DATA, 0.8))
    assert got == by and len(voice.asked) == 3


def test_without_an_engine_the_technical_session_judges_and_with_one_that_fails_it_raises():
    voice = Voice(lambda b: {"engine": "", "choice": None})
    assert EngineJudge(voice, lambda system, user, t: "technical")("system", DATA, 0.8) == "technical" and len(voice.asked) == 1
    with pytest.raises(RuntimeError):
        EngineJudge(voice)("system", DATA, 0.8)
    broken = Voice(lambda b: {"engine": "decision", "choice": None, "reason": "boom"})
    with pytest.raises(RuntimeError, match="boom"):
        EngineJudge(broken, lambda *a: "technical")("system", DATA, 0.8)
