"""The one place where the inference settings of a component are worked out.

A profile (an inference preset of `presets.json`, serve/profiles.py) is complete: every setting a component can have is in it, and a setting with
no value (`None`) is left to the model or the provider. A component (a conversation, a plan, a skill, a council session, a RAG archive) keeps only
a reference to a profile and its own differences from it:

    {"profile": "<id>", "overrides": {"temperature": 0.2, "top_k": None}}

A conversation that carries a plan out follows the plan instead (`{"plan": "<id>", "overrides": {...}}`): the profile and differences of the plan, then its own.

A key missing from the overrides is taken from the profile; a key whose value is `None` is set to "no value", which removes what the profile gives.
The settings in force are read from the profile at every call, so a change of the profile reaches every component that follows it.

`resolve` gives them: the program's own values, the profile, then the differences. A profile that is gone gives way to Machine Default, which is
never deleted (deleting it puts back the program's own values); the differences stay.
"""
from __future__ import annotations

import re
from typing import Any, Callable, Dict, Optional

from serve import profiles
from tadamoo import function_levels

BUILTIN: Dict[str, Any] = {**{key: None for key in profiles.INFERENCE_KEYS}, "policy": "compact", "threshold": 80, "max_turns": -1, **function_levels.defaults()}


NUMBER_KEYS = ("threshold", "temperature", "top_p", "top_k", "min_p", "repetition_penalty", "presence_penalty", "frequency_penalty", "penalty_last_n", "seed",
               "reasoning_budget_tokens", "max_tokens", "retries", "end_turn_bias", "max_turns", "max_answer_tokens", "auto_continue", "words_per_token",
               "abstract_keep", "code_keep", "billion_port")


def canon(settings: Any) -> Dict[str, Any]:
    """Settings in the one form that is compared and kept: an empty text is no value (`None`), a number typed in the panel is a number, a list of stop
    strings is a list. The panel keeps its fields as typed, so the same value comes as "0.7" and as 0.7."""
    out: Dict[str, Any] = {}
    for key, value in (settings if isinstance(settings, dict) else {}).items():
        if key not in profiles.INFERENCE_KEYS:
            continue
        if isinstance(value, str) and not value.strip():
            value = None
        elif key in NUMBER_KEYS and isinstance(value, str) and re.fullmatch(r"\s*-?\d+(\.\d+)?\s*", value):
            value = float(value) if "." in value else int(value)
        elif key == "stop":
            lines = value if isinstance(value, list) else str(value or "").splitlines()
            value = [s.rstrip("\r") for s in lines if isinstance(s, str) and s.strip("\r\n")] or None
        out[key] = value
    return out


def panel_view(settings: Dict[str, Any]) -> Dict[str, Any]:
    """The settings as the settings panel reads them: only the ones that have a value. The thinking level of each function is not among them: it has its own part of the API."""
    return {key: value for key, value in settings.items() if value is not None and not key.startswith(function_levels.PREFIX)}


def complete(settings: Any) -> Dict[str, Any]:
    """A profile's settings with every setting present: the program's own values fill what a profile saved earlier does not have."""
    merged = {**BUILTIN, **(settings if isinstance(settings, dict) else {})}
    return {key: (BUILTIN[key] if value is None and BUILTIN.get(key) is not None and not key.startswith(function_levels.PREFIX) else value) for key, value in merged.items()}


def check_overrides(overrides: Any) -> Dict[str, Any]:
    """The differences of a component, checked as the panel's settings are. A value must be typed (a number, not its text), and "no value" is `None`,
    never an empty text; ValueError says what is wrong."""
    if not isinstance(overrides, dict):
        raise ValueError("overrides: an object of settings")
    for key, value in overrides.items():
        if key not in profiles.INFERENCE_KEYS:
            raise ValueError(f"{key}: not an inference setting")
        if value == "" or value == []:
            raise ValueError(f"{key}: no value is null, not an empty text")
    from serve import inference
    inference.normalize({k: v for k, v in overrides.items() if v is not None})          # each value checked as the panel checks it
    return dict(overrides)


