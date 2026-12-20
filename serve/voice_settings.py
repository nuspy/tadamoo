"""Settings > Voice: where the voice models are kept, which model each service uses and where it is loaded.

`voice.json` in the user data folder holds only what the person chose:
    {"models_dir": "<absolute path>", "services": {"<service>": {"selected": "<model id>", "device": "auto|cpu|cuda:N", "memory": "vram|ram",
                                                                  "enabled": true|false, "load": "at_load|on_request"}},
     "brain": {"mode": "direct|harness", "persona": "<slug>", "workspace": "<folder>",
               "base_url": "http://127.0.0.1:<port>", "hotkeys": true|false, "effort": ""|none..max, "turn_pause_s": 0.8..5, "tts_first_s": 1..10,
               "tts_piece_max_s": 5..60},
     "meetings": {"speak": true|false, "camera": true|false, "proactive": true|false, "consent_mode": "window|explicit", "consent_window_s": 20..300, "on_behalf_of": "<name>",
                  "display_name": "<name>", "virtual_mic": "<part of a device name>", "wake_phrase": "<phrase>", "autojoin": true|false, "allow_programs_join": true|false,
                  "copilot_replies": 1..6, "copilot_audio_reply": true|false, "copilot_hide_from_capture": true|false},
     "telephony": {"transport": "off|auto|gsm|android", "outgoing_approval": "manual|auto", "call_intro": "ai|ai_behalf|name|none", "ai_name": "<name>",
                   "incoming_auto_answer": true|false, "on_behalf_of": "<name>", "premium_prefixes": ["+39 89", "0900"],
                   "auto_contacts_only": true|false, "phone_calls": true|false,
                   "android_control": "auto|adb|app", "adb_address": "<host[:port]>", "answer_after_rings": 1..10,
                   "bluetooth_radio": "|auto|<VID:PID>", "bluetooth_phone": "<AA:BB:CC:DD:EE:FF>"},
     "interruptions": {"enabled": true|false, "judge_timeout_ms": 200..5000, "duck_level": 0..0.9, "resume_offer": true|false},
     "language": {"follow": true|false, "enabled": ["it", "en"], "threshold": 0.5..0.99, "short_s": 0.5..5, "voices": {"fr": "<voice of the selected engine>"}},
     "dictation": {"enabled": true|false, "hotkey": "alt+space"},
     "stt_clients": {"web": "cohere|whisper", "android": "cohere|whisper|system", "ios": "cohere|whisper|system"},
     "custom_words": ["Shan", "TaDaMoo"],
     "wake": {"action": "off|voice|avatar", "phrase": "Hey Shan", "owner_only": true|false,
              "generic": true|false, "sensitivity": 0.05..0.95, "idle_s": 5..600, "duplex": "full|half"}}
A missing value has a default: the folder is `voice/` inside the first models folder of Basalt (else `voice-models/` in the data folder), a
service uses the default model of serve/voice_catalog.py, on the GPU the service picks (`auto`) in VRAM, or on the CPU in RAM for the
services that run there. Changing the folder moves nothing: a model is looked for where the folder is now. The file is replaced whole."""
from __future__ import annotations

import json
import logging
import os
import re
import tempfile
import threading
import time
from pathlib import Path

from serve import models, userdata, voice_catalog

FILE = "voice.json"
MEMORY = ("vram", "ram")
_DEVICE_RE = re.compile(r"^(auto|cpu|cuda:[0-9]{1,2})$")
CPU_SERVICES = ("diarization", "vad", "wake")  # these run on the CPU unless the person says otherwise
_lock = threading.Lock()
log = logging.getLogger("serve.voice_settings")


class VoiceSettingsError(ValueError):
    """A refused value, with its code and its text in both languages."""

    def __init__(self, code: str, en: str, it: str):
        super().__init__(en)
        self.code, self.en, self.it = code, en, it

    def body(self) -> dict:
        return {"type": "voice_settings", "code": self.code, "message": self.en, "message_it": self.it}


def _file() -> Path:
    return userdata.path(FILE)


def _read(strict: bool = False) -> dict:
    """The file as a dict, {} when there is none. A read refused for a moment (Windows, while another process has the file) is tried again;
    when it keeps failing a reader gets {} and a writer (`strict`) gets the error, since it would write {} back over the whole file."""
    for attempt in range(userdata.REPLACE_ATTEMPTS):
        try:
            data = json.loads(_file().read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            return {}
        except OSError:
            if attempt == userdata.REPLACE_ATTEMPTS - 1:
                if strict:
                    raise
                return {}
            time.sleep(userdata.REPLACE_PAUSE_S)
            continue
        return data if isinstance(data, dict) else {}
    return {}


def _write(data: dict) -> None:
    target = _file()
    target.parent.mkdir(parents=True, exist_ok=True)
    # a name of its own: two writers (the server, a profile apply) must not open the same temporary file
    fd, name = tempfile.mkstemp(prefix=target.name + ".", suffix=".tmp", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(data, indent=2) + "\n")
        userdata.replace_file(name, target)
    except BaseException:
        try:
            os.unlink(name)
        except OSError:
            pass
        raise


def default_models_dir() -> str:
    dirs = models.dirs()
    return str(Path(dirs[0]) / "voice") if dirs else str(userdata.path("voice-models"))


def ensure_models_dir() -> str:
    """Writes the default models folder into voice.json once a Basalt models folder exists, so the voice service, which reads the file, finds the same folder as the server."""
    data = _read(strict=True)
    chosen = data.get("models_dir")
    if isinstance(chosen, str) and os.path.isabs(chosen):
        return chosen
    if not models.dirs():
        return default_models_dir()
    data["models_dir"] = default_models_dir()
    _write(data)
    return data["models_dir"]


def models_dir() -> str:
    chosen = _read().get("models_dir")
    return chosen if isinstance(chosen, str) and os.path.isabs(chosen) else default_models_dir()


def check_models_dir(raw) -> str:
    """The folder as it will be stored, or a refusal: an absolute path, an existing folder or one that can be created."""
    if not isinstance(raw, str) or not raw.strip() or "\0" in raw:
        raise VoiceSettingsError("path", "Give a folder's path.", "Scrivi il percorso di una cartella.")
    text = os.path.expandvars(os.path.expanduser(raw.strip().strip('"')))
    if not os.path.isabs(text):
        raise VoiceSettingsError("path_relative", "Give a full path, e.g. D:\\Models\\voice or /home/name/models/voice.",
                                 "Serve un percorso completo, per esempio D:\\Modelli\\voice o /home/nome/models/voice.")
    path = os.path.normpath(text)
    if os.path.dirname(path) == path:
        raise VoiceSettingsError("path_root", "Choose a folder, not a whole disk.", "Scegli una cartella, non un disco intero.")
    if os.path.exists(path):
        if not os.path.isdir(path):
            raise VoiceSettingsError("path_file", "This is a file, not a folder.", "È un file, non una cartella.")
        if not os.access(path, os.W_OK):
            raise VoiceSettingsError("path_readonly", "Nothing can be written in this folder.", "In questa cartella non si può scrivere.")
        return path
    parent = os.path.dirname(path)
    while not os.path.exists(parent) and os.path.dirname(parent) != parent:
        parent = os.path.dirname(parent)
    if not os.path.isdir(parent) or not os.access(parent, os.W_OK):
        raise VoiceSettingsError("path_uncreatable", "This folder does not exist and cannot be created here.",
                                 "Questa cartella non esiste e non si può creare qui.")
    return path


def set_models_dir(raw) -> str:
    path = check_models_dir(raw)
    with _lock:
        data = _read(strict=True)
        data["models_dir"] = path
        _write(data)
    return path


def _check_service(service) -> str:
    if service not in voice_catalog.SERVICES:
        raise VoiceSettingsError("service", "Unknown voice service.", "Servizio vocale sconosciuto.")
    return service


def selected(service: str) -> str:
    """The model id a service uses: the one chosen if it is still in the catalog, else the service's default."""
    chosen = ((_read().get("services") or {}).get(service) or {}).get("selected")
    if isinstance(chosen, str) and (e := voice_catalog.find(chosen)) is not None and e["service"] == service:
        return chosen
    return voice_catalog.DEFAULTS.get(service, "")


def placement(service: str) -> dict:
    stored = (_read().get("services") or {}).get(service) or {}
    cpu = service in CPU_SERVICES
    device, memory = stored.get("device"), stored.get("memory")
    if not (isinstance(device, str) and _DEVICE_RE.match(device)):
        device = "cpu" if cpu else "auto"
    if memory not in MEMORY:
        memory = "ram" if device == "cpu" else "vram"
    return {"device": device, "memory": memory}


def enabled(service: str) -> bool:
    """Whether the voice service is loaded with the others (Models > Voice services): the stored boolean, else on only for the speech-to-text
    model when it is installed."""
    stored = ((_read().get("services") or {}).get(service) or {}).get("enabled")
    if isinstance(stored, bool):
        return stored
    entry = voice_catalog.find(selected(service))
    return service == "stt" and entry is not None and voice_catalog.installed(entry, models_dir())


LOAD_MODES = ("at_load", "on_request")
ON_REQUEST_SERVICES = ("avatar",)                 # the services that may load when asked for instead of with the Loader's Load
AVATAR_IDLE_S = (30, 86400, 300)                  # lowest, highest, default seconds of idleness before an avatar loaded on request is unloaded


def load_mode(service: str) -> str:
    """When a service loads: `at_load` (with the Loader's Load) or `on_request` (when something asks, and its VRAM is lent for the time). Only
    the avatar may be on request, and it is by default."""
    if service not in ON_REQUEST_SERVICES:
        return "at_load"
    stored = ((_read().get("services") or {}).get(service) or {}).get("load")
    return stored if stored in LOAD_MODES else "on_request"


def set_load_mode(service, mode) -> str:
    _check_service(service)
    if service not in ON_REQUEST_SERVICES:
        raise VoiceSettingsError("load", "Only the avatar can load on request.", "Solo l'avatar può caricarsi su richiesta.")
    if mode not in LOAD_MODES:
        raise VoiceSettingsError("load", "load is at_load or on_request.", "load è at_load o on_request.")
    with _lock:
        data = _read(strict=True)
        data.setdefault("services", {}).setdefault(service, {})["load"] = mode
        _write(data)
    return mode


def avatar_idle_s() -> int:
    """Seconds an avatar loaded on request may sit unused before it is unloaded and its VRAM given back."""
    v = (_read().get("avatar") or {}).get("idle_unload_s") if isinstance(_read().get("avatar"), dict) else None
    ok = isinstance(v, int) and not isinstance(v, bool) and AVATAR_IDLE_S[0] <= v <= AVATAR_IDLE_S[1]
    return v if ok else AVATAR_IDLE_S[2]


def set_enabled(service, on) -> bool:
    _check_service(service)
    if not isinstance(on, bool):
        raise VoiceSettingsError("enabled", "enabled is true or false.", "enabled è true o false.")
    with _lock:
        data = _read(strict=True)
        data.setdefault("services", {}).setdefault(service, {})["enabled"] = on
        _write(data)
    return on


def select(service, model) -> str:
    _check_service(service)
    entry = voice_catalog.find(model)
    if entry is None or entry["service"] != service:
        raise VoiceSettingsError("model", "This model is not in the catalog of that service.", "Questo modello non è nel catalogo di quel servizio.")
    with _lock:
        data = _read(strict=True)
        data.setdefault("services", {}).setdefault(service, {})["selected"] = model
        _write(data)
    return model


def check_placement(device, memory) -> None:
    if not (isinstance(device, str) and _DEVICE_RE.match(device)):
        raise VoiceSettingsError("device", "The device is auto, cpu or cuda:N (N a GPU number).", "Il dispositivo è auto, cpu o cuda:N (N il numero di una GPU).")
    if memory not in MEMORY:
        raise VoiceSettingsError("memory", "The memory is vram or ram.", "La memoria è vram o ram.")
    if device == "cpu" and memory == "vram":
        raise VoiceSettingsError("cpu_vram", "A model on the CPU lives in RAM, not in VRAM.", "Un modello sulla CPU sta nella RAM, non nella VRAM.")


def set_placement(service, device, memory) -> dict:
    _check_service(service)
    check_placement(device, memory)
    with _lock:
        data = _read(strict=True)
        data.setdefault("services", {}).setdefault(service, {}).update({"device": device, "memory": memory})
        _write(data)
    return {"device": device, "memory": memory}


# ---------------------------------------------------------------------------------------- the brains of the voice
BRAIN_MODES = ("direct", "harness")
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,60}$")
_BRAIN_KEYS = ("mode", "persona", "workspace", "hotkeys", "archives", "effort", "turn_pause_s", "tts_first_s", "tts_piece_max_s")
# how long the model thinks before a spoken answer; "" is the model's own default (tadamoo/llmswitch/reasoning.py)
BRAIN_EFFORTS = ("", "none", "minimal", "low", "medium", "high", "xhigh", "max")
# Half duplex: silence after the person's speech before the text goes to the brain; the first TTS piece and the longest later one, in
# seconds of speech. (default, lowest, highest)
BRAIN_SECONDS = {"turn_pause_s": (1.5, 0.8, 5.0), "tts_first_s": (3.0, 1.0, 10.0), "tts_piece_max_s": (30.0, 5.0, 60.0)}
ARCHIVE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
MAX_ARCHIVES = 20


