"""ZONOS3-Mini in the voice service, without its server: the voices (the model's own, the person's, drafts and designed ones), the request a
line becomes (the voice inline, the controls as the bundle's doses), the speed applied with the pitch kept, the voice tags the brain writes
and the way they reach the engine, the settings in voice.json and the engine in the catalog."""
import json
import os

import numpy as np
import pytest

from callbridge import voice_style
from callbridge.config import Config
from callbridge.engines import catalog
from callbridge.engines import zonos3_voices as zv
from callbridge.turn_engine import ReplyProcessor
from voice import settings_bridge


def _npy(path, arr):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    np.save(path, arr)


@pytest.fixture
def models(tmp_path):
    """A models folder with two of the model's voices (codes and embedding beside each clip)."""
    root = tmp_path / "models"
    for folder, stem in (("Italian", "Ginevra_it_F_1"), ("English", "Jett_en-energetic_M_1")):
        d = root / "tts" / "zonos3-mini" / "gguf" / "voices" / folder
        d.mkdir(parents=True)
        (d / (stem + ".mp3")).write_bytes(b"x")
        _npy(str(d / (stem + ".codes.npy")), np.arange(30, dtype=np.int32).reshape(3, 10))
        _npy(str(d / (stem + ".embedding.npy")), np.ones(192, dtype=np.float32))
    return root


def _dirs(models):
    return str(models / "tts" / "zonos3-mini"), zv.own_dir(str(models))


# ---- controls

def test_the_bundle_has_the_interface_controls_and_says_which_move_the_speaker():
    assert len(zv.CONTROLS) == 25
    assert {c for c in zv.CONTROLS if zv.CONTROLS[c]["raw"]} == {"gender", "age", "pitch", "range", "deep", "bright", "husky", "raspy", "soft",
                                                                  "authority", "room"}
    assert {"happy", "sad", "angry", "calm", "scared", "confused", "pace", "lively", "projection", "emphasis"} <= set(zv.CONTROLS)


def test_controls_are_kept_in_range_and_turned_into_the_servers_doses():
    assert zv.clamp({"sad": 99, "pace": "x", "calm": True, "bogus": 1, "happy": 0}) == {"sad": 8.0}
    assert zv.directions({"happy": 2, "pace": -1, "projection": -1.5, "emphasis": 1}) == {
        "emotions.happy": 2.0, "delivery.tempo": -1.0, "delivery.whisper": 1.5, "emphasis_nv_nodur.emphasis": 4.0, "mood.arousal": 1.0}
    assert zv.directions({"projection": 2}) == {"delivery.loud": 2.0}
    assert zv.raw({"happy": 1}) is False and zv.raw({"happy": 1, "gender": 1}) is True


def test_the_language_is_the_servers_code():
    assert [zv.server_lang(x) for x in ("it", "hu-HU", "en", "pt_BR", "zh", "")] == ["it", "hu", "en_us", "pt_br", "cmn", "it"]


# ---- voices

def test_the_models_voices_are_listed_with_their_language_and_gender(models):
    model, own = _dirs(models)
    v = zv.default_voices(model)
    assert set(v) == {"Ginevra", "Jett"}
    assert (v["Jett"]["lang"], v["Jett"]["style"], v["Jett"]["gender"]) == ("en", "energetic", "m")
    assert v["Ginevra"]["codes"].endswith("Ginevra_it_F_1.codes.npy") and v["Ginevra"]["embedding"]


def test_a_line_carries_its_voice_inline_in_reference_mode_unless_a_control_moves_the_speaker(models):
    model, own = _dirs(models)
    spk = zv.speaker(zv.find("Ginevra", model, own), model, own)
    body = zv.request("Ciao.", "it", spk, {"happy": 2})
    assert body["speaker_mode"] == "reference" and body["speaker_reference_codes"][0] == list(range(10))
    assert body["controls"] == {"emotions.happy": 2.0} and body["language"] == "it" and body["stream"] is True
    body = zv.request("Ciao.", "it", spk, {"gender": 1})
    assert body["speaker_mode"] == "embedding" and "speaker_reference_codes" not in body
    with open(spk["embedding"], "rb") as f:
        import base64
        assert base64.b64decode(body["speaker_embedding_base64"]) == f.read()            # the .npy file itself, as the server wants
    assert "controls" not in zv.request("Ciao.", "it", spk)
    assert zv.request("Ciao.", "it", spk, rate=16.6)["condition_values"] == {"speaking_rate": 16.6}       # the model's own pace
    assert "condition_values" not in zv.request("Ciao.", "it", spk)
    assert {"it", "hu", "en"} <= set(zv.CALIBRATION) and zv.calibration_text("de") == zv.CALIBRATION["en"]


