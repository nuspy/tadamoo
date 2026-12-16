"""What differs from the Voice for a phone call: the brain and its effort, the personality, the voice, full or half duplex, speaking over the call, the language,
and how long a call may wait for the goodbye of the other side. Stored in voice.json as `calls`; every part that is not there is the Voice's own, so a call
starts as the avatar does and each choice is made only where a call must differ.

    "calls": {"brain": {"mode": "direct|harness", "effort": "none..max", "tools": ["calendar"]}, "persona": "@chat|@default|<slug>", "default_persona": {"name": "...", "engine": "...", "voice": "..."}, "speak_first": "agent|callee", "voice": {"engine": "...", "name": "..."}, "duplex": "full|half",
              "interruptions": {the fields of Settings > Voice > Speaking over the avatar}, "language": {the fields of the language settings},
              "closing_seconds": 3..60, "listen": "local|cloud"}
    "cloud_speech": {"tts": "<id of a provider of Models > Providers>", "stt": "<id>"}      # the cloud voice and recognizer any session may use

The voice service reads it through voice/settings_bridge.py as `call_overrides` (the Config's own field names, only for what was chosen)."""
from __future__ import annotations

import re

from serve import voice_settings as vs
from serve.voice_settings import VoiceSettingsError

CALL_DUPLEX = ("", "full", "half")
SPEAK_FIRST = ("agent", "callee")
CALL_TOOLS = ("calendar",)          # the read-only tools the direct brain of a call may use besides talking (voice/callbridge/call_tools.py)
CLOSING_SECONDS = (3, 60)
CLOSING_DEFAULT = 10
_ENGINE_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")
LISTEN = ("", "local", "cloud")
_PROVIDER_ID_RE = re.compile(r"^[A-Za-z0-9_-]{0,64}$")
_KEYS = ("brain", "persona", "default_persona", "speak_first", "voice", "duplex", "interruptions", "language", "closing_seconds", "listen", "cloud")
_SLUG_RE = re.compile(r"^(@chat|@default|[a-z0-9][a-z0-9-]{0,60})$")        # the personality of calls: the voice chat's, the default of calls, or the slug of one


def _stored() -> dict:
    stored = vs._read().get("calls")
    return stored if isinstance(stored, dict) else {}


def _merged(stored_part, defaults: dict, clean) -> tuple[bool, dict]:
    """(same as the Voice's, the values in force): a block that was not chosen for calls is the Voice's own."""
    if not isinstance(stored_part, dict):
        return True, defaults
    mine = clean(stored_part)
    return False, {**defaults, **mine}


def _clean_interruptions(part: dict) -> dict:
    out = {}
    for key in vs.INTERRUPTIONS_DEFAULT:
        if key in part:
            try:
                out.update(vs.check_interruptions({key: part[key]}))
            except VoiceSettingsError:
                pass
    return out


def _clean_language(part: dict) -> dict:
    out = {}
    for key in vs.LANGUAGE_DEFAULT:
        if key in part:
            try:
                out.update(vs.check_language({key: part[key]}))
            except VoiceSettingsError:
                pass
    return out


def speech_providers() -> list[dict]:
    """The providers of the cloud speech kinds from Models > Providers, without their keys: what a call can be given to speak and listen with."""
    try:
        from tadamoo.llm.store import SecureRegistry
        found = SecureRegistry().load().get("providers", [])
    except Exception:  # noqa: BLE001 - no registry: no cloud
        return []
    out = []
    for p in found:
        kind = str(p.get("type") or "")
        if kind.endswith(("_tts", "_stt")):
            out.append({"id": p.get("id"), "name": p.get("name") or kind, "role": kind.rsplit("_", 1)[1], "ready": bool((p.get("api_key") or "").strip())})
    return out


def _default_persona(value) -> dict:
    d = value if isinstance(value, dict) else {}
    name, engine, voice = d.get("name"), d.get("engine"), d.get("voice")
    return {"name": name if isinstance(name, str) and len(name) <= 60 else "",
            "engine": engine if isinstance(engine, str) and _ENGINE_RE.match(engine) else "",
            "voice": voice if vs._voice_name_ok(voice) else ""}


