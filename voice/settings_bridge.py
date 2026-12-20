"""TaDaMoo's voice settings (`voice.json`) turned into what the voice service uses.

The file is the one serve/voice_settings.py writes:
    {"models_dir": "<absolute path>", "services": {"<service>": {"selected": "<model id>", "device": "auto|cpu|cuda:N", "memory": "vram|ram",
                                                                  "enabled": true|false}},
     "brain": {"mode": "direct|harness", "persona": "<slug>", "workspace": "<folder>",
               "base_url": "http://127.0.0.1:<port>", "hotkeys": true|false, "effort": ""|none..max, "turn_pause_s": 0.8..5, "tts_first_s": 1..10,
               "tts_piece_max_s": 5..60},
     "telephony": {"transport": "off|auto|gsm|android", "outgoing_approval": "manual|auto", "call_intro": "ai|ai_behalf|name|none", "ai_name": "<name>",
                   "incoming_auto_answer": true|false, "on_behalf_of": "<name>", "premium_prefixes": ["+39 89", "0900"],
                   "auto_contacts_only": true|false, "android_control": "auto|adb|app", "adb_address": "<host[:port]>", "answer_after_rings": 1..10,
                   "bluetooth_radio": "|auto|<VID:PID>", "bluetooth_phone": "<AA:BB:CC:DD:EE:FF>"},
     "meetings": {"speak": true|false, "camera": true|false, "proactive": true|false, "consent_mode": "window|explicit", "consent_window_s": 20..300, "on_behalf_of": "<name>",
                  "display_name": "<name>", "virtual_mic": "<part of a device name>", "wake_phrase": "<phrase>", "autojoin": true|false, "allow_programs_join": true|false,
                  "copilot_replies": 1..6, "copilot_audio_reply": true|false, "copilot_hide_from_capture": true|false},
     "avatar": {"virtual_camera": true|false, "enhance": {"upscale": "none|basic|rtx_video", "scale": 2, "interpolate": "none|basic", "factor": 2,
                "worker_fps_cap": 0, "worker_height_cap": 0, "rtx_video_path": "<DLL>"},
                "engines": {"pc|web|android|esp32": "<engine id>"}, "resolution": {"pc|web|android|esp32": <height>}, "fps_hint": 5..60},
     "interruptions": {"enabled": true|false, "judge_timeout_ms": 200..5000, "duck_level": 0..0.9, "resume_offer": true|false,
                       "duck_min_voice_s": 0.05..2, "interrupt_min_voice_s": 0.1..3, "duck_release_s": 0.5..10, "smart_turn": true|false},
     "language": {"follow": true|false, "enabled": ["it", "en"], "threshold": 0.5..0.99, "short_s": 0.5..5, "voices": {"fr": "<voice of the selected engine>"}},
     "dictation": {"enabled": true|false, "hotkey": "alt+space"},
     "custom_words": ["Shan", "TaDaMoo"],
     "clone_engine": "xtts|qwen3tts|zonos3",
     "speech": {"<engine>": {"<setting>": <value>}},                 (engines/speech_params.json: what each speech engine lets the person set)
     "zonos3": {"decoder": "light|full", "rate": 0.7..1.6, "speed": 0.7..1.5, "clone": "embedding|reference"},
     "wake": {"action": "off|voice|avatar", "phrase": "Hey Shan", "owner_only": true|false,
              "generic": true|false, "sensitivity": 0.05..0.95, "idle_s": 5..600}}
This module reads it without importing `serve` or `tadamoo` (the service has its own interpreter). A missing, unreadable or damaged file,
or a bad value in it, gives the defaults: the service never fails because of its settings.

`overrides()` maps the choices onto callbridge `Config` fields; `helper_env()` carries the GPU number to the helper processes."""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field, replace
from pathlib import Path

from callbridge import models_store as ms
from callbridge.desktop import parse_hotkey
from callbridge.call_policy import APPROVAL_MODES, DEFAULT_PREMIUM_PREFIXES, TRANSPORT_MODES, clean_prefixes
from callbridge.meetbot import consent
from callbridge.enhance import settings as enhance_settings
from callbridge.interruption import Interruptions
from callbridge.language_follow import LanguageSettings
from voice.avatar_engines import selection as engine_selection