def test_a_draft_is_heard_then_saved_under_a_name_and_a_design_speaks_with_its_bases_voice(models):
    model, own = _dirs(models)
    name, stem = zv.new_draft(own, {"kind": "design", "base": "Ginevra", "controls": {"deep": 2, "happy": 1}})
    v = zv.find(name, model, own)
    assert v["kind"] == "design" and v["controls"] == {"deep": 2.0, "happy": 1.0}
    body = zv.request("Prova.", "it", zv.speaker(v, model, own))
    assert body["speaker_mode"] == "embedding" and body["controls"] == {"texture.deep": 2.0, "emotions.happy": 1.0}
    saved = zv.save(own, name, "Shan profonda", model)
    assert saved["name"] == "Shan profonda" and not os.listdir(os.path.join(own, zv.DRAFTS))
    assert zv.find("Shan profonda", model, own)["base"] == "Ginevra"
    assert zv.users_of(own, "Ginevra") == ["Shan profonda"]
    with pytest.raises(zv.VoiceError):
        zv.find(name, model, own)                                         # the draft became the voice
    with pytest.raises(zv.VoiceError):
        zv.save(own, zv.new_draft(own, {"kind": "clone"})[0], "Ginevra", model)   # a name of the model's own voices
    for bad in ("", "../x", "a/b", "_x", "x" * 41, "draft"):
        with pytest.raises(zv.VoiceError):
            zv.check_name(bad)
    zv.delete(own, "Shan profonda")
    assert "Shan profonda" not in zv.own_voices(own)
    with pytest.raises(zv.VoiceError):
        zv.delete(own, "Shan profonda")


def test_the_helpers_own_files_in_the_voices_folder_are_not_voices(models):
    model, own = _dirs(models)
    os.makedirs(own)
    with open(os.path.join(own, ".rates.json"), "w", encoding="utf-8") as f:
        json.dump({"default|Ginevra|it|1|{}|200": 14.4}, f)
    assert zv.own_voices(own) == {}
    assert ".rates" not in [v["voice"] for v in catalog.zonos3_voci(str(models))]


def test_a_cloned_voice_in_embedding_mode_never_sends_codes(models):
    model, own = _dirs(models)
    name, stem = zv.new_draft(own, {"kind": "clone", "mode": "embedding", "lang": "hu"})
    _npy(stem + ".embedding.npy", np.zeros(192, dtype=np.float32))
    zv.save(own, name, "Anna", model)
    body = zv.request("Szia.", "hu", zv.speaker(zv.find("Anna", model, own), model, own))
    assert body["speaker_mode"] == "embedding" and body["language"] == "hu"
    with pytest.raises(zv.VoiceError):
        zv.find("Nobody", model, own)
    with pytest.raises(zv.VoiceError):
        zv.find("draft:" + "0" * 32, model, own)


def test_the_catalog_lists_the_persons_voices_before_the_models(models):
    voices = catalog.zonos3_voci(str(models))
    assert sorted(v["voice"] for v in voices) == ["Ginevra", "Jett"]
    model, own = _dirs(models)
    zv.save(own, zv.new_draft(own, {"kind": "design", "base": "Jett"})[0], "Narratore", model)
    voices = catalog.zonos3_voci(str(models))
    assert voices[0] == {"voice": "Narratore", "lang": "", "language": "disegnata", "own": True}
    assert {"voice": "Ginevra", "lang": "it", "language": "integrata", "gender": "f", "style": ""} in voices


# ---- speed

