"""The settings of each speech engine (engines/speech_params.json): what can be set, its range and default. Read by the voice service (callbridge) and, loaded
from this file, by the server that writes voice.json; standard library only. A value outside its range is brought into it, an unknown one is dropped,
so a damaged file gives the defaults."""
from __future__ import annotations

import json
import os

_HERE = os.path.dirname(os.path.abspath(__file__))
_cache: dict | None = None


def _load() -> dict:
    global _cache
    if _cache is None:
        with open(os.path.join(_HERE, "speech_params.json"), encoding="utf-8") as f:
            _cache = json.load(f)
    return _cache


def engines() -> tuple:
    return tuple(_load()["engines"])


def specs(engine: str) -> list:
    """The settings of an engine: the ones every engine has (reading the text in parts), then its own."""
    d = _load()
    return list(d["common"]) + list(d["engines"].get(engine, []))


def defaults(engine: str) -> dict:
    return {s["id"]: s["default"] for s in specs(engine)}


def _one(spec: dict, value):
    kind = spec["kind"]
    if kind == "bool":
        if isinstance(value, bool):
            return value
        raise ValueError("true or false")
    if kind == "text":
        if isinstance(value, str) and len(value) <= int(spec.get("max", 200)):
            return value.strip()
        raise ValueError(f"text of at most {spec.get('max', 200)} characters")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("a number")
    lo, hi = spec["min"], spec["max"]
    if not lo <= value <= hi:
        raise ValueError(f"{lo} to {hi}")
    return int(round(value)) if kind == "int" else round(float(value), 4)


def clean(engine: str, values, strict: bool = False) -> dict:
    """The valid part of `values` (id -> value) for the engine. Strict: the first bad id raises ValueError("id: what is wanted"); not strict: it is dropped."""
    out: dict = {}
    if not isinstance(values, dict):
        if strict:
            raise ValueError("values: an object")
        return out
    by_id = {s["id"]: s for s in specs(engine)}
    for k, v in values.items():
        s = by_id.get(k)
        if s is None:
            if strict:
                raise ValueError(f"{k}: not a setting of {engine}")
            continue
        try:
            out[k] = _one(s, v)
        except ValueError as e:
            if strict:
                raise ValueError(f"{k}: {e}") from None
    return out


def effective(saved, engine: str, override=None) -> dict:
    """Every setting of the engine: its default, the saved value, the value a caller gives for one request."""
    out = defaults(engine)
    if isinstance(saved, dict):
        out.update(clean(engine, saved.get(engine) if isinstance(saved.get(engine), dict) else {}))
    if override:
        out.update(clean(engine, override))
    return out


def changed(engine: str, values: dict) -> dict:
    """What differs from the defaults: what is sent to an engine, which keeps its own default for the rest."""
    base = defaults(engine)
    return {k: v for k, v in values.items() if k in base and v != base[k]}


def clean_all(saved) -> dict:
    """voice.json's `speech`: engine -> the values that differ from the defaults, nothing else."""
    out: dict = {}
    if not isinstance(saved, dict):
        return out
    for engine in engines():
        part = changed(engine, clean(engine, saved.get(engine)))
        if part:
            out[engine] = part
    return out
