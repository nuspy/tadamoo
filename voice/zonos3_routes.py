"""ZONOS3-Mini's voice studio in the voice service: the voices to choose from, a voice designed with the controls or cloned from a clip, heard
before it is saved, saved under a name, removed.

    GET  /zonos3/studio                      {installed, voices, controls, groups, clone: {embedding, reference}}
    POST /zonos3/design {base, controls, lang?}            a designed voice to hear: {draft}
    POST /zonos3/clone?engine=zonos3|zonos3full&lang=  (multipart "file")      a voice cloned from the clip (the speaker embedding for zonos3, the reference encoder for zonos3full) (at most CLIP_MAX_S of it): {draft, seconds, mode}
    POST /zonos3/preview {voice, text, engine?, lang?, style?}       a line spoken by a voice or a draft: {audio_b64 (WAV), sample_rate, duration_ms}
    POST /zonos3/voices {draft, name}                      the draft becomes the voice `name`: {voice, voices}
    POST /zonos3/voices/delete {name}                      a saved voice removed (refused while a designed voice is built on it): {voices}

Cloning runs the model's own encoders as programs (voice-engines/zonos3/bin), which end when they are done: the small speaker encoder for an
embedding, and in reference mode also the reference encoder with its SSL teacher (about 5.6 GB of VRAM for a few seconds). The voice that
speaks never needs them: its embedding and codes are saved beside it (engines/zonos3_voices.py)."""
from __future__ import annotations

import base64
import os
import shutil
import subprocess
import wave

import numpy as np
from flask import Blueprint, current_app, jsonify, request

from callbridge import models_store
from callbridge.engines import catalog
from callbridge.engines import zonos3_voices as zv

bp = Blueprint("zonos3", __name__)
CLIP_MAX_S = 60.0
CLIP_MIN_S = 3.0
TEXT_MAX = 400
CLONE_TIMEOUT_S = 300.0
MODES = ("embedding", "reference")


def _cfg():
    return current_app.config["CB_CONFIG"]


def _model() -> str:
    return models_store.folder("tts", "zonos3-mini")


def _own() -> str:
    return zv.own_dir(models_store.root())


def _bin(cfg) -> str:
    return os.path.join(catalog.venv_root(cfg), "zonos3", "bin")


def _exe(cfg, name: str) -> str:
    return os.path.join(_bin(cfg), name + (".exe" if os.name == "nt" else ""))


def _ready(cfg) -> dict:
    gguf = os.path.join(_model(), "gguf")
    has = lambda *names: all(os.path.isfile(os.path.join(gguf, n)) for n in names)          # noqa: E731
    return {"embedding": has("spk-encoder.gguf") and os.path.isfile(_exe(cfg, "spk-encoder-cli")),
            "reference": has("spk-encoder.gguf", "zac-encoder.gguf", "ssl-teacher.gguf") and os.path.isfile(_exe(cfg, "zac-encoder-cli"))}


def mode_of(engine: str) -> str:
    """How a voice is cloned by each version: the light one from the speaker embedding, the complete one from the reference encoder."""
    return "reference" if engine == "zonos3full" else "embedding"


def _error(message: str, status: int = 400):
    return jsonify({"status": "error", "message": message}), status


def _lang(value) -> str:
    value = str(value or "").strip().lower()
    return value if 2 <= len(value) <= 8 and value.replace("-", "").replace("_", "").isalpha() else ""


@bp.get("/zonos3/studio")
def studio():
    cfg = _cfg()
    keep = ("id", "group", "type", "poles", "range", "safe", "raw")
    return jsonify({"installed": models_store.is_installed("zonos3-mini"), "voices": catalog.zonos3_voci(),
                    "controls": [{k: c[k] for k in keep if k in c} for c in zv.BUNDLE["controls"]], "groups": zv.BUNDLE["groups"],
                    "clone": _ready(cfg)})


@bp.post("/zonos3/design")
def design():
    body = request.get_json(silent=True) or {}
    base = str(body.get("base") or "").strip()
    try:
        zv.find(base, _model(), _own())
        if base.startswith(zv.DRAFT):
            raise zv.VoiceError("a design starts from a saved voice or one of the model's")
        controls = zv.clamp(body.get("controls") if isinstance(body.get("controls"), dict) else {})
        draft, _stem = zv.new_draft(_own(), {"kind": "design", "base": base, "controls": controls, "lang": _lang(body.get("lang"))})
    except zv.VoiceError as e:
        return _error(str(e))
    return jsonify({"draft": draft, "controls": controls})


def _clip(raw: bytes) -> np.ndarray:
    from callbridge import handy_compat
    import soxr
    audio, rate = handy_compat._decode_audio(raw)
    if rate != zv.RATE:
        audio = soxr.resample(audio, rate, zv.RATE).astype(np.float32)
    audio = audio[: int(CLIP_MAX_S * zv.RATE)]
    peak = float(np.max(np.abs(audio))) if len(audio) else 0.0
    if len(audio) < CLIP_MIN_S * zv.RATE or peak < 1e-3:
        raise zv.VoiceError(f"the clip must hold at least {CLIP_MIN_S:.0f} seconds of voice")
    return audio