def _speech_params():
    """engines/speech_params.py loaded by its file: the package it sits in starts the engines, which reading a settings file must not do."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("speech_params", Path(__file__).resolve().parent / "callbridge" / "engines" / "speech_params.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


speech_params = _speech_params()

_DEVICE_RE = re.compile(r"^(auto|cpu|cuda:[0-9]{1,2})$")
BRAIN_MODES = ("direct", "harness")
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,60}$")
_CALL_PERSONA_RE = re.compile(r"^(@chat|@default|[a-z0-9][a-z0-9-]{0,60})$")


def _default_persona(value) -> dict:
    """The default personality of calls ({"name", "engine", "voice"}), each part text of a sensible length; a missing part is empty."""
    d = value if isinstance(value, dict) else {}
    return {"name": _text(d.get("name"), 60), "engine": _text(d.get("engine"), 40), "voice": _text(d.get("voice"), 80)}
_BASE_URL_RE = re.compile(r"^http://(?:127\.0\.0\.1|localhost|\[::1\]):[0-9]{1,5}/?$")
MEMORY = ("vram", "ram")
# Config field prefix of each TTS engine's (device, memory) pair.
_TTS_KEYS = {"kokoro": "tts", "piper": "piper", "xtts": "xtts",
             "qwen3tts": "qwen3tts", "orpheus": "orpheus", "dia": "dia", "zonos3": "zonos3"}
CLONE_ENGINES = ("xtts", "qwen3tts", "zonos3")        # the engines a voice can be cloned with (engines/catalog.py)
ZONOS3_DECODERS = ("light", "full")
ZONOS3_CLONE = ("embedding", "reference")
ZONOS3_RATE = (0.7, 1.6)
ZONOS3_SPEED = (0.7, 1.5)


@dataclass(frozen=True)
class Choice:
    service: str
    model: str            # the catalog id, "" when the service has none
    device: str           # auto | cpu | cuda:N
    memory: str           # vram | ram
    enabled: bool | None = None   # the stored boolean, None when the file has none (see is_enabled)
    load: str = "at_load"         # at_load | on_request: the avatar loads when asked for (serve/voice_loader.py), the others with the Loader's Load

    @property
    def engine(self) -> str:
        return ms.MODELS[self.model][1] if self.model in ms.MODELS else ""

    @property
    def cuda_index(self) -> int | None:
        return int(self.device[5:]) if self.device.startswith("cuda:") else None

    @property
    def on_cpu(self) -> bool:
        return self.device == "cpu" or self.memory == "ram"


@dataclass(frozen=True)
class Brain:
    """How the voice talks to TaDaMoo: which brain answers by default, as which personality, and where the server is. The permission level of
    the voice is the server's own: it applies it to every turn the voice sends."""
    mode: str = "direct"
    persona: str = ""
    workspace: str = ""
    base_url: str = ""          # TaDaMoo's address on this PC; "" keeps the config's default
    hotkeys: bool = False       # whether the service registers the global push-to-talk hotkeys
    archives: tuple = ()        # ids of the knowledge archives the avatar and the voice chat draw on
    turn_pause_s: float = 1.5   # half duplex: silence after the person's speech before the text goes to the brain
    tts_first_s: float = 3.0    # half duplex: the first TTS piece, in seconds of speech
    tts_piece_max_s: float = 30.0   # half duplex: the longest a later TTS piece grows
    effort: str = ""            # how long the model thinks before a spoken answer; "" = the model's own default


@dataclass(frozen=True)
class Telephony:
    """How calls are placed and answered. Everything starts off or on the careful side: telephony off, the agent's calls asked, the AI
    said first, no call answered by itself."""
    transport: str = "off"
    outgoing_approval: str = "manual"
    ai_disclosure_on_start: bool = True
    incoming_auto_answer: bool = False
    on_behalf_of: str = ""
    premium_prefixes: tuple = DEFAULT_PREMIUM_PREFIXES      # numbers the agent and programs never call
    auto_contacts_only: bool = False                        # `auto` approval only for the numbers of the Contacts tab
    archives: tuple = ()                                    # ids of the knowledge archives a call may draw on
    android_control: str = "auto"                           # adb when it sees the phone, else the control app; or adb, or app
    adb_address: str = ""                                   # host[:port] of the phone for adb over the network (Wi-Fi or Tailscale)
    bluetooth_radio: str = "auto"                           # the dedicated USB Bluetooth radio that carries the phone line: "" off, auto (the default), or VID:PID; adb is the fallback
    bluetooth_phone: str = ""                               # the phone's Bluetooth address, for a radio that connects to it by itself
    answer_after_rings: int = 4                             # an incoming call is answered by the assistant when the person has not answered by this ring
    call_intro: str = "ai_behalf"                           # what a call says first: its name and that it is an AI (ai), also for whom it calls (ai_behalf), only its name (name), nothing (none)
    ai_name: str = ""                                       # the name a call gives for the assistant; empty = the personality's


