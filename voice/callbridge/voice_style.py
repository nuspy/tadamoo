"""The voice's expression written by the brain into its answer: [[voce: gioia 2, ritmo 1]] (or [[voice: happy 2, pace 1]]).

A tag sets controls of the speech engine for the lines that follow it, until another tag changes them; [[voce: neutro]] puts them all back,
and every answer starts neutral. A control is a word (Italian or English) with an optional number: a number past the control's safe range is
brought back inside it, a word alone takes a moderate dose, a direction word ("veloce", "sussurro") its sign. Unknown words are dropped.
The tags never reach the engine's text nor the screen: `split()` cuts them out, `strip()` removes them from text that is only shown.

Only engines with such controls use the doses (ZONOS3-Mini: the ids of engines/zonos3_controls.json); the others speak the text as it is.
"""
from __future__ import annotations

import re

from .engines import zonos3_voices as zv

TAG = re.compile(r"\[\[\s*(?:voce|voice)\s*:([^\[\]]{0,300})\]\]", re.IGNORECASE)
_OPEN = re.compile(r"\[\[(?![^\]]*\]\])", re.IGNORECASE)
_OPEN_VOICE = re.compile(r"\[\[\s*(?:v(?:o(?:c(?:e)?|i(?:c(?:e)?)?)?)?)?\s*(?::[^\[\]]*)?$", re.IGNORECASE)
_HOLD_MAX = 320                      # a tag is shorter than this: an "[[" with more after it is not one being written
RESET = {"neutro", "neutra", "neutral", "normale", "normal", "reset"}
# word -> (control id, the sign a bare word gives); the control ids are the bundle's
WORDS: dict[str, tuple[str, int]] = {}
for _ids, _sign, _words in (
    ("happy", 1, "gioia felice allegro allegra happy joy"), ("sad", 1, "tristezza triste sad"), ("angry", 1, "rabbia arrabbiato arrabbiata angry"),
    ("calm", 1, "calma calmo serena sereno calm"), ("scared", 1, "paura spaventato spaventata scared fear"),
    ("confused", 1, "confusione confuso confusa confused"), ("valence", 1, "umore positivo positiva valence positive"),
    ("valence", -1, "negativo negativa negative"), ("arousal", 1, "energia eccitato eccitata arousal excited"),
    ("arousal", -1, "pacato pacata quieto"), ("pace", 1, "ritmo veloce svelto pace fast faster"), ("pace", -1, "lento piano slow slower"),
    ("lively", 1, "vivace vivacità lively"), ("lively", -1, "piatto monotono flat"), ("hesitant", 1, "esitante esitazione hesitant"),
    ("hesitant", -1, "fluido sicuro fluent"), ("chatty", 1, "colloquiale chiacchierone chiacchierona chatty"), ("chatty", -1, "letto lettura read"),
    ("emphasis", 1, "enfasi emphasis"), ("projection", 1, "proiezione forte alto loud projection"),
    ("projection", -1, "sussurro sussurrato sussurrata whisper"), ("gender", 1, "genere femminile feminine gender"),
    ("gender", -1, "maschile masculine"), ("age", 1, "età anziano anziana older age"), ("age", -1, "giovane younger"),
    ("pitch", 1, "altezza acuto acuta higher pitch"), ("pitch", -1, "grave lower"), ("range", 1, "intonazione variato varied range"),
    ("range", -1, "monocorde monotone"), ("deep", 1, "profondo profonda deep"), ("bright", 1, "brillante squillante bright"),
    ("husky", 1, "roco roca husky"), ("raspy", 1, "raschiato raschiata graffiato raspy"), ("soft", 1, "morbido morbida dolce soft"),
    ("authority", 1, "autorevole autorità authority"), ("room", 1, "stanza studio room"), ("room", -1, "telefono phone"),
):
    for _w in _words.split():
        WORDS[_w] = (_ids, _sign)
_ITEM = re.compile(r"^\s*([^\W\d_][\w']*)\s*(?:[:=]?\s*([+-]?\d+(?:[.,]\d+)?))?\s*$")


