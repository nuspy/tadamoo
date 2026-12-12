"""ZONOS3-Mini's voice studio routes in the voice service: the list of voices and controls, a voice designed or cloned as a draft, heard,
saved under a name and removed. The engine and the encoders are stand-ins; no model, GPU or audio device is used."""
import base64
import io
import json
import struct
import types
import wave

import numpy as np
import pytest

from callbridge import engines
from callbridge.engines import zonos3_voices as zv
from voice import service, zonos3_routes

TOKEN = "t0ken-for-tests"
AUTH = {"Authorization": "Bearer " + TOKEN}


def _wav(seconds: float, rate: int = 16000, level: int = 3000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(struct.pack("<h", level) * int(rate * seconds))
    return buf.getvalue()


class Tts:
    def __init__(self):
        self.asked = []

    def synth(self, text, voice, lang, speed, engine="", style=None):
        self.asked.append((text, voice, lang, engine, style))
        return np.zeros(4410, dtype=np.float32), 44100


@pytest.fixture
def env(tmp_path, monkeypatch):
    settings = tmp_path / "voice.json"
    models = tmp_path / "models"
    gguf = models / "tts" / "zonos3-mini" / "gguf"
    (gguf / "voices" / "Italian").mkdir(parents=True)
    for name in ("backbone-ptq.gguf", "zac-keep2.gguf", "steer.gguf", "spk-encoder.gguf"):
        (gguf / name).write_bytes(b"x")
    (gguf / "voices" / "Italian" / "Ginevra_it_F_1.mp3").write_bytes(b"x")
    np.save(gguf / "voices" / "Italian" / "Ginevra_it_F_1.embedding.npy", np.ones(192, dtype=np.float32))
    np.save(gguf / "voices" / "Italian" / "Ginevra_it_F_1.codes.npy", np.zeros((3, 10), dtype=np.int32))
    settings.write_text(json.dumps({"models_dir": str(models), "venvs_dir": str(tmp_path / "venvs")}), encoding="utf-8")
    bin_dir = tmp_path / "venvs" / "zonos3" / "bin"
    bin_dir.mkdir(parents=True)
    for exe in ("spk-encoder-cli", "zac-encoder-cli"):
        (bin_dir / (exe + ".exe")).write_bytes(b"x")
        (bin_dir / exe).write_bytes(b"x")
    app, _state = service.build_app(settings, TOKEN)
    tts = Tts()
    monkeypatch.setattr(engines, "_get_tts_engine", lambda cfg: tts)
    runs = []

    def run(cfg, args):                         # the encoders: write what they would write
        runs.append([str(a) for a in args])
        out = args[args.index("--audio") + 2]
        np.save(out, np.ones(192, dtype=np.float32) if out.endswith(".embedding.npy") else np.zeros((5, 10), dtype=np.int32))
    monkeypatch.setattr(zonos3_routes, "_run", run)
    return types.SimpleNamespace(client=app.test_client(), models=models, gguf=gguf, tts=tts, runs=runs)


def _post(env, path, body):
    return env.client.post(path, data=json.dumps(body), headers=AUTH, content_type="application/json")


def test_the_studio_lists_the_voices_the_controls_and_what_cloning_can_use(env):
    r = env.client.get("/zonos3/studio", headers=AUTH)
    data = r.get_json()
    assert r.status_code == 200 and data["installed"] is True
    assert [v["voice"] for v in data["voices"]] == ["Ginevra"]
    assert len(data["controls"]) == 25 and "mood" in data["groups"]
    assert data["clone"] == {"embedding": True, "reference": False, "mode": "embedding"}              # no reference encoder files
    assert data["decoders"] == {"light": True, "full": False}
    assert env.client.get("/zonos3/studio").status_code == 401                                           # behind the service's token


def test_a_design_is_heard_saved_and_removed(env):
    r = _post(env, "/zonos3/design", {"base": "Ginevra", "controls": {"deep": 2, "happy": 99, "bogus": 1}})
    draft = r.get_json()["draft"]
    assert r.status_code == 200 and draft.startswith("draft:") and r.get_json()["controls"] == {"deep": 2.0, "happy": 6.0}
    r = _post(env, "/zonos3/preview", {"voice": draft, "text": "Ciao, sono Shan.", "lang": "it", "style": {"sad": 1}})
    assert r.status_code == 200 and base64.b64decode(r.get_json()["audio_b64"])[:4] == b"RIFF"
    assert env.tts.asked == [("Ciao, sono Shan.", draft, "it", "zonos3", {"sad": 1.0})]
    r = _post(env, "/zonos3/voices", {"draft": draft, "name": "Shan profonda"})
    assert r.status_code == 200 and {"voice": "Shan profonda", "lang": "", "language": "disegnata", "own": True} in r.get_json()["voices"]
    assert _post(env, "/zonos3/voices/delete", {"name": "Shan profonda"}).status_code == 200
    assert _post(env, "/zonos3/voices/delete", {"name": "Shan profonda"}).status_code == 400


def test_a_base_used_by_a_design_cannot_be_removed(env):
    base = _post(env, "/zonos3/design", {"base": "Ginevra"}).get_json()["draft"]
    _post(env, "/zonos3/voices", {"draft": base, "name": "Base"})
    on_top = _post(env, "/zonos3/design", {"base": "Base", "controls": {"pace": 1}}).get_json()["draft"]
    _post(env, "/zonos3/voices", {"draft": on_top, "name": "Sopra"})
    r = _post(env, "/zonos3/voices/delete", {"name": "Base"})
    assert r.status_code == 400 and "Sopra" in r.get_json()["message"]


def test_bad_designs_and_previews_are_refused(env):
    assert _post(env, "/zonos3/design", {"base": "Nessuno"}).status_code == 400
    assert _post(env, "/zonos3/preview", {"voice": "Ginevra"}).status_code == 400
    assert _post(env, "/zonos3/preview", {"voice": "Nessuno", "text": "x"}).status_code == 400
    assert _post(env, "/zonos3/voices", {"draft": "draft:" + "0" * 32, "name": "X"}).status_code == 400
    assert _post(env, "/zonos3/voices", {"draft": "nope", "name": "X"}).status_code == 400


def test_a_clip_is_cloned_by_the_encoders_into_a_draft_that_speaks_without_them(env):
    r = env.client.post("/zonos3/clone?lang=hu", data={"file": (io.BytesIO(_wav(5.0)), "a.wav")}, headers=AUTH, content_type="multipart/form-data")
    data = r.get_json()
    assert r.status_code == 200 and data["mode"] == "embedding" and data["seconds"] == 5.0
    assert len(env.runs) == 1 and env.runs[0][0].endswith(("spk-encoder-cli.exe", "spk-encoder-cli")) and "--cpu" in env.runs[0]
    own = zv.own_dir(str(env.models))
    v = zv.find(data["draft"], str(env.models / "tts" / "zonos3-mini"), own)
    assert v["kind"] == "clone" and v["lang"] == "hu" and v["embedding"] and v["audio"].endswith(".wav") and not v["codes"]
    with wave.open(v["audio"]) as w:
        assert w.getframerate() == zv.RATE and w.getnchannels() == 1


def test_reference_cloning_needs_its_encoder_files_and_a_short_or_silent_clip_is_refused(env):
    r = env.client.post("/zonos3/clone?mode=reference", data={"file": (io.BytesIO(_wav(5.0)), "a.wav")}, headers=AUTH,
                        content_type="multipart/form-data")
    assert r.status_code == 409
    for name in ("zac-encoder.gguf", "ssl-teacher.gguf"):
        (env.gguf / name).write_bytes(b"x")
    r = env.client.post("/zonos3/clone?mode=reference", data={"file": (io.BytesIO(_wav(5.0)), "a.wav")}, headers=AUTH,
                        content_type="multipart/form-data")
    assert r.status_code == 200 and [x[0].rsplit("\\", 1)[-1].rsplit("/", 1)[-1] for x in env.runs][-1].startswith("zac-encoder-cli")
    for clip in (_wav(1.0), _wav(5.0, level=0), b"not audio"):
        r = env.client.post("/zonos3/clone", data={"file": (io.BytesIO(clip), "a.wav")}, headers=AUTH, content_type="multipart/form-data")
        assert r.status_code == 400
    assert env.client.post("/zonos3/clone?mode=x", data={"file": (io.BytesIO(_wav(5.0)), "a.wav")}, headers=AUTH,
                           content_type="multipart/form-data").status_code == 400