@dataclass(frozen=True)
class Meetings:
    """How the meeting bot and the copilot behave. Everything starts on the careful side: the bot does not speak, answers only when addressed, asks for
    consent with a window, and the calendar does not join by itself."""
    speak: bool = False
    camera: bool = False
    proactive: bool = False
    consent_mode: str = "window"
    consent_window_s: int = consent.WINDOW_DEFAULT_S
    on_behalf_of: str = ""
    display_name: str = "TaDaMoo AI assistant"
    virtual_mic: str = ""
    wake_phrase: str = ""
    autojoin: bool = False
    copilot_replies: int = 3
    copilot_audio_reply: bool = False
    copilot_hide_from_capture: bool = True
    archives: tuple = ()                # ids of the knowledge archives a meeting draws on unless its plan item names others
    copilot_archives: tuple = ()        # ids of the knowledge archives the copilot's suggestions draw on
    private_output: str = ""            # part of the name of an output device only the person hears (headphones): where an archive that asks by voice asks
    copilot_context: str = ""           # what the person wrote about the call, at the head of the copilot's prompts
    copilot_hear_me: bool = True        # the person's microphone heard for the thread of the call


@dataclass(frozen=True)
class Avatar:
    """What the person chose about the avatar's output besides the browser: the virtual camera, off until they turn it on, and the acceleration of
    the video (everything off until they turn it on)."""
    virtual_camera: bool = False
    enhance: enhance_settings.EnhanceSettings = enhance_settings.EnhanceSettings()
    engines: engine_selection.Selection = engine_selection.parse(None)


@dataclass(frozen=True)
class Dictation:
    """The global dictation hotkey (hold to record, release to transcribe and paste)."""
    enabled: bool = True
    hotkey: str = "alt+space"


CUSTOM_WORD_MAX = 50        # serve/voice_settings.py holds the same (a test compares)
_CUSTOM_WORD_DROP = re.compile(r"[<>\"'&]")
WAKE_ACTIONS = ("off", "voice", "avatar")
WAKE_PHRASE_MAX = 40
WAKE_IDLE_RANGE = (5, 600)
WAKE_DUPLEX = ("full", "half")
BRAIN_EFFORTS = ("", "none", "minimal", "low", "medium", "high", "xhigh", "max")      # serve/voice_settings.py holds the same (a test compares)
BRAIN_SECONDS = {"turn_pause_s": (0.8, 5.0), "tts_first_s": (1.0, 10.0), "tts_piece_max_s": (5.0, 60.0)}      # in Brain's field order


@dataclass(frozen=True)
class Wake:
    """The phrase that opens a voice session by itself (voice/callbridge/wakeword): what it opens, the phrase, whether only the owner's voice
    counts, whether synthetic voices join the training, how readily it fires, and whether the session it opens lets the person talk over
    the voice (full) or mutes the microphone while the voice speaks (half)."""
    action: str = "off"
    phrase: str = "Hey Shan"
    owner_only: bool = False
    generic: bool = False
    sensitivity: float = 0.5
    idle_s: int = 30
    duplex: str = "full"


def hotkey_ok(value) -> bool:
    """A hotkey the desktop layer knows, with a modifier (or an F key): a bare letter would swallow typing."""
    if not isinstance(value, str) or len(value) > 40:
        return False
    mods, key = parse_hotkey(value)
    keys = [t for t in value.lower().replace(" ", "").split("+") if t and t not in ("alt", "ctrl", "control", "shift", "win", "super", "meta")]
    return len(keys) == 1 and key is not None and (bool(mods) or re.fullmatch(r"f\d+", key) is not None)