def difference(settings: Dict[str, Any], base: Dict[str, Any]) -> Dict[str, Any]:
    """What `settings` changes against the complete `base`: the keys that differ, with `None` where `settings` has no value and `base` has one."""
    base, settings = complete(canon(base)), canon(settings)
    for key, value in BUILTIN.items():                     # emptied, these are the program's own value: that is what a conversation runs with
        if value is not None and settings.get(key) is None and not key.startswith(function_levels.PREFIX):
            settings[key] = value
    return {key: settings.get(key) for key in profiles.INFERENCE_KEYS
            if (not key.startswith(function_levels.PREFIX) or key in settings) and settings.get(key) != base.get(key)}   # a function the panel does not carry is left as it is


#: Where the server finds a plan's own reference: plan id -> {"profile", "overrides"}, or None when it has none. A conversation that carries a plan out
#: keeps `{"plan": id, "overrides": {...}}`: the plan's settings are read again at every call, and its own differences are on top of them.
PLAN_SOURCE: Optional[Callable[[str], Optional[Dict[str, Any]]]] = None


def following(ref: Any) -> Dict[str, Any]:
    """What a reference follows (its profile, or its plan), without its differences."""
    ref = ref if isinstance(ref, dict) else {}
    head = {k: ref[k] for k in ("profile", "plan") if ref.get(k)}
    return head if head else {"profile": profiles.MACHINE_ID}


def reference(settings: Any, profile: Optional[str] = profiles.MACHINE_ID, plan: Optional[str] = None) -> Dict[str, Any]:
    """The reference of a component that has `settings` (the panel's, whole) and follows `profile` (or a plan): what the settings change in them."""
    head = {"plan": plan} if plan else {"profile": profile or profiles.MACHINE_ID}
    return {**head, "overrides": difference(settings, resolve(head)["settings"])}


def with_override(ref: Any, key: str, value: Any) -> Dict[str, Any]:
    """The reference with one setting set to `value` (`None` is no value); when what it follows already gives that value the key is simply not a difference."""
    head = following(ref)
    overrides = {k: v for k, v in ((ref or {}).get("overrides") or {}).items() if k != key}
    given = canon({key: value}).get(key)
    if given != resolve(head)["settings"].get(key):
        overrides[key] = given
    return {**head, "overrides": overrides}


def _preset(ident: Optional[str]) -> tuple[Optional[str], Optional[dict]]:
    """The preset with this id, else Machine Default; (name, preset), with None where there is none."""
    data = profiles._read()
    for wanted in (ident, profiles.MACHINE_ID):
        found = profiles.inference_by_id(data, wanted) if wanted else None
        if found:
            return found
    return None, None


def resolve(ref: Any = None) -> Dict[str, Any]:
    """The settings in force for a component that keeps `ref` ({"profile", "overrides"}, or None for one that follows Machine Default):

        {"settings": every setting, "profile_id", "profile_name", "profile_version", "overrides", "missing_profile"}

    `missing_profile` is true when the reference names a profile that no longer exists (Machine Default, or the program's own values, is used)."""
    ref = ref if isinstance(ref, dict) else {}
    parent: Dict[str, Any] = {}
    if ref.get("plan") and PLAN_SOURCE is not None:
        try:
            parent = PLAN_SOURCE(str(ref["plan"])) or {}
        except Exception:
            parent = {}
    ident = ref.get("profile") or parent.get("profile") or None
    overrides = ref.get("overrides") if isinstance(ref.get("overrides"), dict) else {}
    name, preset = _preset(ident)
    settings = complete(canon((preset or {}).get("settings")))
    settings.update(canon(parent.get("overrides")))
    settings.update(canon(overrides))
    return {"settings": settings, "profile_id": (preset or {}).get("id"), "profile_name": name, "profile_version": (preset or {}).get("version"),
            "overrides": dict(overrides), "missing_profile": bool(ident) and (preset or {}).get("id") != ident}


# a job of the server with no conversation behind it takes the thinking level of each function from Machine Default
function_levels.machine = lambda: resolve({})["settings"]
