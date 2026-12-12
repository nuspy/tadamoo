"""ZONOS3-Mini's voices, controls and speed, shared by the engine's helper (its own environment: the standard library and numpy) and the voice service.

Voices: the model's default voices (gguf/voices/<language>/<Name>_<lang>[-style]_<F|M>_1.<audio>, each with its reference codes and speaker
embedding beside it) and the person's own, in <models folder>/tts/zonos3-voices:
  - a cloned voice is <name>.json with <name>.embedding.npy and, when cloned in reference mode, <name>.codes.npy, and the clip it came from;
  - a designed voice is <name>.json alone: a base voice and the doses of the controls.
A voice made but not saved yet (to hear it first) lives in that folder's .drafts and is named "draft:<id>". A request carries the voice inline
(its codes or its embedding), so the server never loads an encoder to speak.

Controls: the 25 of the steering bundle's interface (zonos3_controls.json: happy, pace, gender...), one dose each, kept inside the bundle's
range; `directions()` turns them into the server's "<set>.<direction>" doses. Those that move the speaker embedding (who, texture, room) need
embedding mode, so a voice or a line that uses one speaks in embedding mode.
"""
from __future__ import annotations

import base64
import json
import os
import re
import shutil
import uuid

_HERE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(_HERE, "zonos3_controls.json"), encoding="utf-8") as _f:
    BUNDLE = json.load(_f)
CONTROLS = {c["id"]: c for c in BUNDLE["controls"]}
RATE = 44100
OWN = "zonos3-voices"
DRAFTS = ".drafts"
DRAFT = "draft:"
NAME = re.compile(r"^[^\W_][\w .'-]{0,39}$")
AUDIO_EXTS = (".wav", ".mp3", ".ogg", ".flac")
# ISO 639-1 -> the server's language code, where they differ (the model's registries/languages.json)
_SERVER_LANG = {"en": "en_us", "fr": "fr_fr", "pt": "pt_br", "zh": "cmn"}


class VoiceError(ValueError):
    """A voice that does not exist or cannot be used as asked."""


def server_lang(lang: str) -> str:
    code = (lang or "it").strip().lower().replace("-", "_").split("_")[0] or "it"
    return _SERVER_LANG.get(code, code)


def clamp(controls) -> dict:
    """The known controls with a number each, inside the bundle's range; anything else is left out."""
    out = {}
    for key, dose in (controls or {}).items():
        c = CONTROLS.get(str(key))
        if c is None or isinstance(dose, bool):
            continue
        try:
            dose = float(dose)
        except (TypeError, ValueError):
            continue
        lo, hi = c["range"]
        dose = min(max(dose, float(lo)), float(hi))
        if dose:
            out[c["id"]] = round(dose, 3)
    return out


def raw(controls) -> bool:
    """True when a control moves the speaker embedding (only embedding mode takes those)."""
    return any(CONTROLS[k]["raw"] for k in controls if k in CONTROLS)


def directions(controls) -> dict:
    """The server's doses for the interface's controls: a bipolar control takes its "+" or "-" pole by its sign, a unipolar one its "+"."""
    out: dict = {}
    for key, dose in clamp(controls).items():
        pole = CONTROLS[key]["map"].get("+" if dose > 0 else "-")
        if not pole:
            continue
        for direction, unit in pole.items():
            out[direction] = round(out.get(direction, 0.0) + unit * abs(dose), 4)
    return out


# ---- voices