@dataclass(frozen=True)
class Calls:
    """What a phone call changes of the Voice's settings (serve/voice_calls.py writes it as `calls`): `overrides` are the Config's own field names, only for
    what was chosen for calls."""
    overrides: dict = field(default_factory=dict)
    voice: str = ""
    voice_engine: str = ""
    duplex: str = ""
    closing_seconds: int = 10
    cloud_tts: str = ""             # the providers of Models > Providers that speak and listen for any session that chooses the cloud
    cloud_stt: str = ""
    persona: str = "@chat"          # the personality calls speak as: "@chat" the voice chat's, "@default" the default one of calls, or the slug of one
    default_persona: dict = field(default_factory=dict)       # the default personality of calls: {"name", "engine", "voice"}
    speak_first: str = "agent"      # who speaks first on a call we place: "agent" greets as soon as the other side answers, "callee" waits to be spoken to

    @classmethod
    def parse(cls, stored, cloud=None) -> "Calls":
        s = stored if isinstance(stored, dict) else {}
        brain = s.get("brain") if isinstance(s.get("brain"), dict) else {}
        voice = s.get("voice") if isinstance(s.get("voice"), dict) else {}
        out: dict = {}
        if brain.get("mode") in ("direct", "harness"):
            out["brain_mode"] = brain["mode"]
        if brain.get("effort") in ("none", "minimal", "low", "medium", "high", "xhigh", "max"):
            out["brain_effort"] = brain["effort"]
        if isinstance(brain.get("tools"), list):
            tools = tuple(t for t in ("calendar",) if t in brain["tools"])
            if tools:
                out["brain_tools"] = tools
        if isinstance(s.get("interruptions"), dict):
            i = Interruptions.parse(s["interruptions"])
            out.update(interruptions_enabled=i.enabled, interruption_judge_timeout_ms=i.judge_timeout_ms, interruption_duck_level=i.duck_level,
                       interruption_resume_offer=i.resume_offer, duck_min_voice_s=i.duck_min_voice_s, interrupt_min_voice_s=i.interrupt_min_voice_s,
                       duck_release_s=i.duck_release_s, smart_turn_enabled=i.smart_turn)
        if isinstance(s.get("language"), dict):
            lang = LanguageSettings.parse(s["language"])
            out.update(language_follow=lang.follow, language_enabled=list(lang.enabled), language_threshold=lang.threshold, language_short_s=lang.short_s,
                       language_voices=dict(lang.voices))
        if s.get("listen") == "cloud":
            out["stt_cloud"] = True
        seconds = s.get("closing_seconds")
        cloud = cloud if isinstance(cloud, dict) else {}
        return cls(out, _text(voice.get("name"), 80), _text(voice.get("engine"), 40), s["duplex"] if s.get("duplex") in ("full", "half") else "",
                   seconds if isinstance(seconds, int) and not isinstance(seconds, bool) and 3 <= seconds <= 60 else 10,
                   _text(cloud.get("tts"), 64), _text(cloud.get("stt"), 64),
                   s["persona"] if isinstance(s.get("persona"), str) and _CALL_PERSONA_RE.match(s["persona"]) else "@chat",
                   _default_persona(s.get("default_persona")),
                   "callee" if s.get("speak_first") == "callee" else "agent")


@dataclass(frozen=True)
class Settings:
    models_dir: str
    services: dict[str, Choice]
    brain: Brain = Brain()
    telephony: Telephony = Telephony()
    audit_file: str = ""
    avatar: Avatar = Avatar()
    avatars_dir: str = ""
    meetings: Meetings = Meetings()
    meetings_audit_file: str = ""
    interruptions: Interruptions = Interruptions()
    language: LanguageSettings = LanguageSettings()
    dictation: Dictation = Dictation()
    wake: Wake = Wake()
    venvs_dir: str = ""
    avatar_python: str = ""
    custom_words: tuple = ()        # the person's own words, given to the speech recognition with every transcription
    zonos3: "Zonos3" = None         # ZONOS3-Mini's own settings (None: the defaults)
    clone_engine: str = "xtts"      # the engine a voice is cloned with: one of CLONE_ENGINES
    speech: dict = field(default_factory=dict)         # engine -> its settings that differ from the defaults (engines/speech_params.json)
    calls: Calls = Calls()          # what a phone call changes of the above


def _read(path) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, TypeError):
        return {}
    return data if isinstance(data, dict) else {}


def _choice(service: str, stored) -> Choice:
    stored = stored if isinstance(stored, dict) else {}
    model = stored.get("selected")
    if not (isinstance(model, str) and model in ms.MODELS and ms.MODELS[model][0] == service):
        model = ms.DEFAULTS.get(service, "")
    device, memory = stored.get("device"), stored.get("memory")
    if not (isinstance(device, str) and _DEVICE_RE.match(device)):
        device = "cpu" if service in ms.CPU_SERVICES else "auto"
    if memory not in MEMORY:
        memory = "ram" if device == "cpu" else "vram"
    if device == "cpu" and memory == "vram":
        memory = "ram"
    enabled = stored.get("enabled")
    load = stored.get("load")
    if load not in ("at_load", "on_request"):
        load = "on_request" if service == "avatar" else "at_load"
    return Choice(service, model, device, memory, enabled if isinstance(enabled, bool) else None, "at_load" if service != "avatar" else load)


def _brain(stored) -> Brain:
    stored = stored if isinstance(stored, dict) else {}
    mode, persona = stored.get("mode"), stored.get("persona")
    workspace, base_url, hotkeys = stored.get("workspace"), stored.get("base_url"), stored.get("hotkeys")
    return Brain(mode if mode in BRAIN_MODES else "direct",
                 persona if isinstance(persona, str) and _SLUG_RE.match(persona) else "",
                 workspace if isinstance(workspace, str) and os.path.isabs(workspace) else "",
                 base_url.rstrip("/") if isinstance(base_url, str) and _BASE_URL_RE.match(base_url) else "",
                 hotkeys is True, archive_ids(stored.get("archives")),
                 *(_seconds(key, stored.get(key)) for key in BRAIN_SECONDS),
                 stored.get("effort") if stored.get("effort") in BRAIN_EFFORTS else "")


