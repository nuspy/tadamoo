"""The settings of each speech engine: the list in speech_params.json (ranges and defaults), what is kept in voice.json, the text read in parts, and how the
router hands them to an engine. No model, engine process or GPU is used."""
import json
import re
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from callbridge.engines import speech_params as sp, split_text
from callbridge.engines.tts_router import TtsRouter

ENGINES = Path(__file__).resolve().parents[1] / "callbridge" / "engines"


def test_every_setting_has_a_default_inside_its_range_and_a_kind_the_page_can_draw():
    for engine in sp.engines():
        ids = set()
        for s in sp.specs(engine):
            assert s["id"] not in ids, (engine, s["id"])
            ids.add(s["id"])
            assert s["kind"] in ("bool", "int", "float", "text"), s
            assert s["scope"] in ("read", "clone") and s["group"], s
            if s["kind"] in ("int", "float"):
                assert s["min"] <= s["default"] <= s["max"] and s["step"] > 0, (engine, s)
            if s["kind"] == "bool":
                assert isinstance(s["default"], bool)
        assert {"split", "split_chars"} <= ids                                          # every engine can read the text in parts


def test_the_engines_are_the_ones_of_the_catalog():
    from callbridge.engines import catalog
    assert set(sp.engines()) == {s.id for s in catalog.SPECS} - {"cloud"}


def test_a_value_is_brought_to_its_kind_and_a_bad_one_is_dropped_or_refused():
    assert sp.clean("xtts", {"temperature": 0.9, "top_k": 30.0}) == {"temperature": 0.9, "top_k": 30}
    assert sp.clean("xtts", {"temperature": 9, "nope": 1, "top_p": "x", "sound_norm_refs": 1}) == {}
    assert sp.clean("qwen3tts", {"instruct": "  warm  "}) == {"instruct": "warm"}
    assert sp.clean("qwen3tts", {"instruct": "x" * 201}) == {}
    assert sp.clean("xtts", ["x"]) == {}
    for bad in ({"temperature": 9}, {"nope": 1}, {"split": "yes"}, {"top_k": True}):
        with pytest.raises(ValueError):
            sp.clean("xtts", bad, strict=True)


def test_what_is_kept_is_only_what_differs_from_the_defaults():
    d = sp.defaults("dia")
    assert sp.changed("dia", d) == {}
    assert sp.changed("dia", {**d, "temperature": 1.2, "top_k": 45}) == {"temperature": 1.2}
    saved = sp.clean_all({"dia": {"temperature": 1.2, "top_k": 45}, "xtts": {"temperature": 0.75}, "orpheus": {"temperature": 99}, "who": {"a": 1}})
    assert saved == {"dia": {"temperature": 1.2}}
    assert sp.effective(saved, "dia")["temperature"] == 1.2 and sp.effective(saved, "dia")["top_k"] == 45
    assert sp.effective(saved, "dia", {"temperature": 0.9})["temperature"] == 0.9                   # one request's own value wins


def test_the_defaults_are_the_numbers_the_helpers_use_when_they_are_sent_nothing():
    """A helper keeps its own numbers for a setting it is not sent, so the card's default must be that number."""
    for engine, helper in (("orpheus", "orpheus_tts_helper.py"), ("dia", "dia_tts_helper.py"), ("qwen3tts", "qwen3tts_tts_helper.py")):
        text = (ENGINES / helper).read_text(encoding="utf-8")
        for k, v in sp.defaults(engine).items():
            if k in ("split", "split_chars", "instruct", "repetition_penalty") and engine == "qwen3tts" and k != "repetition_penalty":
                continue
            m = re.search(rf'get\("{k}", ([0-9.]+)\)', text)
            if m:
                assert float(m.group(1)) == pytest.approx(v), (engine, k, m.group(1), v)


def test_the_helpers_read_the_settings_they_are_sent():
    for helper in ("xtts", "orpheus", "dia", "qwen3tts"):
        assert 'req.get("params")' in (ENGINES / f"{helper}_tts_helper.py").read_text(encoding="utf-8"), helper
    xtts = (ENGINES / "xtts_tts_helper.py").read_text(encoding="utf-8")
    for k in ("temperature", "top_k", "top_p", "repetition_penalty", "length_penalty", "max_ref_length", "gpt_cond_len", "sound_norm_refs"):
        assert f'"{k}"' in xtts, k