def default_voices(model_dir: str) -> dict:
    """{name: voice} of the model's default voices."""
    out: dict = {}
    root = os.path.join(model_dir or "", "gguf", "voices")
    if not os.path.isdir(root):
        return out
    for folder in sorted(os.listdir(root)):
        path = os.path.join(root, folder)
        if not os.path.isdir(path):
            continue
        for fn in sorted(os.listdir(path)):
            stem, ext = os.path.splitext(fn)
            if ext.lower() not in AUDIO_EXTS:
                continue
            parts = stem.split("_")
            if len(parts) < 3:
                continue
            lang, _, style = parts[1].partition("-")
            out.setdefault(parts[0], {"name": parts[0], "kind": "default", "lang": lang, "style": style, "gender": parts[2].lower(),
                                      "audio": os.path.join(path, fn), "codes": _beside(path, stem, ".codes.npy"),
                                      "embedding": _beside(path, stem, ".embedding.npy"), "controls": {}})
    return out


def _beside(folder: str, stem: str, suffix: str) -> str:
    p = os.path.join(folder, stem + suffix)
    return p if os.path.isfile(p) else ""


def own_dir(models_root: str) -> str:
    return os.path.join(models_root or "", "tts", OWN)


def _read(folder: str, stem: str) -> dict | None:
    try:
        with open(os.path.join(folder, stem + ".json"), encoding="utf-8") as f:
            meta = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(meta, dict):
        return None
    audio = next((os.path.join(folder, stem + e) for e in AUDIO_EXTS if os.path.isfile(os.path.join(folder, stem + e))), "")
    return {"name": str(meta.get("name") or stem), "kind": meta.get("kind") if meta.get("kind") in ("clone", "design") else "clone",
            "lang": str(meta.get("lang") or ""), "base": str(meta.get("base") or ""), "mode": meta.get("mode") or "",
            "controls": clamp(meta.get("controls")), "audio": audio, "codes": _beside(folder, stem, ".codes.npy"),
            "embedding": _beside(folder, stem, ".embedding.npy"), "created": meta.get("created") or ""}


def own_voices(folder: str) -> dict:
    """{name: voice} of the person's saved voices."""
    out: dict = {}
    if not os.path.isdir(folder):
        return out
    for fn in sorted(os.listdir(folder)):
        stem, ext = os.path.splitext(fn)
        if ext == ".json" and not stem.startswith("."):           # .rates.json is the helper's, not a voice
            v = _read(folder, stem)
            if v is not None:
                out[v["name"]] = v
    return out


def find(name: str, model_dir: str, folder: str) -> dict:
    """The voice `name`: a draft, one of the person's (they win over a default voice of the same name) or a default one."""
    name = (name or "").strip()
    if name.startswith(DRAFT):
        draft = name[len(DRAFT):]
        v = _read(os.path.join(folder, DRAFTS), draft) if re.fullmatch(r"[0-9a-f]{32}", draft) else None
        if v is None:
            raise VoiceError(f"the voice draft {draft!r} is gone (make it again)")
        return v
    own = own_voices(folder)
    if name in own:
        return own[name]
    defaults = default_voices(model_dir)
    if name in defaults:
        return defaults[name]
    raise VoiceError(f"ZONOS3-Mini has no voice named {name!r}")


def speaker(voice: dict, model_dir: str, folder: str, depth: int = 0) -> dict:
    """The voice's codes and embedding, a designed voice taking them from its base (whose own doses come first, its own on top)."""
    if voice.get("kind") == "design":
        if depth > 3 or not voice.get("base"):
            raise VoiceError(f"the voice {voice.get('name')!r} has no base voice")
        base = speaker(find(voice["base"], model_dir, folder), model_dir, folder, depth + 1)
        return {**base, "controls": {**base["controls"], **voice["controls"]}}
    return {"codes": voice.get("codes") or "", "embedding": voice.get("embedding") or "", "controls": dict(voice.get("controls") or {}),
            "mode": voice.get("mode") or ""}