def _seconds(key: str, value) -> float:
    lo, hi = BRAIN_SECONDS[key]
    ok = isinstance(value, (int, float)) and not isinstance(value, bool) and lo <= value <= hi
    return round(float(value), 1) if ok else getattr(Brain, key)


def archive_ids(values) -> tuple:
    """The valid archive ids of a list, without repeats (the same rule as serve/voice_settings.py)."""
    ok = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
    return tuple(dict.fromkeys(v for v in values if isinstance(v, str) and ok.match(v)))[:20] if isinstance(values, list) else ()


INTRO_MODES = ("ai", "ai_behalf", "name", "none")


def _telephony(stored) -> Telephony:
    stored = stored if isinstance(stored, dict) else {}
    transport, approval, who = stored.get("transport"), stored.get("outgoing_approval"), stored.get("on_behalf_of")
    intro = stored.get("call_intro")
    if intro not in INTRO_MODES:
        intro = "none" if stored.get("ai_disclosure_on_start") is False else "ai_behalf"      # a file from before the choice has only the old switch
    return Telephony(transport if transport in TRANSPORT_MODES else "off",
                     approval if approval in APPROVAL_MODES else "manual",
                     intro in ("ai", "ai_behalf"),
                     stored.get("incoming_auto_answer") is True,
                     who.strip()[:80] if isinstance(who, str) and not any(ord(c) < 32 for c in who) else "",
                     tuple(clean_prefixes(stored["premium_prefixes"])) if isinstance(stored.get("premium_prefixes"), list) else DEFAULT_PREMIUM_PREFIXES,
                     stored.get("auto_contacts_only") is True, archive_ids(stored.get("archives")),
                     stored.get("android_control") if stored.get("android_control") in ("auto", "adb", "app") else "auto",
                     _text(stored.get("adb_address"), 80),
                     _text(stored.get("bluetooth_radio"), 16, "auto") if isinstance(stored.get("bluetooth_radio"), str) else "auto", _text(stored.get("bluetooth_phone"), 17),
                     stored["answer_after_rings"] if type(stored.get("answer_after_rings")) is int and 1 <= stored["answer_after_rings"] <= 10 else 4,
                     call_intro=intro, ai_name=_text(stored.get("ai_name"), 80))


def _text(value, limit: int, default: str = "") -> str:
    return value.strip()[:limit] if isinstance(value, str) and not any(ord(c) < 32 for c in value) else default


def _lines(value, limit: int) -> str:
    return value.strip()[:limit] if isinstance(value, str) and not any(ord(c) < 32 and c not in "\t\r\n" for c in value) else ""


def _meetings(stored) -> Meetings:
    stored = stored if isinstance(stored, dict) else {}
    replies = stored.get("copilot_replies")
    return Meetings(stored.get("speak") is True, stored.get("camera") is True, stored.get("proactive") is True,
                    stored.get("consent_mode") if stored.get("consent_mode") in consent.MODES else "window", consent.window_of(stored.get("consent_window_s")),
                    _text(stored.get("on_behalf_of"), 80), _text(stored.get("display_name"), 40, Meetings.display_name) or Meetings.display_name,
                    _text(stored.get("virtual_mic"), 80), _text(stored.get("wake_phrase"), 40), stored.get("autojoin") is True,
                    replies if isinstance(replies, int) and not isinstance(replies, bool) and 1 <= replies <= 6 else 3,
                    stored.get("copilot_audio_reply") is True, stored.get("copilot_hide_from_capture") is not False,
                    archive_ids(stored.get("archives")), archive_ids(stored.get("copilot_archives")), _text(stored.get("private_output"), 80),
                    _lines(stored.get("copilot_context"), 20000), stored.get("copilot_hear_me") is not False)


def _avatar(stored) -> Avatar:
    stored = stored if isinstance(stored, dict) else {}
    return Avatar(stored.get("virtual_camera") is True, enhance_settings.parse(stored.get("enhance")), engine_selection.parse(stored))


def _dictation(stored) -> Dictation:
    stored = stored if isinstance(stored, dict) else {}
    hotkey = stored.get("hotkey")
    return Dictation(stored.get("enabled") is not False, hotkey.strip().lower() if hotkey_ok(hotkey) else Dictation.hotkey)


def custom_words(stored) -> tuple:
    """The valid words of the list, without repeats (the same rule as serve/voice_settings.py): one word, no spaces, at most CUSTOM_WORD_MAX
    characters once <>"'& are dropped."""
    if not isinstance(stored, list):
        return ()
    out = []
    for value in stored:
        word = _CUSTOM_WORD_DROP.sub("", value.strip()) if isinstance(value, str) else ""
        if word and len(word) <= CUSTOM_WORD_MAX and not any(c.isspace() or ord(c) < 32 for c in word):
            out.append(word)
    return tuple(dict.fromkeys(out))


