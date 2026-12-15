"""The voice samples of the sample-based cloning engines (XTTS v2, Qwen3-TTS): a sample uploaded as a file, replaced by a new one for the same
voice, listed with its transcript and removed. No engine, model or GPU is used."""
import io
import json
import struct
import wave

import pytest

from voice import service

TOKEN = "t0ken-for-tests"
AUTH = {"Authorization": "Bearer " + TOKEN}


def _wav(seconds: float = 1.0, rate: int = 16000, level: int = 3000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(struct.pack("<h", level) * int(rate * seconds))
    return buf.getvalue()


@pytest.fixture
def env(tmp_path):
    models = tmp_path / "models"
    settings = tmp_path / "voice.json"
    settings.write_text(json.dumps({"models_dir": str(models)}), encoding="utf-8")
    app, _state = service.build_app(settings, TOKEN)

    class Env:
        client = app.test_client()
        voices = models / "tts" / "voices"

        def upload(self, name, data, **fields):
            form = {"file": (io.BytesIO(data), "x.wav"), **({"name": name} if name is not None else {}), **fields}
            return self.client.post("/voices/clone/upload", data=form, headers=AUTH, content_type="multipart/form-data")

        def listing(self):
            return self.client.get("/voices/cloned", headers=AUTH).get_json()["voices"]

        def delete(self, name):
            return self.client.post("/voices/cloned/delete", json={"name": name}, headers=AUTH)

    return Env()


def test_a_sample_is_kept_under_its_name_with_the_type_it_really_is(env):
    r = env.upload("Ada", _wav())
    data = r.get_json()
    assert r.status_code == 200 and data["name"] == "Ada" and data["replaced"] is False
    assert (env.voices / "Ada.wav").is_file()
    row = env.listing()[0]
    assert (row["name"], row["format"], row["transcript"]) == ("Ada", "wav", False)


def test_a_new_sample_for_the_same_name_replaces_the_old_one_and_its_transcript(env):
    env.upload("Ada", _wav(1.0), transcript="the old words")
    assert (env.voices / "Ada.txt").read_text(encoding="utf-8").strip() == "the old words"
    r = env.upload("Ada", b"fLaC" + b"\0" * 64)
    assert r.get_json()["replaced"] is True
    assert sorted(p.name for p in env.voices.iterdir()) == ["Ada.flac"]          # the wav and the stale transcript are gone
    env.upload("Ada", _wav(2.0), transcript="the new words")
    assert sorted(p.name for p in env.voices.iterdir()) == ["Ada.txt", "Ada.wav"]
    assert env.listing()[0]["transcript"] is True


def test_what_is_not_a_voice_sample_is_refused_and_nothing_is_written(env):
    assert env.upload("Ada", b"not audio at all").status_code == 400
    assert env.upload("../x", _wav()).status_code == 400
    assert env.upload("", _wav()).status_code == 400
    assert env.upload(None, _wav()).status_code == 400
    assert env.upload("Ada", _wav(), transcript="x" * 2001).status_code == 400
    assert not env.voices.exists() or list(env.voices.iterdir()) == []


def test_a_sample_over_the_limit_is_refused(env, monkeypatch):
    from voice import speech_routes
    monkeypatch.setattr(speech_routes, "SAMPLE_MAX", 100)
    assert env.upload("Ada", _wav(1.0)).status_code == 413


def test_a_voice_is_removed_with_its_transcript_and_an_unknown_one_is_a_404(env):
    env.upload("Ada", _wav(), transcript="words")
    env.upload("Bea", _wav())
    r = env.delete("Ada")
    assert r.status_code == 200 and [v["name"] for v in r.get_json()["voices"]] == ["Bea"]
    assert sorted(p.name for p in env.voices.iterdir()) == ["Bea.wav"]
    assert env.delete("Ada").status_code == 404
    assert env.delete("../Bea").status_code == 404


def test_the_routes_are_behind_the_services_token(env):
    assert env.client.post("/voices/clone/upload").status_code == 401
    assert env.client.post("/voices/cloned/delete", json={"name": "x"}).status_code == 401