def archive_ids(value) -> list:
    """The ids of knowledge archives stored for a voice function: the valid ones, without repeats (an archive that was deleted is dropped where it is used)."""
    if not isinstance(value, list):
        return []
    return list(dict.fromkeys(v for v in value if isinstance(v, str) and ARCHIVE_ID_RE.match(v)))[:MAX_ARCHIVES]


def check_archive_ids(key: str, value) -> list:
    if not isinstance(value, list) or len(value) > MAX_ARCHIVES or any(not isinstance(v, str) or not ARCHIVE_ID_RE.match(v) for v in value):
        raise VoiceSettingsError(key, f"{key} is a list of at most {MAX_ARCHIVES} archive ids.", f"{key} è un elenco di al massimo {MAX_ARCHIVES} id di archivi.")
    return list(dict.fromkeys(value))


def brain() -> dict:
    """What the voice service reads to choose and run its brains. The permission level is the server's (tadamoo/permission_level.py)."""
    stored = _read().get("brain")
    stored = stored if isinstance(stored, dict) else {}
    mode, persona = stored.get("mode"), stored.get("persona")
    workspace = stored.get("workspace")
    return {"mode": mode if mode in BRAIN_MODES else "direct",
            "persona": persona if isinstance(persona, str) and _SLUG_RE.match(persona) else "",
            "workspace": workspace if isinstance(workspace, str) and os.path.isabs(workspace) else "",
            "hotkeys": stored.get("hotkeys") is True,
            "archives": archive_ids(stored.get("archives")),
            "base_url": stored.get("base_url") if isinstance(stored.get("base_url"), str) else "",
            "effort": stored.get("effort") if stored.get("effort") in BRAIN_EFFORTS else "",
            **{key: _seconds(key, stored.get(key)) for key in BRAIN_SECONDS}}


def _seconds(key: str, value) -> float:
    default, lo, hi = BRAIN_SECONDS[key]
    ok = isinstance(value, (int, float)) and not isinstance(value, bool) and lo <= value <= hi
    return round(float(value), 1) if ok else default


def check_brain(req) -> dict:
    """The fields of a request to change, checked; only the ones named are returned."""
    if not isinstance(req, dict):
        raise VoiceSettingsError("body", "Send a JSON object.", "Manda un oggetto JSON.")
    out: dict = {}
    for key in req:
        if key not in _BRAIN_KEYS:
            raise VoiceSettingsError("field", f"Unknown field: {key}.", f"Campo sconosciuto: {key}.")
    if "mode" in req:
        if req["mode"] not in BRAIN_MODES:
            raise VoiceSettingsError("mode", "The mode is direct or harness.", "La modalità è direct o harness.")
        out["mode"] = req["mode"]
    if "persona" in req:
        persona = req["persona"]
        if not (persona == "" or (isinstance(persona, str) and _SLUG_RE.match(persona))):
            raise VoiceSettingsError("persona", "Give the personality's id, or nothing.", "Scrivi l'id della personalità, oppure niente.")
        out["persona"] = persona
    if "workspace" in req:
        folder = req["workspace"]
        if folder != "" and not (isinstance(folder, str) and "\0" not in folder and os.path.isabs(folder) and os.path.isdir(folder)):
            raise VoiceSettingsError("workspace", "Give the full path of a folder that exists, or nothing.", "Scrivi il percorso completo di una cartella che esiste, oppure niente.")
        out["workspace"] = os.path.normpath(folder) if folder else ""
    if "hotkeys" in req:
        if not isinstance(req["hotkeys"], bool):
            raise VoiceSettingsError("hotkeys", "hotkeys is true or false.", "hotkeys è true o false.")
        out["hotkeys"] = req["hotkeys"]
    if "archives" in req:
        out["archives"] = check_archive_ids("archives", req["archives"])
    if "effort" in req:
        if req["effort"] not in BRAIN_EFFORTS:
            raise VoiceSettingsError("effort", "effort is empty or one of " + ", ".join(BRAIN_EFFORTS[1:]) + ".",
                                     "effort è vuoto oppure uno tra " + ", ".join(BRAIN_EFFORTS[1:]) + ".")
        out["effort"] = req["effort"]
    for key, (_, lo, hi) in BRAIN_SECONDS.items():
        if key in req:
            p = req[key]
            if isinstance(p, bool) or not isinstance(p, (int, float)) or not lo <= p <= hi:
                lo_it, hi_it = f"{lo:g}".replace(".", ","), f"{hi:g}".replace(".", ",")
                raise VoiceSettingsError(key, f"{key} is a number of seconds from {lo:g} to {hi:g}.", f"{key} è un numero di secondi da {lo_it} a {hi_it}.")
            out[key] = round(float(p), 1)
    return out


def set_brain(req) -> dict:
    changes = check_brain(req)
    with _lock:
        data = _read(strict=True)
        stored = data.get("brain") if isinstance(data.get("brain"), dict) else {}
        stored.update(changes)
        data["brain"] = stored
        _write(data)
    return brain()


def take_permission():
    """A permission level found in `brain`, removed from the file; None when there is none. The level itself is the server's."""
    with _lock:
        data = _read(strict=True)
        stored = data.get("brain")
        if not isinstance(stored, dict) or "permission" not in stored:
            return None
        level = stored.pop("permission")
        _write(data)
    return level


def write_server_address(port: int) -> None:
    """Where this server listens, for the voice service: written at every start, and only when it changed."""
    url = f"http://127.0.0.1:{int(port)}"
    with _lock:
        data = _read(strict=True)
        stored = data.get("brain") if isinstance(data.get("brain"), dict) else {}
        if stored.get("base_url") == url:
            return
        stored["base_url"] = url
        data["brain"] = stored
        _write(data)