EXPRESSIVE_ENGINES = ("zonos3",)
INSTRUCTIONS = (
    "Your voice can carry feeling. Before a sentence you may write a voice tag such as [[voce: gioia 2, ritmo 1]]: it is never read aloud, "
    "it holds for the sentences that follow it until the next tag, and [[voce: neutro]] goes back to your normal voice; every answer starts "
    "neutral. Use tags sparingly and only when the feeling is real (good news, sympathy, a joke, something urgent, a calm explanation): most "
    "answers need none, and a tag on every sentence sounds false. Put a tag at the start of a sentence, never inside a word or a number.\n"
    "Mood: gioia, tristezza, rabbia, calma, paura, confusione (0 to 4; tristezza up to 6); umore -4 to 4 (negative to positive); "
    "energia -4 to 4 (calm to excited).\n"
    "Way of speaking: ritmo -2 to 2 (slower to faster); vivace -8 to 8; esitante -8 to 8; colloquiale -4 to 4 (read to chatty); "
    "enfasi 0 to 6; sussurro (a whisper) or forte (loud).\n"
    "The voice itself, only for a character or a role you are asked to play, never in normal talk: genere -2 to 2 (masculine to feminine), "
    "età -2 to 2, altezza -2 to 2, intonazione -2 to 2 (monotone to varied), profondo, brillante, roco, raschiato, morbido, autorevole "
    "(0 to 4), stanza -2 to 4 (phone to studio).\n"
    "A word alone takes a moderate dose; a number past a range is brought back inside it.")


def instructions(cfg) -> str:
    """What the brain is told about voice tags, when the voice that speaks has the controls (ZONOS3-Mini); "" otherwise."""
    engines = {(getattr(cfg, "tts_engine", "") or "").strip().lower(), (getattr(cfg, "avatar_voice_engine", "") or "").strip().lower()}
    return INSTRUCTIONS if engines & set(EXPRESSIVE_ENGINES) else ""


def _bare(control: str) -> float:
    """The dose of a word without a number: half of the safe side it points to."""
    lo, hi = zv.CONTROLS[control]["safe"]
    return round(max(abs(lo), abs(hi)) / 2, 2) or 1.0


def apply(style: dict, body: str) -> dict:
    """`style` with the tag's `body` ("gioia 2, ritmo -1") applied; a reset word clears it first."""
    out = dict(style)
    for item in re.split(r"[,;]", body or ""):
        m = _ITEM.match(item)
        if not m:
            continue
        word = m.group(1).lower()
        if word in RESET:
            out.clear()
            continue
        if word not in WORDS:
            continue
        control, sign = WORDS[word]
        lo, hi = zv.CONTROLS[control]["safe"]
        dose = float(m.group(2).replace(",", ".")) * (sign if sign < 0 and not m.group(2).startswith(("-", "+")) else 1) if m.group(2) \
            else sign * _bare(control)
        dose = min(max(dose, float(lo)), float(hi))
        if dose:
            out[control] = round(dose, 2)
        else:
            out.pop(control, None)
    return out


def split(text: str, style: dict) -> tuple[list[tuple[str, dict]], dict]:
    """[(piece, the style it is spoken with)] and the style after the text: the tags cut the text, each changes the style that follows it."""
    pieces: list[tuple[str, dict]] = []
    pos = 0
    for m in TAG.finditer(text):
        if m.start() > pos:
            pieces.append((text[pos:m.start()], style))
        style = apply(style, m.group(1))
        pos = m.end()
    if pos < len(text):
        pieces.append((text[pos:], style))
    return pieces, style


def hold(text: str) -> tuple[str, str]:
    """(what can go on now, a tag still open at the end that the next chunk may close)."""
    m = _OPEN.search(text)
    if m is None or len(text) - m.start() > _HOLD_MAX:
        return text, ""
    return text[:m.start()], text[m.start():]


def drop_open(text: str) -> str:
    """The answer's last text without a voice tag left open at its end (the brain stopped in the middle of one)."""
    return _OPEN_VOICE.sub("", text or "")


def strip(text: str) -> str:
    """The text without its voice tags (for the screen)."""
    return re.sub(r"[ \t]{2,}", " ", TAG.sub("", text or ""))


def send(tts, line) -> None:
    """Tells the TTS client the style `line` is spoken with (neutral for a plain string), when the client takes styles."""
    fn = getattr(tts, "set_style", None)
    if callable(fn):
        fn(dict(getattr(line, "style", None) or {}))


class Styled(str):
    """A line for the speech engine that carries the style it is spoken with (`style`, a dict of control doses)."""

    style: dict

    def __new__(cls, text: str, style: dict):
        obj = super().__new__(cls, text)
        obj.style = dict(style)
        return obj