def _tools(value) -> list:
    """The tools of a stored list that calls know, once each, in the order of CALL_TOOLS."""
    return [t for t in CALL_TOOLS if isinstance(value, list) and t in value]


def calls() -> dict:
    """The choices for calls, with the values the voice service uses: a missing or bad value is the Voice's own."""
    stored = _stored()
    brain = stored.get("brain") if isinstance(stored.get("brain"), dict) else {}
    voice = stored.get("voice") if isinstance(stored.get("voice"), dict) else {}
    same_i, interruptions = _merged(stored.get("interruptions"), vs.interruptions(), _clean_interruptions)
    same_l, language = _merged(stored.get("language"), vs.language(), _clean_language)
    seconds = stored.get("closing_seconds")
    return {"brain": {"mode": brain.get("mode") if brain.get("mode") in vs.BRAIN_MODES else "",
                      "effort": brain.get("effort") if brain.get("effort") in vs.BRAIN_EFFORTS else "",
                      "tools": _tools(brain.get("tools"))},
            "voice": {"engine": voice.get("engine") if isinstance(voice.get("engine"), str) and _ENGINE_RE.match(voice["engine"]) else "",
                      "name": voice.get("name") if vs._voice_name_ok(voice.get("name")) else ""},
            "persona": stored["persona"] if isinstance(stored.get("persona"), str) and _SLUG_RE.match(stored["persona"]) else "@chat",
            "default_persona": _default_persona(stored.get("default_persona")),
            "speak_first": "callee" if stored.get("speak_first") == "callee" else "agent",
            "duplex": stored.get("duplex") if stored.get("duplex") in CALL_DUPLEX else "",
            "interruptions": {"same": same_i, **interruptions},
            "language": {"same": same_l, **language},
            "closing_seconds": seconds if vs._whole_in(seconds, *CLOSING_SECONDS) else CLOSING_DEFAULT,
            "listen": stored.get("listen") if stored.get("listen") in LISTEN else "",
            "cloud": cloud(), "providers": speech_providers()}


def cloud() -> dict:
    """The cloud providers chosen for speaking and listening (their ids; empty for none)."""
    stored = vs._read().get("cloud_speech")
    stored = stored if isinstance(stored, dict) else {}
    return {role: stored[role] if isinstance(stored.get(role), str) and _PROVIDER_ID_RE.match(stored[role]) else "" for role in ("tts", "stt")}