@dataclass(frozen=True)
class Zonos3:
    decoder: str = "light"
    rate: float = 1.0
    speed: float = 1.15
    clone: str = "embedding"

    @classmethod
    def parse(cls, stored) -> "Zonos3":
        stored = stored if isinstance(stored, dict) else {}

        def number(key, bounds, default):
            v = stored.get(key)
            ok = isinstance(v, (int, float)) and not isinstance(v, bool) and bounds[0] <= v <= bounds[1]
            return round(float(v), 2) if ok else default
        return cls(stored["decoder"] if stored.get("decoder") in ZONOS3_DECODERS else cls.decoder, number("rate", ZONOS3_RATE, cls.rate),
                   number("speed", ZONOS3_SPEED, cls.speed), stored["clone"] if stored.get("clone") in ZONOS3_CLONE else cls.clone)


def _wake(stored) -> Wake:
    stored = stored if isinstance(stored, dict) else {}
    action = stored.get("action") if stored.get("action") in WAKE_ACTIONS else Wake.action
    phrase = stored.get("phrase")
    phrase = " ".join(phrase.split()) if isinstance(phrase, str) and 0 < len(phrase.strip()) <= WAKE_PHRASE_MAX else Wake.phrase
    s = stored.get("sensitivity")
    sensitivity = float(s) if isinstance(s, (int, float)) and not isinstance(s, bool) and 0.05 <= s <= 0.95 else Wake.sensitivity
    i = stored.get("idle_s")
    idle_s = int(i) if isinstance(i, int) and not isinstance(i, bool) and WAKE_IDLE_RANGE[0] <= i <= WAKE_IDLE_RANGE[1] else Wake.idle_s
    duplex = stored.get("duplex") if stored.get("duplex") in WAKE_DUPLEX else Wake.duplex
    return Wake(action, phrase, stored.get("owner_only") is True, stored.get("generic") is True, sensitivity, idle_s, duplex)


def load(path, default_models_dir: str = "") -> Settings:
    """The settings in `path`; a value that is missing or invalid takes its default.

    The models folder is the file's `models_dir` when it is an absolute path, else `default_models_dir`, else `voice-models` next to the file."""
    data = _read(path)
    chosen = data.get("models_dir")
    if isinstance(chosen, str) and os.path.isabs(chosen):
        models_dir = chosen
    else:
        models_dir = default_models_dir or str(Path(path).resolve().parent / "voice-models")
    stored = data.get("services") if isinstance(data.get("services"), dict) else {}
    venvs = data.get("venvs_dir")
    venvs_dir = venvs if isinstance(venvs, str) and os.path.isabs(venvs) else ""
    av_py = data.get("avatar_python")
    avatar_python = av_py if isinstance(av_py, str) and os.path.isabs(av_py) else ""
    settings = Settings(models_dir, {s: _choice(s, stored.get(s)) for s in ms.SERVICES}, _brain(data.get("brain")), _telephony(data.get("telephony")),
                    str(Path(path).resolve().parent / "call-audit.jsonl"), _avatar(data.get("avatar")),
                    str(Path(path).resolve().parent / "voice" / "avatars"),
                    _meetings(data.get("meetings")), str(Path(path).resolve().parent / "meetings-audit.jsonl"), Interruptions.parse(data.get("interruptions")),
                    LanguageSettings.parse(data.get("language")), _dictation(data.get("dictation")), _wake(data.get("wake")), venvs_dir, avatar_python,
                    custom_words(data.get("custom_words")), Zonos3.parse(data.get("zonos3")),
                    data["clone_engine"] if data.get("clone_engine") in CLONE_ENGINES else Settings.clone_engine,
                    speech_params.clean_all(data.get("speech")))
    return replace(settings, calls=Calls.parse(data.get("calls"), data.get("cloud_speech")))


def is_enabled(choice: Choice, models_dir: str) -> bool:
    """Whether the function is loaded with the others: the stored boolean, else on for an installed STT only (read when asked, so a model
    installed after the file was read counts)."""
    if choice.enabled is not None:
        return choice.enabled
    return choice.service == "stt" and ms.is_installed(choice.model, models_dir)


def _config_device(choice: Choice) -> str:
    return "cpu" if choice.on_cpu else "cuda"


def _config_memory(choice: Choice) -> str:
    return "shared" if choice.memory == "ram" else "dedicated"