def request(text: str, lang: str, spk: dict, style=None, stream: bool = True, rate: float | None = None) -> dict:
    """The /v2/generate body for `text` spoken by `spk` (from `speaker`), with the line's `style` doses on top of the voice's own; `rate`:
    the speaking-rate condition (UTF-8 bytes per second), None leaves it to the model."""
    import numpy as np
    controls = clamp({**spk.get("controls", {}), **(style or {})})
    body = {"text": text, "language": server_lang(lang), "stream": stream}
    embedding_mode = raw(controls) or spk.get("mode") == "embedding" or not spk.get("codes")
    if embedding_mode:
        if not spk.get("embedding"):
            raise VoiceError("this voice has no speaker embedding: clone it again in embedding mode to use those controls")
        with open(spk["embedding"], "rb") as f:                # the server takes the .npy file itself
            body.update(speaker_mode="embedding", speaker_embedding_base64=base64.b64encode(f.read()).decode("ascii"))
    else:
        codes = np.asarray(np.load(spk["codes"]), dtype=np.int64)
        body.update(speaker_mode="reference", speaker_reference_codes=codes.reshape(-1, codes.shape[-1]).tolist())
    if controls:
        body["controls"] = directions(controls)
    if rate:
        body["condition_values"] = {"speaking_rate": round(float(rate), 3)}
    return body


# a few sentences to measure a voice's natural speaking rate in a language (UTF-8 bytes per second of its audio)
CALIBRATION = {
    "it": "Ciao, come stai? Oggi il treno per Milano parte alle sei e un quarto, ma ha dieci minuti di ritardo. Ho controllato anche il "
          "calendario: domani mattina hai la riunione con Marco, poi nel pomeriggio la chiamata con il commercialista.",
    "hu": "Szia, hogy vagy? Ma a milánói vonat negyed hétkor indul, de tíz percet késik. A naptárat is megnéztem: holnap reggel "
          "megbeszélésed van Márkkal, délután pedig hívás a könyvelővel.",
    "en": "Hi, how are you? Today the train to Milan leaves at a quarter past six, but it is ten minutes late. I also checked the "
          "calendar: tomorrow morning you meet Mark, then in the afternoon there is the call with the accountant.",
}


def calibration_text(lang: str) -> str:
    return CALIBRATION.get((lang or "").lower()[:2], CALIBRATION["en"])


# ---- the person's voices, saved and drafted (the voice service's side)