# ---------------------------------------------------------------------------------------- telephony
TRANSPORTS = ("off", "auto", "gsm", "android")
APPROVALS = ("manual", "auto")                   # who approves a call the agent or a program starts: the person, or nobody
ANDROID_CONTROLS = ("auto", "adb", "app")        # what places and answers calls on the Android phone: adb when it sees the phone else the app, adb, the app
ADB_ADDRESS_MAX = 80
_BT_RADIO_RE = re.compile(r"^(auto|[0-9A-Fa-f]{4}:[0-9A-Fa-f]{4})$")      # the dedicated USB Bluetooth radio: the only one the program can open, or its vendor:product id
_BT_ADDRESS_RE = re.compile(r"^([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}$")
_ADB_ADDRESS_RE = re.compile(r"^[A-Za-z0-9._\-]+(:[0-9]{1,5})?$|^\[[0-9A-Fa-f:]+\](:[0-9]{1,5})?$")
_TELEPHONY_KEYS = ("transport", "outgoing_approval", "call_intro", "ai_name", "incoming_auto_answer", "on_behalf_of", "premium_prefixes",
                   "auto_contacts_only", "phone_calls", "archives", "android_control", "adb_address", "bluetooth_radio", "bluetooth_phone", "answer_after_rings")
ON_BEHALF_MAX = 80
# What a call says first: its name and that it is an AI (ai), also for whom it calls (ai_behalf), only its name (name), nothing (none).
INTRO_MODES = ("ai", "ai_behalf", "name", "none")


def _intro(stored: dict) -> str:
    """The stored choice; a file from before the choice existed has only the old on/off switch of the AI disclosure."""
    if stored.get("call_intro") in INTRO_MODES:
        return stored["call_intro"]
    return "none" if stored.get("ai_disclosure_on_start") is False else "ai_behalf"


def _name(value) -> str:
    return value.strip()[:ON_BEHALF_MAX] if isinstance(value, str) and not any(ord(c) < 32 for c in value) else ""
# Numbers the agent and programs never call (the service's own list: voice/callbridge/call_policy.py). A `+` entry is read against a number
# with a country code, the others against a national one.
DEFAULT_PREMIUM_PREFIXES = (
    "+3989", "+39144", "+39166", "89", "144", "166",
    "+1900", "+1976", "900", "976", "1900", "1976",
    "+449", "+4470", "+4487", "09", "070", "087",
    "+3389", "+33836", "089", "0836", "118",
    "+49900", "+49137", "+49190", "0900", "0137", "0190",
    "+870", "+871", "+872", "+873", "+874", "+881", "+882", "+883", "+979")
MAX_PREMIUM_PREFIXES = 200
_PREFIX_RE = re.compile(r"^\+?[0-9]{1,15}$")
_SEPARATORS = re.compile(r"[\s\-().]")


def _number_list(value, pattern, limit):
    """The entries of `value` cleaned of separators and repeats, or None when it is not a list of strings that all match `pattern`."""
    if not isinstance(value, list) or len(value) > limit:
        return None
    out: list = []
    for item in value:
        text = _SEPARATORS.sub("", item) if isinstance(item, str) else ""
        if not pattern.match(text):
            return None
        if text not in out:
            out.append(text)
    return out


def _stored_list(value, pattern, limit, default):
    if not isinstance(value, list):
        return default
    return [t for t in (_SEPARATORS.sub("", v) for v in value if isinstance(v, str)) if pattern.match(t)][:limit]


def telephony() -> dict:
    """The rules of phone calls as the voice service reads them (voice/settings_bridge.py): a missing or bad value is the careful default."""
    stored = _read().get("telephony")
    stored = stored if isinstance(stored, dict) else {}
    transport, approval, who = stored.get("transport"), stored.get("outgoing_approval"), stored.get("on_behalf_of")
    return {"transport": transport if transport in TRANSPORTS else "off",
            "outgoing_approval": approval if approval in APPROVALS else "manual",
            "call_intro": _intro(stored),
            "ai_name": _name(stored.get("ai_name")),
            "ai_disclosure_on_start": _intro(stored) in ("ai", "ai_behalf"),
            "incoming_auto_answer": stored.get("incoming_auto_answer") is True,
            "on_behalf_of": who.strip()[:ON_BEHALF_MAX] if isinstance(who, str) and not any(ord(c) < 32 for c in who) else "",
            "premium_prefixes": _stored_list(stored.get("premium_prefixes"), _PREFIX_RE, MAX_PREMIUM_PREFIXES, list(DEFAULT_PREMIUM_PREFIXES)),
            "auto_contacts_only": stored.get("auto_contacts_only") is True,
            "phone_calls": stored.get("phone_calls") is True,
            "archives": archive_ids(stored.get("archives")),
            "android_control": stored.get("android_control") if stored.get("android_control") in ANDROID_CONTROLS else "auto",
            "adb_address": stored.get("adb_address") if isinstance(stored.get("adb_address"), str) and _ADB_ADDRESS_RE.match(stored.get("adb_address")) else "",
            "bluetooth_radio": stored["bluetooth_radio"] if isinstance(stored.get("bluetooth_radio"), str) and (stored["bluetooth_radio"] == "" or _BT_RADIO_RE.match(stored["bluetooth_radio"])) else "auto",
            "answer_after_rings": stored["answer_after_rings"] if type(stored.get("answer_after_rings")) is int and 1 <= stored["answer_after_rings"] <= 10 else 4,
            "bluetooth_phone": stored.get("bluetooth_phone") if isinstance(stored.get("bluetooth_phone"), str) and _BT_ADDRESS_RE.match(stored.get("bluetooth_phone")) else ""}


def check_telephony(req) -> dict:
    """The fields of a request to change, checked; only the ones named are returned."""
    if not isinstance(req, dict):
        raise VoiceSettingsError("body", "Send a JSON object.", "Manda un oggetto JSON.")
    for key in req:
        if key not in _TELEPHONY_KEYS:
            raise VoiceSettingsError("field", f"Unknown field: {key}.", f"Campo sconosciuto: {key}.")
    out: dict = {}
    if "transport" in req:
        if req["transport"] not in TRANSPORTS:
            raise VoiceSettingsError("transport", "The transport is off, auto, gsm or android.", "Il trasporto è off, auto, gsm o android.")
        out["transport"] = req["transport"]
    if "outgoing_approval" in req:
        if req["outgoing_approval"] not in APPROVALS:
            raise VoiceSettingsError("outgoing_approval", "The approval is manual or auto.", "L'approvazione è manual o auto.")
        out["outgoing_approval"] = req["outgoing_approval"]
    if "call_intro" in req:
        if req["call_intro"] not in INTRO_MODES:
            raise VoiceSettingsError("call_intro", "The introduction is ai, ai_behalf, name or none.", "L'introduzione è ai, ai_behalf, name o none.")
        out["call_intro"] = req["call_intro"]
    if "ai_name" in req:
        name = req["ai_name"]
        if not isinstance(name, str) or len(name.strip()) > ON_BEHALF_MAX or any(ord(c) < 32 for c in name):
            raise VoiceSettingsError("ai_name", f"Give a name of at most {ON_BEHALF_MAX} characters, or nothing.",
                                     f"Scrivi un nome di al massimo {ON_BEHALF_MAX} caratteri, oppure niente.")
        out["ai_name"] = name.strip()
    for key in ("incoming_auto_answer", "auto_contacts_only", "phone_calls"):
        if key in req:
            if not isinstance(req[key], bool):
                raise VoiceSettingsError(key, f"{key} is true or false.", f"{key} è true o false.")
            out[key] = req[key]
    if "on_behalf_of" in req:
        who = req["on_behalf_of"]
        if not isinstance(who, str) or len(who.strip()) > ON_BEHALF_MAX or any(ord(c) < 32 for c in who):
            raise VoiceSettingsError("on_behalf_of", f"Give a name of at most {ON_BEHALF_MAX} characters, or nothing.",
                                     f"Scrivi un nome di al massimo {ON_BEHALF_MAX} caratteri, oppure niente.")
        out["on_behalf_of"] = who.strip()
    if "premium_prefixes" in req:
        prefixes = _number_list(req["premium_prefixes"], _PREFIX_RE, MAX_PREMIUM_PREFIXES)
        if prefixes is None:
            raise VoiceSettingsError("premium_prefixes", f"Give a list of at most {MAX_PREMIUM_PREFIXES} prefixes of digits, each with an optional leading +.",
                                     f"Scrivi un elenco di al massimo {MAX_PREMIUM_PREFIXES} prefissi di sole cifre, ciascuno con un + iniziale facoltativo.")
        out["premium_prefixes"] = prefixes
    if "archives" in req:
        out["archives"] = check_archive_ids("archives", req["archives"])
    if "android_control" in req:
        if req["android_control"] not in ANDROID_CONTROLS:
            raise VoiceSettingsError("android_control", "The Android control is auto, adb or app.", "Il comando del telefono Android è auto, adb o app.")
        out["android_control"] = req["android_control"]
    if "adb_address" in req:
        address = req["adb_address"].strip() if isinstance(req["adb_address"], str) else None
        if address is None or len(address) > ADB_ADDRESS_MAX or (address and not _ADB_ADDRESS_RE.match(address)):
            raise VoiceSettingsError("adb_address", "Give the phone's address as host or host:port (for example 100.101.102.103:5555), or nothing.",
                                     "Scrivi l'indirizzo del telefono come host o host:porta (per esempio 100.101.102.103:5555), oppure niente.")
        out["adb_address"] = address
    if "bluetooth_radio" in req:
        radio = req["bluetooth_radio"].strip() if isinstance(req["bluetooth_radio"], str) else None
        if radio is None or (radio and not _BT_RADIO_RE.match(radio)):
            raise VoiceSettingsError("bluetooth_radio", "Give auto, the radio's vendor and product id as 0a12:0001, or nothing.",
                                     "Scrivi auto, gli id di costruttore e prodotto della radio come 0a12:0001, oppure niente.")
        out["bluetooth_radio"] = radio
    if "answer_after_rings" in req:
        rings = req["answer_after_rings"]
        if type(rings) is not int or not 1 <= rings <= 10:
            raise VoiceSettingsError("answer_after_rings", "Give how many rings to wait before answering, from 1 to 10.",
                                     "Scrivi dopo quanti squilli rispondere, da 1 a 10.")
        out["answer_after_rings"] = rings
    if "bluetooth_phone" in req:
        address = req["bluetooth_phone"].strip() if isinstance(req["bluetooth_phone"], str) else None
        if address is None or (address and not _BT_ADDRESS_RE.match(address)):
            raise VoiceSettingsError("bluetooth_phone", "Give the phone's Bluetooth address as AA:BB:CC:DD:EE:FF, or nothing.",
                                     "Scrivi l'indirizzo Bluetooth del telefono come AA:BB:CC:DD:EE:FF, oppure niente.")
        out["bluetooth_phone"] = address.upper()
    return out