def check_calls(req) -> dict:
    """The parts of a request to change, checked. A part that is None goes back to the Voice's own; an object changes the fields it names."""
    if not isinstance(req, dict):
        raise VoiceSettingsError("body", "Send a JSON object.", "Manda un oggetto JSON.")
    for key in req:
        if key not in _KEYS:
            raise VoiceSettingsError("field", f"Unknown field: {key}.", f"Campo sconosciuto: {key}.")
    out: dict = {}
    if "brain" in req:
        part = req["brain"]
        if part is not None:
            if not isinstance(part, dict) or set(part) - {"mode", "effort", "tools"}:
                raise VoiceSettingsError("brain", "The brain of a call has a mode, an effort and tools.", "Il cervello di una chiamata ha una modalità, uno sforzo e degli strumenti.")
            if "tools" in part and not (isinstance(part["tools"], list) and all(t in CALL_TOOLS for t in part["tools"])):
                raise VoiceSettingsError("tools", "The tools are a list with any of: " + ", ".join(CALL_TOOLS) + ".", "Gli strumenti sono un elenco con alcuni tra: " + ", ".join(CALL_TOOLS) + ".")
            if "mode" in part and part["mode"] != "" and part["mode"] not in vs.BRAIN_MODES:
                raise VoiceSettingsError("mode", "The mode is direct or harness, or empty for the Voice's own.", "La modalità è direct o harness, oppure vuota per quella della Voce.")
            if "effort" in part and part["effort"] not in vs.BRAIN_EFFORTS:
                raise VoiceSettingsError("effort", "effort is empty or one of " + ", ".join(vs.BRAIN_EFFORTS[1:]) + ".",
                                         "effort è vuoto oppure uno tra " + ", ".join(vs.BRAIN_EFFORTS[1:]) + ".")
        out["brain"] = part
    if "voice" in req:
        part = req["voice"]
        if part is not None:
            if not isinstance(part, dict) or set(part) - {"engine", "name"}:
                raise VoiceSettingsError("voice", "The voice of a call has an engine and a name.", "La voce di una chiamata ha un motore e un nome.")
            engine, name = part.get("engine", ""), part.get("name", "")
            if not (engine == "" or (isinstance(engine, str) and _ENGINE_RE.match(engine))):
                raise VoiceSettingsError("engine", "The engine is a short id of lower case letters, digits, dashes or underscores, or empty.",
                                         "Il motore è un id breve di minuscole, cifre, trattini o trattini bassi, oppure vuoto.")
            if not (name == "" or vs._voice_name_ok(name)):
                raise VoiceSettingsError("name", f"The voice is a name of up to {vs.LANGUAGE_VOICE_MAX} letters, digits, spaces, dots, dashes or underscores, or empty.",
                                         f"La voce è un nome fino a {vs.LANGUAGE_VOICE_MAX} tra lettere, cifre, spazi, punti, trattini o trattini bassi, oppure vuoto.")
        out["voice"] = part
    if "persona" in req:
        if not (isinstance(req["persona"], str) and _SLUG_RE.match(req["persona"])):
            raise VoiceSettingsError("persona", "The personality of calls is @chat (the voice chat's), @default (the default one of calls) or the slug of a personality.",
                                     "La personalità delle chiamate è @chat (quella della chat vocale), @default (la predefinita delle chiamate) o lo slug di una personalità.")
        out["persona"] = req["persona"]
    if "default_persona" in req:
        part = req["default_persona"]
        if not isinstance(part, dict) or set(part) - {"name", "engine", "voice"}:
            raise VoiceSettingsError("default_persona", "The default personality has a name, an engine and a voice.", "La personalità predefinita ha un nome, un motore e una voce.")
        name, engine, voice = part.get("name", ""), part.get("engine", ""), part.get("voice", "")
        if not (isinstance(name, str) and len(name) <= 60 and "\n" not in name):
            raise VoiceSettingsError("name", "The name is up to 60 characters on one line.", "Il nome è di al massimo 60 caratteri su una riga.")
        if not (engine == "" or (isinstance(engine, str) and _ENGINE_RE.match(engine))):
            raise VoiceSettingsError("engine", "The engine is a short id of lower case letters, digits, dashes or underscores, or empty.",
                                     "Il motore è un id breve di minuscole, cifre, trattini o trattini bassi, oppure vuoto.")
        if not (voice == "" or vs._voice_name_ok(voice)):
            raise VoiceSettingsError("voice", f"The voice is a name of up to {vs.LANGUAGE_VOICE_MAX} letters, digits, spaces, dots, dashes or underscores, or empty.",
                                     f"La voce è un nome fino a {vs.LANGUAGE_VOICE_MAX} tra lettere, cifre, spazi, punti, trattini o trattini bassi, oppure vuoto.")
        out["default_persona"] = part
    if "speak_first" in req:
        if req["speak_first"] not in SPEAK_FIRST:
            raise VoiceSettingsError("speak_first", "Who speaks first is agent (the assistant greets as soon as the other side answers) or callee (it waits to be spoken to).",
                                     "Chi parla per primo è agent (l'assistente saluta appena l'altro risponde) o callee (aspetta che l'altro parli).")
        out["speak_first"] = req["speak_first"]
    if "duplex" in req:
        if req["duplex"] not in CALL_DUPLEX:
            raise VoiceSettingsError("duplex", "Duplex is full or half, or empty for the Voice's own.", "Il duplex è full o half, oppure vuoto per quello della Voce.")
        out["duplex"] = req["duplex"]
    if "interruptions" in req:
        part = req["interruptions"]
        out["interruptions"] = None if part is None else vs.check_interruptions({k: v for k, v in part.items() if k != "same"} if isinstance(part, dict) else part)
    if "language" in req:
        part = req["language"]
        out["language"] = None if part is None else vs.check_language({k: v for k, v in part.items() if k != "same"} if isinstance(part, dict) else part)
    if "listen" in req:
        if req["listen"] not in LISTEN:
            raise VoiceSettingsError("listen", "Listening is local or cloud, or empty for the Voice's own.", "L'ascolto è local o cloud, oppure vuoto per quello della Voce.")
        out["listen"] = req["listen"]
    if "cloud" in req:
        part = req["cloud"]
        if not isinstance(part, dict) or set(part) - {"tts", "stt"} or any(not (isinstance(v, str) and _PROVIDER_ID_RE.match(v)) for v in part.values()):
            raise VoiceSettingsError("cloud", "Give the id of a provider for tts and stt, or empty.", "Scrivi l'id di un provider per tts e stt, oppure vuoto.")
        out["cloud"] = part
    if "closing_seconds" in req:
        if not vs._whole_in(req["closing_seconds"], *CLOSING_SECONDS):
            raise VoiceSettingsError("closing_seconds", f"The wait for the goodbye is a whole number of seconds from {CLOSING_SECONDS[0]} to {CLOSING_SECONDS[1]}.",
                                     f"L'attesa del saluto è un numero intero di secondi da {CLOSING_SECONDS[0]} a {CLOSING_SECONDS[1]}.")
        out["closing_seconds"] = req["closing_seconds"]
    return out