def overrides(settings: Settings) -> dict:
    """The `Config` fields these settings set. Only fields that exist in `Config` are used by the caller."""
    root = settings.models_dir
    out: dict = {}
    stt = settings.services["stt"]
    if stt.model in ms.MODELS:
        if ms.MODELS[stt.model][1] == "cohere":
            out["stt_engine"] = "cohere"
            out["stt_cohere_model"] = "nano" if stt.model.endswith("-nano") else "2b"
        else:
            out["stt_engine"] = "whisper"
            out["stt_model"] = stt.model.removeprefix("whisper-")
    out["stt_device"], out["stt_gpu_memory"] = _config_device(stt), _config_memory(stt)
    tts = settings.services["tts"]
    if tts.engine in _TTS_KEYS:
        out["tts_engine"] = tts.engine
        prefix = _TTS_KEYS[tts.engine]
        out[f"{prefix}_device"], out[f"{prefix}_gpu_memory"] = _config_device(tts), _config_memory(tts)
        if tts.engine == "qwen3tts":
            out["qwen3tts_size"] = tts.model.removeprefix("qwen3tts-").upper()
    if settings.venvs_dir:
        out["tts_venvs_dir"] = settings.venvs_dir
    if settings.avatar_python:
        out["avatar_python"] = settings.avatar_python
    out["kokoro_model_dir"] = ms.folder("tts", "kokoro", root)
    out["piper_model_dir"] = ms.folder("tts", "piper", root)
    out["diarization_model_dir"] = ms.folder("diarization", "sherpa-diarization", root)
    dia = settings.services["diarization"]
    out["diarization_device"] = _config_device(dia)
    vad = ms.folder("vad", "silero-vad-v4", root)
    out["stt_vad_model"] = os.path.join(vad, "silero_vad_v4.onnx")
    b = settings.brain
    out["brain_mode"], out["brain_persona"], out["brain_workspace"] = b.mode, b.persona, b.workspace
    out["brain_archives"] = b.archives
    out["ptt_turn_pause_s"], out["tts_first_piece_s"], out["tts_piece_max_s"] = b.turn_pause_s, b.tts_first_s, b.tts_piece_max_s
    out["brain_effort"] = b.effort
    if b.base_url:
        out["tadamoo_base_url"] = b.base_url
    t = settings.telephony
    out["call_transport"], out["outgoing_approval"], out["ai_disclosure_on_start"] = t.transport, t.outgoing_approval, t.ai_disclosure_on_start
    out["incoming_auto_answer"], out["call_on_behalf_of"], out["call_audit_file"] = t.incoming_auto_answer, t.on_behalf_of, settings.audit_file
    out["call_premium_prefixes"], out["call_auto_contacts_only"] = list(t.premium_prefixes), t.auto_contacts_only
    out["call_intro"], out["call_ai_name"] = t.call_intro, t.ai_name
    out["calls_archives"] = t.archives
    out["phone_control"], out["phone_adb_address"] = t.android_control, t.adb_address
    out["bt_radio"], out["bt_phone_address"] = t.bluetooth_radio, t.bluetooth_phone
    out["incoming_answer_after_rings"] = t.answer_after_rings
    c = settings.calls
    out["call_overrides"], out["call_voice"], out["call_voice_engine"], out["call_duplex"], out["call_closing_s"] = dict(c.overrides), c.voice, c.voice_engine, c.duplex, c.closing_seconds
    out["cloud_tts_provider"], out["cloud_stt_provider"] = c.cloud_tts, c.cloud_stt
    out["call_persona"], out["call_default_persona"], out["call_speak_first"] = c.persona, dict(c.default_persona), c.speak_first
    if settings.audit_file:
        out["call_log_file"] = os.path.join(os.path.dirname(settings.audit_file), "calls.jsonl")           # the log of calls, next to the audit
        out["call_instructions_file"] = os.path.join(os.path.dirname(settings.audit_file), "call-instructions.json")
        radio_dir = os.path.join(os.path.dirname(settings.audit_file), "bluetooth")             # the radio's own folder in the app's data
        out["bt_keys_file"] = os.path.join(radio_dir, "keys.json")                              # its pairing with the phone
        out["bt_firmware_dir"] = os.path.join(radio_dir, "firmware")                            # the firmware file its chip needs
    out["avatar_enabled"] = is_enabled(settings.services["avatar"], root)
    out["avatar_preload"] = out["avatar_enabled"] and settings.services["avatar"].load != "on_request"       # the worker starts with the function, unless it loads when asked for
    out["avatar_virtual_camera"], out["avatars_dir"] = settings.avatar.virtual_camera, settings.avatars_dir
    out["avatar_enhance"] = settings.avatar.enhance.as_dict()
    out["avatar_engines"], out["avatar_resolution"] = dict(settings.avatar.engines.engines), dict(settings.avatar.engines.resolution)
    out["avatar_fps_hint"] = settings.avatar.engines.fps_hint
    i = settings.interruptions
    out.update(interruptions_enabled=i.enabled, interruption_judge_timeout_ms=i.judge_timeout_ms, interruption_duck_level=i.duck_level,
               interruption_resume_offer=i.resume_offer, duck_min_voice_s=i.duck_min_voice_s, interrupt_min_voice_s=i.interrupt_min_voice_s,
               duck_release_s=i.duck_release_s, smart_turn_enabled=i.smart_turn)
    lang = settings.language
    out.update(language_follow=lang.follow, language_enabled=list(lang.enabled), language_threshold=lang.threshold, language_short_s=lang.short_s,
               language_voices=dict(lang.voices))
    out.update(dictation_enabled=settings.dictation.enabled, dictation_hotkey=settings.dictation.hotkey)
    out["stt_custom_words"] = settings.custom_words
    z = settings.zonos3 or Zonos3()
    out.update(zonos3_decoder=z.decoder, zonos3_rate=z.rate, zonos3_speed=z.speed, zonos3_clone=z.clone)
    out["clone_engine"] = settings.clone_engine
    out["speech_params"] = settings.speech
    w = settings.wake
    out.update(wake_action=w.action, wake_phrase=w.phrase, wake_owner_only=w.owner_only, wake_generic=w.generic, wake_sensitivity=w.sensitivity,
               wake_idle_s=w.idle_s, wake_duplex=w.duplex)
    m = settings.meetings
    out.update(meetings_speak=m.speak, meetings_camera=m.camera, meetings_proactive=m.proactive, meetings_consent_mode=m.consent_mode, meetings_consent_window_s=m.consent_window_s,
               meetings_on_behalf_of=m.on_behalf_of, meetings_display_name=m.display_name, meetings_virtual_mic=m.virtual_mic, meetings_wake_phrase=m.wake_phrase,
               meetings_autojoin=m.autojoin, meetings_audit_file=settings.meetings_audit_file, copilot_num_responses=m.copilot_replies,
               copilot_audio_reply=m.copilot_audio_reply, copilot_hide_from_capture=m.copilot_hide_from_capture,
               meetings_archives=m.archives, copilot_archives=m.copilot_archives, meetings_private_output=m.private_output,
               copilot_context=m.copilot_context, copilot_hear_me=m.copilot_hear_me)
    return out