def set_telephony(req) -> dict:
    changes = check_telephony(req)
    with _lock:
        data = _read(strict=True)
        stored = data.get("telephony") if isinstance(data.get("telephony"), dict) else {}
        before = telephony()
        stored.update(changes)
        data["telephony"] = stored
        _write(data)
    if changes.get("call_intro") in ("name", "none") and before["ai_disclosure_on_start"]:
        log.info("telephony: the AI disclosure at the start of calls was turned off by the person")
    if changes.get("phone_calls") is True and not before["phone_calls"]:
        log.info("telephony: calls from a phone with its key were turned on by the person")
    if "premium_prefixes" in changes and not changes["premium_prefixes"] and before["premium_prefixes"]:
        log.info("telephony: the premium-rate list was emptied by the person")
    return telephony()


# ---------------------------------------------------------------------------------------- the avatar's acceleration (voice.json avatar.enhance)
# The same lists as voice/callbridge/enhance/settings.py, which reads the file in the voice service (the two cannot import each other);
# voice/tests/test_enhance_settings.py checks that they agree.
ENHANCE_UPSCALE = ("none", "basic", "rtx_video")
ENHANCE_INTERPOLATE = ("none", "basic")
ENHANCE_SCALES = (1.5, 2.0, 3.0, 4.0)
ENHANCE_PROVIDER_SCALES = {"none": ENHANCE_SCALES, "basic": ENHANCE_SCALES, "rtx_video": (2.0, 3.0, 4.0)}
ENHANCE_FACTORS = (2, 3)
ENHANCE_FPS_CAP = (5, 60)
ENHANCE_HEIGHT_CAP = (120, 2160)
ENHANCE_DEFAULT = {"upscale": "none", "scale": 2.0, "interpolate": "none", "factor": 2, "worker_fps_cap": 0, "worker_height_cap": 0, "rtx_video_path": ""}