def new_draft(folder: str, meta: dict) -> tuple[str, str]:
    """A fresh draft: (its name "draft:<id>", its folder path stem) with `meta` written; the caller adds the .npy files beside the stem."""
    drafts = os.path.join(folder, DRAFTS)
    os.makedirs(drafts, exist_ok=True)
    draft = uuid.uuid4().hex
    stem = os.path.join(drafts, draft)
    with open(stem + ".json", "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False)
    return DRAFT + draft, stem


def check_name(name: str) -> str:
    name = (name or "").strip()
    if not NAME.match(name) or name.startswith(DRAFT.rstrip(":")) or os.path.basename(name) != name:
        raise VoiceError("a voice name is 1 to 40 letters, digits, spaces, dots, dashes or apostrophes, starting with a letter or a digit")
    return name


def save(folder: str, draft: str, name: str, model_dir: str = "") -> dict:
    """The draft becomes the voice `name` (a voice of that name is replaced); returns it."""
    name = check_name(name)
    if not draft.startswith(DRAFT) or not re.fullmatch(r"[0-9a-f]{32}", draft[len(DRAFT):]):
        raise VoiceError("no such voice draft")
    if name in default_voices(model_dir):
        raise VoiceError(f"{name!r} is the name of one of the model's voices: pick another")
    src = os.path.join(folder, DRAFTS)
    stem = draft[len(DRAFT):]
    if not os.path.isfile(os.path.join(src, stem + ".json")):
        raise VoiceError("the voice draft is gone (make it again)")
    delete(folder, name, missing_ok=True)
    for fn in os.listdir(src):
        if fn.startswith(stem + "."):
            rest = fn[len(stem):]
            shutil.move(os.path.join(src, fn), os.path.join(folder, name + rest))
    path = os.path.join(folder, name + ".json")
    with open(path, encoding="utf-8") as f:
        meta = json.load(f)
    meta["name"] = name
    with open(path, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False)
    return own_voices(folder)[name]


_FILES = (".json", ".codes.npy", ".embedding.npy") + AUDIO_EXTS


def delete(folder: str, name: str, missing_ok: bool = False) -> None:
    name = check_name(name)
    gone = False
    for suffix in _FILES:
        path = os.path.join(folder, name + suffix)
        if os.path.isfile(path):
            os.remove(path)
            gone = True
    if not gone and not missing_ok:
        raise VoiceError(f"no saved voice named {name!r}")


def users_of(folder: str, name: str) -> list:
    """The designed voices built on `name` (deleting it would leave them without a base)."""
    return sorted(v["name"] for v in own_voices(folder).values() if v["kind"] == "design" and v["base"] == name)


# ---- speed: WSOLA on the stream, the pitch kept

class Stretch:
    """Plays audio `speed` times faster (above 1: shorter) without moving the pitch, a chunk at a time: overlap-add of Hann frames, each taken
    where it best continues the previous one (WSOLA). Speed 1 passes the audio through untouched."""

    def __init__(self, rate: int, speed: float, frame_ms: float = 30.0) -> None:
        import numpy as np
        self.np = np
        self.speed = float(speed)
        self.n = max(64, int(rate * frame_ms / 1000) // 2 * 2)
        self.hs = self.n // 2
        self.ha = self.hs * self.speed
        self.tol = self.hs // 2
        self.win = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(self.n) / self.n)).astype(np.float32)
        self.buf = np.zeros(self.tol, dtype=np.float32)       # the tolerance's lead-in, so the first frame can move left too
        self.pos = float(self.tol)                            # where the next frame is nominally taken, in buf
        self.prev = None                                      # where the previous frame was taken, in buf
        self.acc = np.zeros(self.n, dtype=np.float32)

    def feed(self, x):
        np = self.np
        x = np.asarray(x, dtype=np.float32).reshape(-1)
        if self.speed == 1.0:
            return x
        self.buf = np.concatenate([self.buf, x])
        out = []
        while int(self.pos) + self.tol + self.n <= len(self.buf):
            out.append(self._step())
        self._trim()
        return np.concatenate(out) if out else np.zeros(0, dtype=np.float32)

    def flush(self):
        np = self.np
        if self.speed == 1.0:
            return np.zeros(0, dtype=np.float32)
        end = len(self.buf) - self.hs                         # the last frame still holds audio in its first half
        self.buf = np.concatenate([self.buf, np.zeros(self.n + 2 * self.tol, dtype=np.float32)])
        out = []
        while int(self.pos) < end:
            out.append(self._step())
        out.append(self.acc[:self.hs].copy())
        self.acc[:] = 0
        return np.concatenate(out) if out else np.zeros(0, dtype=np.float32)

    def _step(self):
        np = self.np
        at = int(self.pos)
        if self.prev is not None:
            template = self.buf[self.prev + self.hs:self.prev + self.hs + self.n]
            region = self.buf[at - self.tol:at + self.tol + self.n]
            if len(template) == self.n and len(region) == self.n + 2 * self.tol and np.any(template):
                score = np.correlate(region, template, mode="valid")
                at = at - self.tol + int(np.argmax(score))
        frame = self.buf[at:at + self.n]
        if len(frame) < self.n:
            frame = np.pad(frame, (0, self.n - len(frame)))
        self.acc += frame * self.win
        out = self.acc[:self.hs].copy()
        self.acc = np.concatenate([self.acc[self.hs:], np.zeros(self.hs, dtype=np.float32)])
        self.prev = at
        self.pos += self.ha
        return out

    def _trim(self):
        keep = int(min(self.pos - self.tol, self.prev + self.hs if self.prev is not None else self.pos)) - 1
        if keep > 0:
            self.buf = self.buf[keep:]
            self.pos -= keep
            if self.prev is not None:
                self.prev -= keep