def helper_env(settings: Settings) -> dict[str, dict[str, str]]:
    """Per service, the variables its helper processes get: the GPU the person chose (the helper then sees that GPU as cuda:0)."""
    env: dict[str, dict[str, str]] = {}
    for service, choice in settings.services.items():
        if choice.cuda_index is not None and not choice.on_cpu:
            env[service] = {"CUDA_VISIBLE_DEVICES": str(choice.cuda_index)}
    return env


_TTS_FIELDS = ("tts_engine", "qwen3tts_size", "zonos3_decoder", "zonos3_rate", "zonos3_speed", "kokoro_model_dir", "piper_model_dir")


def tts_snapshot(config) -> dict:
    """What decides how the TTS engines run: the chosen engine, each engine's placement, the model folders and the GPU the helpers get."""
    snap = {k: getattr(config, k, None) for k in _TTS_FIELDS}
    for engine, prefix in _TTS_KEYS.items():
        snap[engine] = (getattr(config, f"{prefix}_device", None), getattr(config, f"{prefix}_gpu_memory", None))
    snap["gpu"] = dict(ms._service_env.get("tts", {}))
    return snap


def tts_changes(before: dict, after: dict) -> tuple[set | None, bool]:
    """(the engines whose settings changed, None for all of them; whether the GPU of the helpers changed)."""
    if before["gpu"] != after["gpu"]:
        return None, True
    if before["kokoro_model_dir"] != after["kokoro_model_dir"] or before["piper_model_dir"] != after["piper_model_dir"]:
        return None, False
    changed = {e for e in _TTS_KEYS if before[e] != after[e]}
    if before["qwen3tts_size"] != after["qwen3tts_size"]:
        changed.add("qwen3tts")
    if any(before[k] != after[k] for k in ("zonos3_decoder", "zonos3_rate", "zonos3_speed")):
        changed.add("zonos3")                     # the helper reads them when it starts
    return changed, False


def apply(config, settings: Settings) -> dict:
    """Set the overrides on a `Config` (only the fields it has) and give the helper processes their environment; returns what was set."""
    applied = {k: v for k, v in overrides(settings).items() if hasattr(config, k)}
    for k, v in applied.items():
        setattr(config, k, v)
    os.environ[ms.ROOT_ENV] = settings.models_dir
    for service in ms.SERVICES:
        ms.set_service_env(service, {})
    for service, env in helper_env(settings).items():
        ms.set_service_env(service, env)
    return applied