@pytest.mark.parametrize("speed", [1.0, 1.1, 0.9, 1.25])
def test_the_speed_shortens_the_audio_by_its_factor_and_keeps_the_pitch(speed):
    rate = zv.RATE
    t = np.arange(rate * 2) / rate
    x = (0.5 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
    s = zv.Stretch(rate, speed)
    y = np.concatenate([s.feed(x[i:i + 777]) for i in range(0, len(x), 777)] + [s.flush()])
    assert abs(len(y) / rate - 2 / speed) < 0.02
    mid = y[2000:-2000]
    crossings = np.sum(np.diff(np.signbit(mid).astype(int)) != 0) / (len(mid) / rate) / 2
    assert abs(crossings - 220) < 2


# ---- the voice tags

def test_a_tag_sets_controls_for_what_follows_and_neutral_clears_them():
    assert voice_style.apply({}, "gioia 2, ritmo -1, lento 1.5, sussurro, ignoto 3, sad 99") == {
        "happy": 2.0, "pace": -1.5, "projection": -1.0, "sad": 6.0}               # past the safe range: brought back
    assert voice_style.apply({"happy": 2}, "neutro, calma") == {"calm": 3.0}
    assert voice_style.apply({"happy": 2}, "gioia 0") == {}
    assert voice_style.strip("A [[voce: gioia 2]] B [[voice: happy]] C") == "A B C"
    assert voice_style.drop_open("fine [[voce: tri") == "fine "


def test_the_answer_is_cut_at_its_tags_and_every_sentence_carries_its_style():
    rp = ReplyProcessor(extract_media=False)
    out, shown = [], ""
    for chunk in ["Ciao! [[vo", "ce: gioia 2]] Che bella ", "notizia, davvero. [[voce: neutro]]Torniamo seri. [[voce: tristez"]:
        r = rp.feed(chunk)
        out += r.tts_sentences
        shown += r.app_text
    r = rp.flush()
    out += r.tts_sentences
    assert [(str(s), s.style) for s in out] == [("Ciao!", {}), ("Che bella notizia, davvero", {"happy": 2.0}), ("Torniamo seri", {})]
    assert "[[" not in shown and "voce" not in shown


def test_media_tags_are_still_taken_out_beside_the_voice_tags():
    rp = ReplyProcessor(extract_media=True)
    r = rp.feed("Guarda [[media:image:/x.png]] qui. [[voce: gioia]] Bello!")
    r2 = rp.flush()
    assert r.media == [("image", "/x.png")]
    assert [(str(s), s.style) for s in r.tts_sentences + r2.tts_sentences][-1] == ("Bello!", {"happy": 2.0})


class _Tts:
    def __init__(self):
        self.sent = []

    def set_style(self, style):
        self.sent.append(("style", style))

    def send_text(self, text):
        self.sent.append(("text", text))


def test_the_style_goes_to_the_tts_client_before_each_line_and_plain_text_is_neutral():
    tts = _Tts()
    voice_style.send(tts, voice_style.Styled("Bene.", {"happy": 2}))
    voice_style.send(tts, "Dimmi.")
    voice_style.send(object(), "a client without styles")                         # nothing to call, nothing breaks
    assert tts.sent == [("style", {"happy": 2}), ("style", {})]


def test_the_native_client_queues_each_line_with_its_style_for_the_engine():
    from callbridge.engines.kokoro_tts import NativeTtsClient
    calls = []

    class Router:
        def load(self):
            pass

        def synth(self, text, voice, lang, speed, engine="", style=None):
            calls.append((text, engine, style))
            return np.zeros(10, dtype=np.float32), 24000

    c = NativeTtsClient(Router(), Config())
    c.configure("Ginevra", "it", 1.0, "zonos3")
    c.set_style({"happy": 2})
    c.send_text("Che bello.")
    c.flush()
    c.set_style({})
    c.send_text("Fine.")
    c.flush()
    jobs = [c._jobs.get_nowait() for _ in range(2)]
    assert [j[-1] for j in jobs] == [{"happy": 2}, {}]


# ---- settings and catalog

def test_voice_json_sets_the_models_rate_and_the_speed_up(tmp_path):
    path = tmp_path / "voice.json"
    path.write_text(json.dumps({"zonos3": {"rate": 1.3, "speed": 1.2}}), encoding="utf-8")
    cfg = Config()
    settings_bridge.apply(cfg, settings_bridge.load(path))
    assert (cfg.zonos3_rate, cfg.zonos3_speed) == (1.3, 1.2)
    for bad in ({"rate": 3, "speed": 9}, {"speed": True, "rate": "1.2"}, "x", None):
        path.write_text(json.dumps({"zonos3": bad}), encoding="utf-8")
        cfg = Config()
        settings_bridge.apply(cfg, settings_bridge.load(path))
        assert (cfg.zonos3_rate, cfg.zonos3_speed) == (1.0, 1.15)


def test_a_new_rate_or_speed_restarts_only_the_zonos3_helpers(tmp_path):
    cfg = Config()
    before = settings_bridge.tts_snapshot(cfg)
    cfg.zonos3_speed = 1.3
    changed, gpu = settings_bridge.tts_changes(before, settings_bridge.tts_snapshot(cfg))
    assert changed == {"zonos3", "zonos3full"} and gpu is False
    cfg = Config()
    before = settings_bridge.tts_snapshot(cfg)
    cfg.zonos3_rate = 1.2
    assert settings_bridge.tts_changes(before, settings_bridge.tts_snapshot(cfg))[0] == {"zonos3", "zonos3full"}


def test_the_engine_is_in_the_catalog_with_its_helper_and_speaks_hungarian():
    s = catalog.spec("zonos3")
    assert (s.venv, s.helper, s.model, s.streaming, s.voices_from) == ("zonos3", "zonos3_tts_helper.py", "zonos3-mini", True, "zonos3")
    assert {"it", "hu", "en"} <= set(s.langs)
    assert s.cfg_env == {"ZONOS3_RATE": "zonos3_rate", "ZONOS3_SPEED": "zonos3_speed"} and s.extra_env == {"ZONOS3_DECODER": "light"}
    assert os.path.isfile(catalog.helper_path(s))
    full = catalog.spec("zonos3full")                                      # the same helper and folder of weights, the full audio decoder and its own model to install
    assert (full.venv, full.helper, full.model, full.voices_from, full.extra_env) == ("zonos3", "zonos3_tts_helper.py", "zonos3-mini-full", "zonos3", {"ZONOS3_DECODER": "full"})
    assert full.cfg_env == s.cfg_env and "zonos3full" in catalog.CLONE_ENGINES


def test_a_helper_started_for_one_request_is_on_demand_and_the_function_restarts_it_as_its_own(tmp_path, monkeypatch):
    """The chat's voice or coding ask for speech without the TTS function loaded: ZONOS3-Mini then runs its decoder on the CPU; loading
    the function ends that helper and the next one is the function's (the decoder on the GPU)."""
    import subprocess
    from callbridge.engines import venv_tts
    launches = []

    class Proc:
        def __init__(self, args, **kw):
            launches.append(kw["env"]["TTS_PLACEMENT"])
            import io
            self.stdin, self.stdout, self.stderr, self.ended = io.BytesIO(), io.BytesIO(bytes(8)), io.BytesIO(), False

        def poll(self):
            return 0 if self.ended else None

        def wait(self, timeout=None):
            self.ended = True
            return 0

        def kill(self):
            self.ended = True

    monkeypatch.setattr(subprocess, "Popen", Proc)
    monkeypatch.setattr(venv_tts.models_store, "require", lambda *_a, **_k: str(tmp_path))
    cfg = Config()
    cfg.tts_venvs_dir = str(tmp_path)
    py = catalog.venv_python(cfg, catalog.spec("zonos3"))
    os.makedirs(os.path.dirname(py))
    open(py, "wb").close()
    eng = venv_tts.VenvTtsEngine(catalog.spec("zonos3"), cfg)
    eng.load()
    eng.pin()                                   # the function takes the engine while the on-demand helper runs
    eng.load()
    eng.close()
    eng.load()
    assert launches == ["demand", "function", "demand"]
    helper = open(catalog.helper_path(catalog.spec("zonos3")), encoding="utf-8").read()
    assert 'os.environ.get("TTS_PLACEMENT") == "demand"' in helper and '"--zac-cpu"' in helper


# ---- the brains are told about the tags only when the voice has them

def test_the_direct_brain_is_told_about_voice_tags_only_when_zonos3_speaks():
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(__file__)))
    from fakes import FakeApi
    from callbridge.brains import DirectBrain
    for engine, told in (("xtts", False), ("zonos3", True)):
        cfg = Config()
        cfg.tts_engine = engine
        api = FakeApi()
        "".join(DirectBrain(cfg, api, sink=lambda _e: None).respond_stream("ciao"))
        system = [c for c in api.calls if c[0] == "CHAT"][-1][1][0]["content"]
        assert ("[[voce: gioia 2, ritmo 1]]" in system) is told
    cfg = Config()
    cfg.avatar_voice_engine = "zonos3"                    # the personality's voice is a ZONOS3-Mini one
    assert voice_style.instructions(cfg) == voice_style.INSTRUCTIONS