def _whole(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def check_enhance(merged: dict) -> dict:
    """The complete `enhance` object, checked; raises VoiceSettingsError with the field that is wrong."""
    if merged["upscale"] not in ENHANCE_UPSCALE:
        raise VoiceSettingsError("upscale", "upscale is none, basic or rtx_video.", "upscale è none, basic o rtx_video.")
    scale = merged["scale"]
    if isinstance(scale, bool) or not isinstance(scale, (int, float)) or float(scale) not in ENHANCE_SCALES:
        raise VoiceSettingsError("scale", "scale is 1.5, 2, 3 or 4.", "scale è 1.5, 2, 3 o 4.")
    if float(scale) not in ENHANCE_PROVIDER_SCALES[merged["upscale"]]:
        allowed = ", ".join(f"{s:g}" for s in ENHANCE_PROVIDER_SCALES[merged["upscale"]])
        raise VoiceSettingsError("scale", f"{merged['upscale']} takes the scales {allowed}.", f"{merged['upscale']} accetta le scale {allowed}.")
    if merged["interpolate"] not in ENHANCE_INTERPOLATE:
        raise VoiceSettingsError("interpolate", "interpolate is none or basic.", "interpolate è none o basic.")
    if not _whole(merged["factor"]) or merged["factor"] not in ENHANCE_FACTORS:
        raise VoiceSettingsError("factor", "factor is 2 or 3.", "factor è 2 o 3.")
    for key, (lo, hi) in (("worker_fps_cap", ENHANCE_FPS_CAP), ("worker_height_cap", ENHANCE_HEIGHT_CAP)):
        value = merged[key]
        if not _whole(value) or not (value == 0 or lo <= value <= hi):
            raise VoiceSettingsError(key, f"{key} is 0 (automatic) or a whole number from {lo} to {hi}.", f"{key} è 0 (automatico) o un numero intero da {lo} a {hi}.")
    path = merged["rtx_video_path"]
    if not isinstance(path, str) or (path and not sdk_path_ok(path)):
        raise VoiceSettingsError("rtx_video_path", "rtx_video_path is the full path of the SDK's DLL on a disk of this PC, or nothing.",
                                 "rtx_video_path è il percorso completo della DLL dell'SDK su un disco di questo PC, oppure niente.")
    return {**merged, "scale": float(scale)}


def enhance(stored=None) -> dict:
    """The stored acceleration settings with the defaults filled in; a damaged value is the default."""
    stored = stored if isinstance(stored, dict) else {}
    merged = {k: stored.get(k, v) for k, v in ENHANCE_DEFAULT.items()}
    try:
        return check_enhance(merged)
    except VoiceSettingsError:
        return dict(ENHANCE_DEFAULT)


_SDK_PATH = re.compile(r"^(?:[A-Za-z]:[\\/]|/(?!/))")


def sdk_path_ok(path: str) -> bool:
    """The shape of the SDK's DLL path: a drive path or a POSIX absolute path to a `.dll` (no network, device or relative path), no control characters."""
    return 0 < len(path) <= 500 and path.lower().endswith(".dll") and not any(ord(c) < 32 for c in path) and _SDK_PATH.match(path) is not None


def merge_enhance(stored, req) -> dict:
    """The stored settings changed by the fields of `req`, the whole checked together (a scale must suit the provider chosen with it).
    A new SDK path must be a file that exists now."""
    if not isinstance(req, dict):
        raise VoiceSettingsError("enhance", "enhance is a JSON object.", "enhance è un oggetto JSON.")
    for key in req:
        if key not in ENHANCE_DEFAULT:
            raise VoiceSettingsError("field", f"Unknown field: {key}.", f"Campo sconosciuto: {key}.")
    current = enhance(stored)
    merged = check_enhance({**current, **req})
    path = merged["rtx_video_path"]
    if path and path != current["rtx_video_path"] and not os.path.isfile(path):
        raise VoiceSettingsError("rtx_video_path", "There is no file at rtx_video_path.", "Non c'è nessun file in rtx_video_path.")
    return merged


# ---------------------------------------------------------------------------------------- the avatar's engines (voice.json avatar.engines, resolution, fps_hint)
# A copy of what a request is checked against from voice/avatar_engines/registry.py (the server cannot import the voice package):
# id -> (targets it runs on, the heights it offers, its default height). voice/tests/test_avatar_engines_selection.py keeps the two equal.
AVATAR_TARGETS = ("pc", "web", "android", "esp32")
AVATAR_ENGINES = {"visemes": (("pc", "web", "android", "esp32"), (96, 144, 192, 240, 288, 384, 480), 240),
                  "wav2lip_gan96": (("pc", "web", "android"), (96, 144, 192, 288, 384, 480), 96),
                  "wav2lip_v288": (("pc", "web"), (144, 192, 288, 384, 480), 288),
                  "ultralight": (("pc", "web", "android"), (160, 256, 384, 480), 256),
                  "feathertalk": (("pc", "web", "android"), (144, 192, 288, 384, 480), 144),
                  "musetalk_15": (("pc", "web"), (256, 384, 480, 720), 480),
                  "sadtalker": (("pc",), (256, 384, 512), 256),
                  "er_nerf": (("pc",), (256, 384, 512), 256)}
AVATAR_DEFAULT_ENGINES = {"pc": "musetalk_15", "web": "visemes", "android": "wav2lip_gan96", "esp32": "visemes"}
AVATAR_DEFAULT_RESOLUTION = {"pc": 480, "web": 240, "android": 96, "esp32": 96}
AVATAR_FPS = (5, 60)
AVATAR_DEFAULT_FPS = 25
AVATAR_ENGINE_KEYS = ("engines", "resolution", "fps_hint")


def _avatar_height(target: str, engine: str, current=None) -> int:
    """The height for `engine` on `target`: `current` when the engine offers it, else the target's default when it does, else the engine's own."""
    _targets, heights, own = AVATAR_ENGINES[engine]
    for height in (current, AVATAR_DEFAULT_RESOLUTION[target]):
        if _whole(height) and height in heights:
            return height
    return own


def avatar_selection(stored=None) -> dict:
    """{engines, resolution, fps_hint} from a stored `avatar` object; each value that is missing or invalid takes its default."""
    stored = stored if isinstance(stored, dict) else {}
    engines_in = stored.get("engines") if isinstance(stored.get("engines"), dict) else {}
    heights_in = stored.get("resolution") if isinstance(stored.get("resolution"), dict) else {}
    engines, heights = {}, {}
    for target in AVATAR_TARGETS:
        wanted = engines_in.get(target)
        ok = isinstance(wanted, str) and wanted in AVATAR_ENGINES and target in AVATAR_ENGINES[wanted][0]
        engines[target] = wanted if ok else AVATAR_DEFAULT_ENGINES[target]
        heights[target] = _avatar_height(target, engines[target], heights_in.get(target))
    fps = stored.get("fps_hint")
    return {"engines": engines, "resolution": heights, "fps_hint": fps if _whole(fps) and AVATAR_FPS[0] <= fps <= AVATAR_FPS[1] else AVATAR_DEFAULT_FPS}


def _check_target(target) -> str:
    if target not in AVATAR_TARGETS:
        raise VoiceSettingsError("target", f"The target is one of {', '.join(AVATAR_TARGETS)}.", f"La destinazione è una tra {', '.join(AVATAR_TARGETS)}.")
    return target


def _check_avatar_engine(target: str, engine) -> str:
    if not isinstance(engine, str) or engine not in AVATAR_ENGINES:
        raise VoiceSettingsError("engine", "This engine is not known.", "Questo motore non è conosciuto.")
    if target not in AVATAR_ENGINES[engine][0]:
        runs = ", ".join(AVATAR_ENGINES[engine][0])
        raise VoiceSettingsError("engine", f"{engine} does not run on {target}: it runs on {runs}.", f"{engine} non gira su {target}: gira su {runs}.")
    return engine


def _check_avatar_height(engine: str, height) -> int:
    heights = AVATAR_ENGINES[engine][1]
    if not _whole(height) or height not in heights:
        shown = ", ".join(map(str, heights))
        raise VoiceSettingsError("resolution", f"{engine} draws at {shown} pixels high.", f"{engine} disegna a {shown} pixel di altezza.")
    return height


def merge_avatar_selection(stored, req: dict) -> dict:
    """The stored selection changed by the fields of `req` (`engines` and `resolution` as {target: value}, `fps_hint`), the whole checked together:
    an engine that does not run on its target or a height it does not offer is refused. A target whose engine changes and whose height is not in
    `req` keeps its height when the new engine offers it, else takes a default."""
    now = avatar_selection(stored)
    engines, heights = dict(now["engines"]), dict(now["resolution"])
    for key in ("engines", "resolution"):
        if key in req and not isinstance(req[key], dict):
            raise VoiceSettingsError(key, f"{key} is an object with a value per target.", f"{key} è un oggetto con un valore per destinazione.")
    for target, engine in (req.get("engines") or {}).items():
        _check_target(target)
        engines[target] = _check_avatar_engine(target, engine)
        heights[target] = _avatar_height(target, engine, heights[target])
    for target, height in (req.get("resolution") or {}).items():
        _check_target(target)
        heights[target] = _check_avatar_height(engines[target], height)
    fps = req.get("fps_hint", now["fps_hint"])
    if not _whole(fps) or not AVATAR_FPS[0] <= fps <= AVATAR_FPS[1]:
        raise VoiceSettingsError("fps_hint", f"fps_hint is a whole number from {AVATAR_FPS[0]} to {AVATAR_FPS[1]}.", f"fps_hint è un numero intero da {AVATAR_FPS[0]} a {AVATAR_FPS[1]}.")
    return {"engines": engines, "resolution": heights, "fps_hint": fps}


def select_avatar_engine(req) -> dict:
    """Set one target's engine (and height); returns the whole selection. `req` is {target, engine, resolution?}."""
    if not isinstance(req, dict) or set(req) - {"target", "engine", "resolution"} or "target" not in req or "engine" not in req:
        raise VoiceSettingsError("body", "Send target, engine and, if you want one, resolution.", "Manda target, engine e, se vuoi, resolution.")
    target = _check_target(req["target"])
    change: dict = {"engines": {target: req["engine"]}}
    if req.get("resolution") is not None:
        change["resolution"] = {target: req["resolution"]}
    with _lock:
        data = _read(strict=True)
        stored = data.get("avatar") if isinstance(data.get("avatar"), dict) else {}
        merged = merge_avatar_selection(stored, change)
        stored.update(merged)
        data["avatar"] = stored
        _write(data)
    return merged


# ---------------------------------------------------------------------------------------- meetings and the copilot
CONSENT_MODES = ("window", "explicit")
CONSENT_WINDOW = (20, 300, 45)                  # lowest, highest, default seconds; voice/callbridge/meetbot/consent.py holds the same numbers (a test compares)
MEETINGS_DEFAULT = {"speak": False, "camera": False, "proactive": False, "consent_mode": "window", "consent_window_s": CONSENT_WINDOW[2], "on_behalf_of": "",
                    "display_name": "TaDaMoo AI assistant", "virtual_mic": "", "wake_phrase": "", "autojoin": False, "allow_programs_join": False, "copilot_replies": 3,
                    "copilot_audio_reply": False, "copilot_hide_from_capture": True, "archives": [], "copilot_archives": [], "private_output": "",
                    "copilot_context": "", "copilot_hear_me": True}
MEETINGS_BOOLS = ("speak", "camera", "proactive", "autojoin", "allow_programs_join", "copilot_audio_reply", "copilot_hide_from_capture", "copilot_hear_me")
CONTEXT_MAX = 20000                             # the copilot's notes about a call: the role, the company, a job ad pasted whole
MEETINGS_TEXT = {"on_behalf_of": 80, "display_name": 40, "virtual_mic": 80, "wake_phrase": 40, "private_output": 80}


def _whole_in(value, lo: int, hi: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and lo <= value <= hi


def _text_ok(value, limit: int) -> bool:
    return isinstance(value, str) and len(value.strip()) <= limit and not any(ord(c) < 32 for c in value)


def _lines_ok(value, limit: int) -> bool:
    """A text of several lines: tabs and line breaks are allowed, other control characters are not."""
    return isinstance(value, str) and len(value.strip()) <= limit and not any(ord(c) < 32 and c not in "\t\r\n" for c in value)


def meetings() -> dict:
    """The rules of the meeting bot and the copilot as the voice service reads them: a missing or bad value is the careful default (the bot does not
    speak, asks for consent with a window, nothing joins by itself, a program may not start the bot)."""
    stored = _read().get("meetings")
    stored = stored if isinstance(stored, dict) else {}
    out = dict(MEETINGS_DEFAULT)
    for key in MEETINGS_BOOLS:
        if isinstance(stored.get(key), bool):
            out[key] = stored[key]
    if stored.get("consent_mode") in CONSENT_MODES:
        out["consent_mode"] = stored["consent_mode"]
    if _whole_in(stored.get("consent_window_s"), CONSENT_WINDOW[0], CONSENT_WINDOW[1]):
        out["consent_window_s"] = stored["consent_window_s"]
    if _whole_in(stored.get("copilot_replies"), 1, 6):
        out["copilot_replies"] = stored["copilot_replies"]
    out["archives"], out["copilot_archives"] = archive_ids(stored.get("archives")), archive_ids(stored.get("copilot_archives"))
    for key, limit in MEETINGS_TEXT.items():
        if _text_ok(stored.get(key), limit) and (stored[key].strip() or key not in ("display_name",)):
            out[key] = stored[key].strip()
    if _lines_ok(stored.get("copilot_context"), CONTEXT_MAX):
        out["copilot_context"] = stored["copilot_context"].strip()
    return out


def check_meetings(req) -> dict:
    """The fields of a request to change, checked; only the ones named are returned."""
    if not isinstance(req, dict):
        raise VoiceSettingsError("body", "Send a JSON object.", "Manda un oggetto JSON.")
    for key in req:
        if key not in MEETINGS_DEFAULT:
            raise VoiceSettingsError("field", f"Unknown field: {key}.", f"Campo sconosciuto: {key}.")
    out: dict = {}
    for key in MEETINGS_BOOLS:
        if key in req:
            if not isinstance(req[key], bool):
                raise VoiceSettingsError(key, f"{key} is true or false.", f"{key} è true o false.")
            out[key] = req[key]
    if "consent_mode" in req:
        if req["consent_mode"] not in CONSENT_MODES:
            raise VoiceSettingsError("consent_mode", "The consent mode is window or explicit.", "La modalità del consenso è window o explicit.")
        out["consent_mode"] = req["consent_mode"]
    if "consent_window_s" in req:
        if not _whole_in(req["consent_window_s"], CONSENT_WINDOW[0], CONSENT_WINDOW[1]):
            raise VoiceSettingsError("consent_window_s", f"The consent window is a whole number of seconds from {CONSENT_WINDOW[0]} to {CONSENT_WINDOW[1]}.",
                                     f"La finestra del consenso è un numero intero di secondi da {CONSENT_WINDOW[0]} a {CONSENT_WINDOW[1]}.")
        out["consent_window_s"] = req["consent_window_s"]
    if "copilot_replies" in req:
        if not _whole_in(req["copilot_replies"], 1, 6):
            raise VoiceSettingsError("copilot_replies", "The copilot shows 1 to 6 replies.", "Il copilota mostra da 1 a 6 risposte.")
        out["copilot_replies"] = req["copilot_replies"]
    for key in ("archives", "copilot_archives"):
        if key in req:
            out[key] = check_archive_ids(key, req[key])
    for key, limit in MEETINGS_TEXT.items():
        if key in req:
            if not _text_ok(req[key], limit) or (key == "display_name" and not req[key].strip()):
                raise VoiceSettingsError(key, f"{key} is a text of 1 to {limit} characters." if key == "display_name" else f"{key} is a text of at most {limit} characters, or nothing.",
                                         f"{key} è un testo da 1 a {limit} caratteri." if key == "display_name" else f"{key} è un testo di al massimo {limit} caratteri, oppure niente.")
            out[key] = req[key].strip()
    if "copilot_context" in req:
        if not _lines_ok(req["copilot_context"], CONTEXT_MAX):
            raise VoiceSettingsError("copilot_context", f"copilot_context is a text of at most {CONTEXT_MAX} characters, or nothing.",
                                     f"copilot_context è un testo di al massimo {CONTEXT_MAX} caratteri, oppure niente.")
        out["copilot_context"] = req["copilot_context"].strip()
    return out


def set_meetings(req) -> dict:
    changes = check_meetings(req)
    with _lock:
        data = _read(strict=True)
        before = meetings()
        stored = data.get("meetings") if isinstance(data.get("meetings"), dict) else {}
        stored.update(changes)
        data["meetings"] = stored
        _write(data)
    for key in ("speak", "proactive", "autojoin", "allow_programs_join"):
        if changes.get(key) is True and not before[key]:
            log.info("meetings: %s was turned on by the person", key)
    return meetings()


# ---------------------------------------------------------------------------------------- speaking over the avatar
INTERRUPTIONS_DEFAULT = {"enabled": True, "judge_timeout_ms": 800, "duck_level": 0.3, "resume_offer": True,
                         "duck_min_voice_s": 0.2, "interrupt_min_voice_s": 0.0, "duck_release_s": 2.0, "smart_turn": True}    # voice/callbridge/interruption.py holds the same (a test compares)
# the PC's full duplex (docs/voice/duplex.md): allowed seconds of voice before ducking and before pausing, of silence before going on
INTERRUPTION_SECONDS = {"duck_min_voice_s": (0.05, 2.0), "interrupt_min_voice_s": (0.0, 3.0), "duck_release_s": (0.5, 10.0)}
JUDGE_TIMEOUT_MS = (200, 5000)
DUCK_LEVEL = (0.0, 0.9)


def _duck_ok(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and DUCK_LEVEL[0] <= value <= DUCK_LEVEL[1]


def interruptions() -> dict:
    """What the avatar does when the person speaks over it, as the voice service reads it: a missing or bad value is the default."""
    stored = _read().get("interruptions")
    stored = stored if isinstance(stored, dict) else {}
    out = dict(INTERRUPTIONS_DEFAULT)
    for key in ("enabled", "resume_offer", "smart_turn"):
        if isinstance(stored.get(key), bool):
            out[key] = stored[key]
    for key, (lo, hi) in INTERRUPTION_SECONDS.items():
        if _number_in(stored.get(key), lo, hi):
            out[key] = round(float(stored[key]), 2)
    if _whole_in(stored.get("judge_timeout_ms"), *JUDGE_TIMEOUT_MS):
        out["judge_timeout_ms"] = stored["judge_timeout_ms"]
    if _duck_ok(stored.get("duck_level")):
        out["duck_level"] = float(stored["duck_level"])
    return out


def check_interruptions(req) -> dict:
    """The fields of a request to change, checked; only the ones named are returned."""
    if not isinstance(req, dict):
        raise VoiceSettingsError("body", "Send a JSON object.", "Manda un oggetto JSON.")
    for key in req:
        if key not in INTERRUPTIONS_DEFAULT:
            raise VoiceSettingsError("field", f"Unknown field: {key}.", f"Campo sconosciuto: {key}.")
    out: dict = {}
    for key in ("enabled", "resume_offer", "smart_turn"):
        if key in req:
            if not isinstance(req[key], bool):
                raise VoiceSettingsError(key, f"{key} is true or false.", f"{key} è true o false.")
            out[key] = req[key]
    for key, (lo, hi) in INTERRUPTION_SECONDS.items():
        if key in req:
            if not _number_in(req[key], lo, hi):
                lo_it, hi_it = f"{lo:g}".replace(".", ","), f"{hi:g}".replace(".", ",")
                raise VoiceSettingsError(key, f"{key} is a number of seconds from {lo:g} to {hi:g}.", f"{key} è un numero di secondi da {lo_it} a {hi_it}.")
            out[key] = round(float(req[key]), 2)
    if "judge_timeout_ms" in req:
        if not _whole_in(req["judge_timeout_ms"], *JUDGE_TIMEOUT_MS):
            raise VoiceSettingsError("judge_timeout_ms", f"The time to judge is a whole number of milliseconds from {JUDGE_TIMEOUT_MS[0]} to {JUDGE_TIMEOUT_MS[1]}.",
                                     f"Il tempo per giudicare è un numero intero di millisecondi da {JUDGE_TIMEOUT_MS[0]} a {JUDGE_TIMEOUT_MS[1]}.")
        out["judge_timeout_ms"] = req["judge_timeout_ms"]
    if "duck_level" in req:
        if not _duck_ok(req["duck_level"]):
            raise VoiceSettingsError("duck_level", f"The lowered voice is a number from {DUCK_LEVEL[0]} to {DUCK_LEVEL[1]} (the share of the normal volume).",
                                     f"La voce abbassata è un numero da {DUCK_LEVEL[0]} a {DUCK_LEVEL[1]} (la parte del volume normale).")
        out["duck_level"] = float(req["duck_level"])
    return out


def set_interruptions(req) -> dict:
    changes = check_interruptions(req)
    with _lock:
        data = _read(strict=True)
        stored = data.get("interruptions") if isinstance(data.get("interruptions"), dict) else {}
        stored.update(changes)
        data["interruptions"] = stored
        _write(data)
    return interruptions()


# ---------------------------------------------------------------------------------------- the spoken language
LANGUAGE_CODES = ("it", "en", "fr", "de", "es", "pt", "ja", "zh", "hi", "hu", "ru", "nl", "pl", "tr", "ko", "ar", "cs")    # voice/callbridge/language_names.py holds the same (a test compares)
LANGUAGE_DEFAULT = {"follow": True, "enabled": ["it", "en"], "threshold": 0.8, "short_s": 1.5, "voices": {}}              # voice/callbridge/language_follow.py holds the same (a test compares)
LANGUAGE_THRESHOLD = (0.5, 0.99)
LANGUAGE_SHORT_S = (0.5, 5.0)
LANGUAGE_MAX_ENABLED = 16
LANGUAGE_VOICE_MAX = 80
_VOICE_NAME_RE = re.compile(r"^[\w][\w .\-]*$")


def _number_in(value, lo: float, hi: float) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and lo <= value <= hi


def _voice_name_ok(value) -> bool:
    return isinstance(value, str) and 0 < len(value) <= LANGUAGE_VOICE_MAX and _VOICE_NAME_RE.fullmatch(value) is not None and ".." not in value


def language() -> dict:
    """How the avatar's spoken language is chosen, as the voice service reads it: a missing or bad value is the default."""
    stored = _read().get("language")
    stored = stored if isinstance(stored, dict) else {}
    out = {"follow": True, "enabled": list(LANGUAGE_DEFAULT["enabled"]), "threshold": LANGUAGE_DEFAULT["threshold"], "short_s": LANGUAGE_DEFAULT["short_s"], "voices": {}}
    if isinstance(stored.get("follow"), bool):
        out["follow"] = stored["follow"]
    listed = stored.get("enabled")
    if isinstance(listed, list):
        codes = list(dict.fromkeys(c for c in listed if isinstance(c, str) and c in LANGUAGE_CODES))[:LANGUAGE_MAX_ENABLED]
        if codes:
            out["enabled"] = codes
    if _number_in(stored.get("threshold"), *LANGUAGE_THRESHOLD):
        out["threshold"] = float(stored["threshold"])
    if _number_in(stored.get("short_s"), *LANGUAGE_SHORT_S):
        out["short_s"] = float(stored["short_s"])
    voices = stored.get("voices")
    if isinstance(voices, dict):
        out["voices"] = {k: v for k, v in voices.items() if k in LANGUAGE_CODES and _voice_name_ok(v)}
    return out


def check_language(req) -> dict:
    """The fields of a request to change, checked; only the ones named are returned. `voices` replaces the whole map (a language with an empty
    name is dropped): each is a voice of the selected engine, which is not checked here because only the voice service knows the voices."""
    if not isinstance(req, dict):
        raise VoiceSettingsError("body", "Send a JSON object.", "Manda un oggetto JSON.")
    for key in req:
        if key not in LANGUAGE_DEFAULT:
            raise VoiceSettingsError("field", f"Unknown field: {key}.", f"Campo sconosciuto: {key}.")
    out: dict = {}
    if "follow" in req:
        if not isinstance(req["follow"], bool):
            raise VoiceSettingsError("follow", "follow is true or false.", "follow è true o false.")
        out["follow"] = req["follow"]
    if "enabled" in req:
        listed = req["enabled"]
        if not isinstance(listed, list) or not listed or len(listed) > LANGUAGE_MAX_ENABLED or any(not isinstance(c, str) for c in listed):
            raise VoiceSettingsError("enabled", f"Enabled languages are a list of 1 to {LANGUAGE_MAX_ENABLED} language codes.",
                                     f"Le lingue abilitate sono un elenco da 1 a {LANGUAGE_MAX_ENABLED} codici lingua.")
        unknown = [c for c in listed if c not in LANGUAGE_CODES]
        if unknown:
            raise VoiceSettingsError("enabled", f"Not a language the avatar can speak: {', '.join(unknown[:3])}. Known: {', '.join(LANGUAGE_CODES)}.",
                                     f"Non è una lingua che l'avatar sa parlare: {', '.join(unknown[:3])}. Conosciute: {', '.join(LANGUAGE_CODES)}.")
        out["enabled"] = list(dict.fromkeys(listed))
    if "threshold" in req:
        if not _number_in(req["threshold"], *LANGUAGE_THRESHOLD):
            raise VoiceSettingsError("threshold", f"The confidence needed to change language is a number from {LANGUAGE_THRESHOLD[0]} to {LANGUAGE_THRESHOLD[1]}.",
                                     f"La sicurezza richiesta per cambiare lingua è un numero da {LANGUAGE_THRESHOLD[0]} a {LANGUAGE_THRESHOLD[1]}.")
        out["threshold"] = float(req["threshold"])
    if "short_s" in req:
        if not _number_in(req["short_s"], *LANGUAGE_SHORT_S):
            raise VoiceSettingsError("short_s", f"A short utterance lasts a number of seconds from {LANGUAGE_SHORT_S[0]} to {LANGUAGE_SHORT_S[1]}.",
                                     f"Una frase breve dura un numero di secondi da {LANGUAGE_SHORT_S[0]} a {LANGUAGE_SHORT_S[1]}.")
        out["short_s"] = float(req["short_s"])
    if "voices" in req:
        voices = req["voices"]
        if not isinstance(voices, dict):
            raise VoiceSettingsError("voices", "The voices are an object: language code to voice name.", "Le voci sono un oggetto: codice lingua e nome della voce.")
        clean = {}
        for code, name in voices.items():
            if code not in LANGUAGE_CODES:
                raise VoiceSettingsError("voices", f"Not a language the avatar can speak: {str(code)[:12]}.", f"Non è una lingua che l'avatar sa parlare: {str(code)[:12]}.")
            if isinstance(name, str) and not name.strip():
                continue
            if not _voice_name_ok(name.strip() if isinstance(name, str) else name):
                raise VoiceSettingsError("voices", f"The voice for {code} is a name of up to {LANGUAGE_VOICE_MAX} letters, digits, spaces, dots, dashes or underscores.",
                                         f"La voce per {code} è un nome fino a {LANGUAGE_VOICE_MAX} tra lettere, cifre, spazi, punti, trattini o trattini bassi.")
            clean[code] = name.strip()
        out["voices"] = clean
    return out


def set_language(req) -> dict:
    changes = check_language(req)
    with _lock:
        data = _read(strict=True)
        stored = data.get("language") if isinstance(data.get("language"), dict) else {}
        stored.update(changes)
        data["language"] = stored
        _write(data)
    return language()


# ---------------------------------------------------------------------------------------- dictation
DICTATION_DEFAULT = {"enabled": True, "hotkey": "alt+space"}               # voice/settings_bridge.py holds the same (a test compares)
_HOTKEY_MODS = ("ctrl", "alt", "shift", "win")
_HOTKEY_KEYS = frozenset(["space", "tab", "enter", "esc", "left", "up", "right", "down"] + list("abcdefghijklmnopqrstuvwxyz0123456789")
                         + [f"f{i}" for i in range(1, 13)])               # voice/callbridge/desktop/base.py holds the same (a test compares)


def clean_hotkey(value) -> str | None:
    """The hotkey as the service reads it ("alt+space"), or None when it is not one: one key, any of Alt, Ctrl, Shift, Win; a key that is not
    an F key needs a modifier, or it would swallow typing."""
    if not isinstance(value, str) or len(value) > 40:
        return None
    tokens = [t for t in value.lower().replace(" ", "").split("+") if t]
    mods = [t for t in tokens if t in _HOTKEY_MODS]
    keys = [t for t in tokens if t not in _HOTKEY_MODS]
    if len(keys) != 1 or keys[0] not in _HOTKEY_KEYS:
        return None
    if not mods and not re.fullmatch(r"f\d+", keys[0]):
        return None
    return "+".join([m for m in _HOTKEY_MODS if m in mods] + keys)         # a repeated modifier counts once


def dictation() -> dict:
    """The global dictation (hold the hotkey, release to paste what was said), as the voice service reads it: a missing or bad value is the default."""
    stored = _read().get("dictation")
    stored = stored if isinstance(stored, dict) else {}
    out = dict(DICTATION_DEFAULT)
    if isinstance(stored.get("enabled"), bool):
        out["enabled"] = stored["enabled"]
    hotkey = clean_hotkey(stored.get("hotkey"))
    if hotkey:
        out["hotkey"] = hotkey
    return out


def check_dictation(req) -> dict:
    """The fields of a request to change, checked; only the ones named are returned."""
    if not isinstance(req, dict):
        raise VoiceSettingsError("body", "Send a JSON object.", "Manda un oggetto JSON.")
    for key in req:
        if key not in DICTATION_DEFAULT:
            raise VoiceSettingsError("field", f"Unknown field: {key}.", f"Campo sconosciuto: {key}.")
    out: dict = {}
    if "enabled" in req:
        if not isinstance(req["enabled"], bool):
            raise VoiceSettingsError("enabled", "enabled is true or false.", "enabled è true o false.")
        out["enabled"] = req["enabled"]
    if "hotkey" in req:
        hotkey = clean_hotkey(req["hotkey"])
        if hotkey is None:
            raise VoiceSettingsError("hotkey", "The hotkey is one key (a letter, a digit, F1 to F12, space, tab, enter, esc or an arrow) with Alt, Ctrl, Shift or Win, "
                                     "written like alt+space. A key other than F1 to F12 needs a modifier.",
                                     "La scorciatoia è un tasto (una lettera, una cifra, da F1 a F12, spazio, tab, invio, esc o una freccia) con Alt, Ctrl, Maiusc o Win, "
                                     "scritta come alt+space. Un tasto diverso da F1-F12 vuole un modificatore.")
        out["hotkey"] = hotkey
    return out


def set_dictation(req) -> dict:
    changes = check_dictation(req)
    with _lock:
        data = _read(strict=True)
        stored = data.get("dictation") if isinstance(data.get("dictation"), dict) else {}
        stored.update(changes)
        data["dictation"] = stored
        _write(data)
    return dictation()


# ---------------------------------------------------------------------------------------- the speech recognition of each client
#: Which engine each client of this harness uses for speech to text. The desktop's own choice is the model of the `stt` service (`select`); the web page and the phone
#: apps take the engine here: Transcribe 2 always as its Nano weight (a browser or a phone does not run the larger one), Whisper, or, on a phone, the system's own.
STT_CLIENTS = {"web": ("cohere", "whisper"), "android": ("cohere", "whisper", "system"), "ios": ("cohere", "whisper", "system")}
STT_CLIENTS_DEFAULT = {"web": "cohere", "android": "cohere", "ios": "cohere"}


def stt_clients() -> dict:
    """The engine of each client, as the apps read it: a missing or bad value is the default."""
    stored = _read().get("stt_clients")
    stored = stored if isinstance(stored, dict) else {}
    return {client: (stored[client] if stored.get(client) in choices else STT_CLIENTS_DEFAULT[client]) for client, choices in STT_CLIENTS.items()}


def check_stt_clients(req) -> dict:
    """The fields of a request to change, checked; only the ones named are returned."""
    if not isinstance(req, dict):
        raise VoiceSettingsError("body", "Send a JSON object.", "Manda un oggetto JSON.")
    out: dict = {}
    for key, value in req.items():
        if key not in STT_CLIENTS:
            raise VoiceSettingsError("field", f"Unknown field: {key}.", f"Campo sconosciuto: {key}.")
        if value not in STT_CLIENTS[key]:
            raise VoiceSettingsError(key, f"{key} is one of: {', '.join(STT_CLIENTS[key])}.", f"{key} è uno di: {', '.join(STT_CLIENTS[key])}.")
        out[key] = value
    return out


def set_stt_clients(req) -> dict:
    changes = check_stt_clients(req)
    with _lock:
        data = _read(strict=True)
        stored = data.get("stt_clients") if isinstance(data.get("stt_clients"), dict) else {}
        stored.update(changes)
        data["stt_clients"] = stored
        _write(data)
    return stt_clients()


# ---------------------------------------------------------------------------------------- the person's own words
CUSTOM_WORD_MAX = 50                    # voice/settings_bridge.py holds the same (a test compares)
_CUSTOM_WORD_DROP = re.compile(r"[<>\"'&]")


def clean_custom_word(value) -> str | None:
    """One word the speech recognition should know (a name, a product), as the service reads it, or None when it is not one: no spaces, no
    control characters, at most CUSTOM_WORD_MAX characters once <>"'& are dropped."""
    if not isinstance(value, str):
        return None
    word = _CUSTOM_WORD_DROP.sub("", value.strip())
    if not word or len(word) > CUSTOM_WORD_MAX or any(c.isspace() or ord(c) < 32 for c in word):
        return None
    return word


def custom_words() -> dict:
    """The words given to the speech recognition with every transcription (voice conversations, dictation, push to talk)."""
    stored = _read().get("custom_words")
    words = [w for w in (clean_custom_word(v) for v in stored) if w] if isinstance(stored, list) else []
    return {"words": list(dict.fromkeys(words))}


def check_custom_words(req) -> list:
    """The new list of a request {"words": [...]}, checked: the whole list replaces the stored one, a word given twice counts once."""
    if not isinstance(req, dict):
        raise VoiceSettingsError("body", "Send a JSON object.", "Manda un oggetto JSON.")
    for key in req:
        if key != "words":
            raise VoiceSettingsError("field", f"Unknown field: {key}.", f"Campo sconosciuto: {key}.")
    if not isinstance(req.get("words"), list):
        raise VoiceSettingsError("words", "words is a list of words.", "words è un elenco di parole.")
    out = []
    for value in req["words"]:
        word = clean_custom_word(value)
        if word is None:
            raise VoiceSettingsError("words", f"A word is one word without spaces, up to {CUSTOM_WORD_MAX} characters.",
                                     f"Una parola è una sola parola senza spazi, al massimo {CUSTOM_WORD_MAX} caratteri.")
        out.append(word)
    return list(dict.fromkeys(out))


def set_custom_words(req) -> dict:
    words = check_custom_words(req)
    with _lock:
        data = _read(strict=True)
        data["custom_words"] = words
        _write(data)
    return custom_words()


# ---------------------------------------------------------------------------------------- wake phrase
WAKE_DEFAULT = {"action": "off", "phrase": "Hey Shan", "owner_only": False, "generic": False, "sensitivity": 0.5, "idle_s": 30,
                "duplex": "full"}    # voice/settings_bridge.py holds the same (a test compares)
WAKE_ACTIONS = ("off", "voice", "avatar")
WAKE_PHRASE_MAX = 40
WAKE_IDLE_RANGE = (5, 600)
WAKE_DUPLEX = ("full", "half")          # full: the person can talk over the voice (with the echo canceller); half: the microphone waits for it


def wake() -> dict:
    """The wake phrase (Settings > Voice/Avatar > Common), as the voice service reads it: a missing or bad value is the default."""
    stored = _read().get("wake")
    stored = stored if isinstance(stored, dict) else {}
    try:
        return {**WAKE_DEFAULT, **check_wake(stored)}
    except VoiceSettingsError:
        return dict(WAKE_DEFAULT)


def check_wake(req) -> dict:
    """The fields of a request to change, checked; only the ones named are returned."""
    if not isinstance(req, dict):
        raise VoiceSettingsError("body", "Send a JSON object.", "Manda un oggetto JSON.")
    for key in req:
        if key not in WAKE_DEFAULT:
            raise VoiceSettingsError("field", f"Unknown field: {key}.", f"Campo sconosciuto: {key}.")
    out: dict = {}
    if "action" in req:
        if req["action"] not in WAKE_ACTIONS:
            raise VoiceSettingsError("action", f"action is one of {', '.join(WAKE_ACTIONS)}.", f"action è uno tra {', '.join(WAKE_ACTIONS)}.")
        out["action"] = req["action"]
    if "phrase" in req:
        phrase = " ".join(req["phrase"].split()) if isinstance(req["phrase"], str) else ""
        if not phrase or len(phrase) > WAKE_PHRASE_MAX:
            raise VoiceSettingsError("phrase", f"The phrase is a text of 1 to {WAKE_PHRASE_MAX} characters.",
                                     f"La frase è un testo da 1 a {WAKE_PHRASE_MAX} caratteri.")
        out["phrase"] = phrase
    for key in ("owner_only", "generic"):
        if key in req:
            if not isinstance(req[key], bool):
                raise VoiceSettingsError(key, f"{key} is true or false.", f"{key} è true o false.")
            out[key] = req[key]
    if "sensitivity" in req:
        s = req["sensitivity"]
        if isinstance(s, bool) or not isinstance(s, (int, float)) or not 0.05 <= s <= 0.95:
            raise VoiceSettingsError("sensitivity", "sensitivity is a number from 0.05 to 0.95.", "sensitivity è un numero da 0,05 a 0,95.")
        out["sensitivity"] = round(float(s), 2)
    if "idle_s" in req:
        i = req["idle_s"]
        if isinstance(i, bool) or not isinstance(i, int) or not WAKE_IDLE_RANGE[0] <= i <= WAKE_IDLE_RANGE[1]:
            raise VoiceSettingsError("idle_s", "idle_s is a whole number of seconds from 5 to 600.", "idle_s è un numero intero di secondi da 5 a 600.")
        out["idle_s"] = i
    if "duplex" in req:
        if req["duplex"] not in WAKE_DUPLEX:
            raise VoiceSettingsError("duplex", f"duplex is one of {', '.join(WAKE_DUPLEX)}.", f"duplex è uno tra {', '.join(WAKE_DUPLEX)}.")
        out["duplex"] = req["duplex"]
    return out


def set_wake(req) -> dict:
    changes = check_wake(req)
    with _lock:
        data = _read(strict=True)
        stored = data.get("wake") if isinstance(data.get("wake"), dict) else {}
        stored.update(changes)
        data["wake"] = stored
        _write(data)
    return wake()

# ---------------------------------------------------------------------------------------- the engine a voice is cloned with
CLONE_ENGINES = ("xtts", "qwen3tts", "zonos3")        # voice/settings_bridge.py holds the same list (a test compares)


def clone_engine() -> dict:
    """The engine a voice is cloned with (the avatar wizard's voice sample, a voice made from a clip): one of CLONE_ENGINES, XTTS v2 until chosen."""
    stored = _read().get("clone_engine")
    return {"engine": stored if stored in CLONE_ENGINES else CLONE_ENGINES[0], "engines": list(CLONE_ENGINES)}


def set_clone_engine(req) -> dict:
    if not isinstance(req, dict) or set(req) != {"engine"}:
        raise VoiceSettingsError("body", "Send {\"engine\": ...}.", "Manda {\"engine\": ...}.")
    if req["engine"] not in CLONE_ENGINES:
        raise VoiceSettingsError("engine", f"engine is {', '.join(CLONE_ENGINES)}.", f"engine è {', '.join(CLONE_ENGINES)}.")
    with _lock:
        data = _read(strict=True)
        data["clone_engine"] = req["engine"]
        _write(data)
    return clone_engine()


# ---------------------------------------------------------------------------------------- the settings of each speech engine
_speech_module = None


def _speech():
    """voice/callbridge/engines/speech_params.py, loaded by its file (the package it sits in starts the engines): the list of what each engine lets the person set."""
    global _speech_module
    if _speech_module is None:
        import importlib.util
        path = Path(__file__).resolve().parent.parent / "voice" / "callbridge" / "engines" / "speech_params.py"
        spec = importlib.util.spec_from_file_location("speech_params", path)
        _speech_module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_speech_module)
    return _speech_module


def _speech_entry(sp, engine: str, saved) -> dict:
    return {"id": engine, "specs": sp.specs(engine), "values": sp.effective(saved, engine), "defaults": sp.defaults(engine)}


def speech_params() -> dict:
    """Every speech engine with what can be set on it (range, default) and the values in use."""
    sp, saved = _speech(), _read().get("speech")
    return {"engines": [_speech_entry(sp, e, saved) for e in sp.engines()]}


def set_speech_params(req) -> dict:
    """{"engine": id, "values": {setting: value}}: the engine's settings as the card shows them; only what differs from the defaults is kept. Answers the engine's entry."""
    sp = _speech()
    if not isinstance(req, dict) or set(req) != {"engine", "values"}:
        raise VoiceSettingsError("body", "Send {\"engine\": ..., \"values\": {...}}.", "Manda {\"engine\": ..., \"values\": {...}}.")
    engine = req["engine"]
    if engine not in sp.engines():
        raise VoiceSettingsError("engine", f"engine is {', '.join(sp.engines())}.", f"engine è {', '.join(sp.engines())}.")
    try:
        values = sp.clean(engine, req["values"], strict=True)
    except ValueError as e:
        raise VoiceSettingsError("values", str(e), str(e)) from None
    with _lock:
        data = _read(strict=True)
        speech = dict(data.get("speech") or {})
        part = sp.changed(engine, {**sp.defaults(engine), **values})
        if part:
            speech[engine] = part
        else:
            speech.pop(engine, None)
        data["speech"] = speech
        _write(data)
    return _speech_entry(sp, engine, speech)


# ---------------------------------------------------------------------------------------- ZONOS3-Mini
# voice/settings_bridge.py holds the same bounds (a test compares)
ZONOS3_DEFAULT = {"decoder": "light", "rate": 1.0, "speed": 1.15, "clone": "embedding"}
ZONOS3_DECODERS = ("light", "full")
ZONOS3_CLONE = ("embedding", "reference")
ZONOS3_RATE = (0.7, 1.6)
ZONOS3_SPEED = (0.7, 1.5)


def _zonos3_number(value, bounds) -> float | None:
    ok = isinstance(value, (int, float)) and not isinstance(value, bool) and bounds[0] <= value <= bounds[1]
    return round(float(value), 2) if ok else None


def zonos3() -> dict:
    """ZONOS3-Mini's own settings, as the voice service reads them: the audio decoder, the model's speaking rate (a factor of each voice's
    natural one), a speed-up of the audio on top (the pitch kept) and how a voice is cloned. A missing or bad value is the default."""
    stored = _read().get("zonos3")
    stored = stored if isinstance(stored, dict) else {}
    out = dict(ZONOS3_DEFAULT)
    if stored.get("decoder") in ZONOS3_DECODERS:
        out["decoder"] = stored["decoder"]
    if stored.get("clone") in ZONOS3_CLONE:
        out["clone"] = stored["clone"]
    for key, bounds in (("rate", ZONOS3_RATE), ("speed", ZONOS3_SPEED)):
        value = _zonos3_number(stored.get(key), bounds)
        if value is not None:
            out[key] = value
    return out


def check_zonos3(req) -> dict:
    """The fields of a request to change, checked; only the ones named are returned."""
    if not isinstance(req, dict):
        raise VoiceSettingsError("body", "Send a JSON object.", "Manda un oggetto JSON.")
    out: dict = {}
    for key, value in req.items():
        if key in ("decoder", "clone"):
            allowed = ZONOS3_DECODERS if key == "decoder" else ZONOS3_CLONE
            if value not in allowed:
                raise VoiceSettingsError(key, f"{key} is {' or '.join(allowed)}.", f"{key} è {' o '.join(allowed)}.")
            out[key] = value
        elif key in ("rate", "speed"):
            bounds = ZONOS3_RATE if key == "rate" else ZONOS3_SPEED
            number = _zonos3_number(value, bounds)
            if number is None:
                raise VoiceSettingsError(key, f"{key} is a number from {bounds[0]} to {bounds[1]}.", f"{key} è un numero da {bounds[0]} a {bounds[1]}.")
            out[key] = number
        else:
            raise VoiceSettingsError("field", f"Unknown field: {key}.", f"Campo sconosciuto: {key}.")
    return out


def set_zonos3(req) -> dict:
    changes = check_zonos3(req)
    with _lock:
        data = _read(strict=True)
        stored = data.get("zonos3") if isinstance(data.get("zonos3"), dict) else {}
        stored.update(changes)
        data["zonos3"] = stored
        _write(data)
    return zonos3()