# ---- the text read in parts

def test_a_short_text_is_one_part_and_a_long_one_is_cut_at_the_ends_of_sentences():
    assert split_text.split("Ciao. Come stai?", 200) == ["Ciao. Come stai?"]
    text = "Prima frase di prova. Seconda frase, un po' più lunga. Terza! Quarta frase? Quinta frase finale."
    parts = split_text.split(text, 45)
    assert len(parts) > 1 and all(len(p) <= 45 for p in parts)
    assert " ".join(parts) == text
    assert parts[0].endswith(".") and all(p[-1] in ".!?" for p in parts)


def test_a_sentence_longer_than_the_limit_is_cut_at_commas_then_at_words_and_nothing_is_lost():
    one = "una frase molto lunga, con molte virgole, che non finisce mai " * 4
    parts = split_text.split(one.strip(), 50)
    assert all(len(p) <= 50 for p in parts)
    assert " ".join(parts).split() == one.split()
    word = "x" * 130
    assert split_text.split(word, 50) == ["x" * 50, "x" * 50, "x" * 30]
    assert split_text.split("", 50) == [] and split_text.split("   ", 50) == []


# ---- the router

class _Engine:
    available = True

    def __init__(self):
        self.calls = []

    def synth(self, text, voice, lang, speed, style=None, params=None):
        self.calls.append((text, params))
        return np.ones(2400, dtype=np.float32), 24000


def _router(speech=None):
    r = TtsRouter.__new__(TtsRouter)
    r._cfg = SimpleNamespace(speech_params=speech or {})
    return r


def test_the_router_sends_an_engine_only_what_differs_from_its_defaults_and_never_the_splitting():
    r = _router({"dia": {"temperature": 1.2, "split": True, "split_chars": 80}})
    assert r._to_engine("dia", None) == {"temperature": 1.2}
    assert r._to_engine("dia", {"top_p": 0.5}) == {"temperature": 1.2, "top_p": 0.5}
    assert _router()._to_engine("xtts", None) == {}


def test_a_text_is_read_in_parts_only_when_the_setting_is_on_and_the_audio_is_joined_with_a_pause():
    text = "Prima frase di prova. Seconda frase, un po' più lunga. Terza frase corta."
    eng = _Engine()
    out, rate = _router({"xtts": {"split": True, "split_chars": 60}})._in_parti("xtts", text, None, lambda t, ps: eng.synth(t, "v", "it", 1.0, None, ps))
    assert len(eng.calls) > 1 and rate == 24000
    assert len(out) == 2400 * len(eng.calls) + int(0.15 * 24000) * (len(eng.calls) - 1)
    assert " ".join(c[0] for c in eng.calls) == text
    eng = _Engine()
    _router()._in_parti("xtts", text, None, lambda t, ps: eng.synth(t, "v", "it", 1.0, None, ps))
    assert [c[0] for c in eng.calls] == [text]
    eng = _Engine()                                                                                  # a try of the card turns it on for one request
    _router()._in_parti("xtts", text, {"split": True, "split_chars": 60}, lambda t, ps: eng.synth(t, "v", "it", 1.0, None, ps))
    assert len(eng.calls) > 1


def test_the_service_reads_the_settings_from_voice_json_and_hands_them_to_the_config():
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    try:
        from voice import settings_bridge as sb
    finally:
        sys.path.pop(0)
    saved = {"speech": {"xtts": {"temperature": 0.9, "top_k": 50}, "dia": {"temperature": 99}}}
    assert sb.speech_params.clean_all(saved["speech"]) == {"xtts": {"temperature": 0.9}}
    assert sb.Settings.__dataclass_fields__["speech"].default_factory() == {}
    from callbridge.config import Config
    assert "speech_params" in {f for f in Config.__dataclass_fields__}
    assert json.dumps(sb.__doc__).count("speech") >= 1