def set_calls(req) -> dict:
    changes = check_calls(req)
    with vs._lock:
        data = vs._read(strict=True)
        stored = data.get("calls") if isinstance(data.get("calls"), dict) else {}
        current = calls()
        for key, value in changes.items():
            if key in ("interruptions", "language"):
                if value is None:
                    stored.pop(key, None)
                else:
                    base = {k: v for k, v in current[key].items() if k != "same"} if stored.get(key) is None else stored[key]
                    stored[key] = {**base, **value}
            elif key in ("brain", "voice", "default_persona"):
                if value is None:
                    stored.pop(key, None)
                else:
                    stored[key] = {**(stored.get(key) if isinstance(stored.get(key), dict) else {}), **value}
            elif key == "cloud":
                data["cloud_speech"] = {**current["cloud"], **value}
            else:
                stored[key] = value
        data["calls"] = stored
        vs._write(data)
    return calls()


def overrides() -> dict:
    """The Config's own field names for what calls chose, and only that: what the voice service lays over the Voice's settings for a call."""
    now = calls()
    out: dict = {}
    if now["brain"]["mode"]:
        out["brain_mode"] = now["brain"]["mode"]
    if now["brain"]["effort"]:
        out["brain_effort"] = now["brain"]["effort"]
    if now["brain"]["tools"]:
        out["brain_tools"] = tuple(now["brain"]["tools"])
    if not now["interruptions"]["same"]:
        i = now["interruptions"]
        out.update(interruptions_enabled=i["enabled"], interruption_judge_timeout_ms=i["judge_timeout_ms"], interruption_duck_level=i["duck_level"],
                   interruption_resume_offer=i["resume_offer"], duck_min_voice_s=i["duck_min_voice_s"], interrupt_min_voice_s=i["interrupt_min_voice_s"],
                   duck_release_s=i["duck_release_s"], smart_turn_enabled=i["smart_turn"])
    if now["listen"] == "cloud":
        out["stt_cloud"] = True
    if not now["language"]["same"]:
        lang = now["language"]
        out.update(language_follow=lang["follow"], language_enabled=list(lang["enabled"]), language_threshold=lang["threshold"], language_short_s=lang["short_s"],
                   language_voices=dict(lang["voices"]))
    return out