def test_the_agent_is_told_once_for_each_conversation():
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(__file__)))
    from fakes import FakeApi, ev_done
    from callbridge.brains import HarnessBrain
    cfg = Config()
    cfg.tts_engine, cfg.agent_max_wait_s = "zonos3", 5.0
    api = FakeApi()
    b = HarnessBrain(cfg, api, sink=lambda _e: None, sleep=lambda s: None, clock=lambda: 0.0)
    for _ in range(2):
        api.script = [[ev_done("Fatto.")]]
        list(b.respond_stream("ciao"))
    b.reset_session()
    api.script = [[ev_done("Fatto.")]]
    list(b.respond_stream("di nuovo"))
    sent = [c[2]["text"] for c in api.calls if c[0] == "POST" and c[1].endswith("/send")]
    assert [s.startswith("[state] voice_expression: ") for s in sent] == [True, False, True]
    assert sent[1] == "ciao" and sent[2].endswith("\ndi nuovo")


def test_the_agents_speakable_reply_keeps_its_voice_tags_for_the_reply_processor():
    from callbridge.spoken import plain_speech
    said = plain_speech("[[voce: gioia 2]] Che **bella** notizia! [[voce: neutro]] Ora torniamo seri.")
    assert said.startswith("[[voce: gioia 2]] Che bella notizia!") and "[[voce: neutro]]" in said and "**" not in said
    rp = ReplyProcessor(extract_media=False)
    out = rp.feed(said).tts_sentences + rp.flush().tts_sentences
    assert [(str(s), s.style) for s in out] == [("Che bella notizia!", {"happy": 2.0}), ("Ora torniamo seri", {})]