def _write_wav(path: str, audio: np.ndarray) -> None:
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(zv.RATE)
        w.writeframes((np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes())


def _run(cfg, args: list) -> None:
    cuda = os.environ.get("CUDA_PATH", "")
    path = [_bin(cfg)] + [os.path.join(cuda, d) for d in (os.path.join("bin", "x64"), "bin") if cuda]
    env = dict(os.environ, PATH=os.pathsep.join(path + [os.environ.get("PATH", "")]))
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg:
        env.setdefault("ZONOS3_FFMPEG", ffmpeg)
    kw = {"creationflags": subprocess.CREATE_NO_WINDOW} if hasattr(subprocess, "CREATE_NO_WINDOW") else {}
    done = subprocess.run(args, capture_output=True, env=env, cwd=_bin(cfg), timeout=CLONE_TIMEOUT_S, **kw)
    if done.returncode != 0:
        tail = (done.stdout + done.stderr).decode("utf-8", "replace").strip().splitlines()[-3:]
        raise RuntimeError(f"{os.path.basename(args[0])} failed: {' | '.join(tail)}")


class CloneError(Exception):
    """The clip cannot be cloned; the message says why and `status` is the HTTP answer the route gives."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


def make_clone(cfg, raw: bytes | None, mode: str, lang: str = "") -> dict:
    """A draft voice cloned from the clip `raw` (what the route and the avatar wizard both use): {draft, seconds, mode}."""
    if mode not in MODES:
        raise CloneError("mode is embedding or reference")
    if not models_store.is_installed("zonos3-mini"):
        raise CloneError("ZONOS3-Mini is not installed: install it from Models > Voice models", 409)
    if not _ready(cfg)[mode]:
        raise CloneError(f"cloning in {mode} mode needs its encoder files and programs (tools/windows/build_zonos3.ps1)", 409)
    if raw is None:
        raise CloneError("send the clip as a multipart file named file")
    try:
        audio = _clip(raw)
    except zv.VoiceError as e:
        raise CloneError(str(e)) from e
    except Exception as e:                                               # noqa: BLE001 (any decoder error: the file is not audio)
        raise CloneError(f"the clip cannot be read (WAV, FLAC or OGG): {e}") from e
    draft, stem = zv.new_draft(_own(), {"kind": "clone", "mode": mode, "lang": _lang(lang)})
    gguf = os.path.join(_model(), "gguf")
    device = "--cpu" if getattr(cfg, "zonos3_device", "cuda") == "cpu" else "--gpu"
    try:
        _write_wav(stem + ".wav", audio)
        _run(cfg, [_exe(cfg, "spk-encoder-cli"), os.path.join(gguf, "spk-encoder.gguf"), "--audio", stem + ".wav", stem + ".embedding.npy", "--cpu"])
        if mode == "reference":
            from callbridge.engines.vram import caricamento
            with caricamento("zonos3:clone"):
                _run(cfg, [_exe(cfg, "zac-encoder-cli"), os.path.join(gguf, "zac-encoder.gguf"), os.path.join(gguf, "ssl-teacher.gguf"),
                           "--audio", stem + ".wav", stem + ".codes.npy", device])
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as e:
        for suffix in (".json", ".wav", ".embedding.npy", ".codes.npy"):
            if os.path.isfile(stem + suffix):
                os.remove(stem + suffix)
        raise CloneError(f"the voice was not cloned: {e}", 500) from e
    return {"draft": draft, "seconds": round(len(audio) / zv.RATE, 1), "mode": mode}


@bp.post("/zonos3/clone")
def clone():
    cfg = _cfg()
    sent = request.files.get("file")
    mode = mode_of(request.args.get("engine") or "zonos3")
    try:
        return jsonify(make_clone(cfg, sent.read() if sent is not None else None, mode, request.args.get("lang")))
    except CloneError as e:
        return _error(str(e), e.status)


@bp.post("/zonos3/preview")
def preview():
    cfg = _cfg()
    body = request.get_json(silent=True) or {}
    text = str(body.get("text") or "").strip()[:TEXT_MAX]
    voice = str(body.get("voice") or "").strip()
    if not text or not voice:
        return _error("send a voice and a text")
    style = zv.clamp(body.get("style") if isinstance(body.get("style"), dict) else {})
    from callbridge import engines, handy_compat
    try:
        zv.find(voice, _model(), _own())
        engine = "zonos3full" if body.get("engine") == "zonos3full" else "zonos3"
        samples, rate = engines._get_tts_engine(cfg).synth(text, voice, _lang(body.get("lang")) or cfg.default_lang, cfg.tts_speed, engine, style)
    except zv.VoiceError as e:
        return _error(str(e))
    except Exception as e:                                               # noqa: BLE001
        body = handy_compat._model_missing(e)
        return (jsonify(body), 409) if body else _error(str(e), 500)
    wav = handy_compat._pcm_f32_to_wav_bytes(samples, rate)
    return jsonify({"audio_b64": base64.b64encode(wav).decode("ascii"), "sample_rate": int(rate), "duration_ms": int(1000 * len(samples) / rate)})


@bp.post("/zonos3/voices")
def save():
    body = request.get_json(silent=True) or {}
    try:
        voice = zv.save(_own(), str(body.get("draft") or ""), str(body.get("name") or ""), _model())
    except zv.VoiceError as e:
        return _error(str(e))
    return jsonify({"voice": {"name": voice["name"], "kind": voice["kind"]}, "voices": catalog.zonos3_voci()})


@bp.post("/zonos3/voices/delete")
def delete():
    body = request.get_json(silent=True) or {}
    name = str(body.get("name") or "").strip()
    try:
        users = zv.users_of(_own(), name)
        if users:
            raise zv.VoiceError(f"{', '.join(users)} {'is' if len(users) == 1 else 'are'} built on {name!r}: remove {'it' if len(users) == 1 else 'them'} first")
        zv.delete(_own(), name)
    except zv.VoiceError as e:
        return _error(str(e))
    return jsonify({"voices": catalog.zonos3_voci()})
