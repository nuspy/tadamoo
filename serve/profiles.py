"""Saved configurations, shared by the web UI, the desktop app and the start scripts: named load profiles (the
Loader's engine fields, the port and, when saved with one, the model file) and named inference presets (the chat
settings). The load profiles live in `profiles.json` and the inference presets in `presets.json`, both in the user's data
folder (serve/userdata.py, outside the repository); a preset is moved between PCs by copying its file. "Valori sicuri" is a
built-in load profile: it cannot be changed or deleted and it keeps the model the config file has. The default load
profile is the one chosen (Make default), else "Machine Default" once the configuration wizard has saved it, else
Valori sicuri; a client's chat follows "Machine Default" the same way until it picks another preset.

    python -m serve.profiles list
    python -m serve.profiles apply NAME --config tadamoo_config.json [--model FILE.basalt]   # write NAME into the file
    python -m serve.profiles default
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import sys
import tempfile
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from serve import hardware, lang, loader, settings  # noqa: E402
from tadamoo import function_levels  # noqa: E402

SAFE_NAME = "Valori sicuri"
MACHINE_NAME = "Machine Default"        # the configuration wizard's load profile and inference preset
MACHINE_ID = "machine-default"          # the id of the inference preset of that name, the same on every PC
KINDS = ("load", "inference")
NAME_MAX = 60
DEFAULT_PORT = 7232
_lock = threading.Lock()
LOAD_FIELDS = [f"{s}.{k}" for s, k in settings.LOADER_FIELDS]
# the chat settings a preset keeps (serve/web/chatset.js)
INFERENCE_KEYS = ("system", "stop", "policy", "threshold", "effort", "temperature", "top_p", "top_k", "min_p",
                  "repetition_penalty", "presence_penalty", "frequency_penalty", "penalty_last_n", "seed",
                  "reasoning_budget_tokens", "max_tokens", "format", "schema", "schema_name", "retries", "context_patterns", "end_turn_bias", "max_turns", "max_answer_tokens", "auto_continue", "words_per_token", "show_reasoning", "show_tooling",
                  "abstract_on", "abstract_keep", "code_keep", "cold_tools", "frequent_tools", "code_mode", "billion_on", "billion_compress", "billion_port", "images", "charts", "autonomy",
                  "darkweb", "darkweb_search", "darkweb_read", "darkweb_navigation", "darkweb_watches", "darkweb_leaks",
                  "reader_override", "browser_override", *function_levels.keys())
AUTONOMY_LEVELS = ("plan", "read_only", "default", "auto")
VISUAL_LEVELS = ("very_low", "low", "normal", "high", "very_high", "highest")


def path() -> Path:
    from serve import userdata
    return userdata.path("profiles.json")


def presets_path() -> Path:
    from serve import userdata
    return userdata.path("presets.json")


def _json_file(p: Path) -> dict:
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _read() -> dict:
    data = _json_file(path())
    saved = _json_file(presets_path()).get("presets")
    data["inference"] = saved if isinstance(saved, dict) else {}
    for name, preset in data["inference"].items():
        if isinstance(preset, dict):
            preset.setdefault("id", preset_id(name))
            preset.setdefault("version", 1)
    if not isinstance(data.get("load"), dict):
        data["load"] = {}
    if not isinstance(data.get("default"), str):
        data["default"] = None                          # none chosen: default_of() picks one
    for p in data["load"].values():
        if isinstance(p, dict) and isinstance(p.get("values"), dict) and not p.get("engine"):
            p["values"] = settings.migrate_values({k: v for k, v in p["values"].items() if k not in settings.REMOVED_KEYS})
            if isinstance(p["values"].get("server.answer-room"), bool):      # a profile saved when the setting was a switch: on is auto, off is none
                p["values"]["server.answer-room"] = "auto" if p["values"]["server.answer-room"] else 0
    return data


def preset_id(name: str) -> str:
    """The id of a preset saved before presets had one: fixed by its name, so every read gives the same id until the next write keeps it."""
    return MACHINE_ID if name == MACHINE_NAME else "p-" + hashlib.sha1(name.encode("utf-8")).hexdigest()[:10]


def inference_by_id(data: dict, ident) -> tuple[str, dict] | None:
    """The inference preset with this id, as (name, preset), or None."""
    for name, preset in data["inference"].items():
        if isinstance(preset, dict) and preset.get("id") == ident:
            return name, preset
    return None


def default_of(data: dict) -> str:
    """The default load profile: the one chosen (Make default, or the wizard), else Machine Default when the wizard
    has saved one, else Valori sicuri."""
    chosen = data.get("default")
    if chosen == SAFE_NAME or chosen in data["load"]:
        return chosen
    return MACHINE_NAME if MACHINE_NAME in data["load"] else SAFE_NAME


def inference_default(data: dict) -> str | None:
    """The inference preset a client follows until it picks another: Machine Default when it exists, else none (the
    model's own defaults)."""
    return MACHINE_NAME if MACHINE_NAME in data["inference"] else None


def _write_file(p: Path, content: dict) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=p.parent, prefix=p.stem + ".", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
        json.dump(content, f, indent=2, ensure_ascii=False)
    os.replace(tmp, p)


def _write(data: dict, kind: str | None = None) -> None:
    """Writes the load profiles and/or the inference presets (each its own file); no kind writes both."""
    if kind in (None, "inference") and (kind == "inference" or data["inference"]):
        _write_file(presets_path(), {"format": "tadamoo-presets", "version": 2, "presets": data["inference"]})
    if kind in (None, "load"):
        _write_file(path(), {k: v for k, v in data.items() if k != "inference"})


def safe_values(port: int = DEFAULT_PORT, facts: dict | None = None, system: dict | None = None,
                holds: dict | None = None, holds_vram: int = 0) -> dict:
    """Valori sicuri for this PC now and the model (`facts`; the demo sizes without one), computed by loader.safe()
    (with the memory the running engine gives back when a load stops it: `holds`, `holds_vram`)."""
    facts = facts or loader.DEMO_FACTS
    system = loader.system_now() if system is None else system
    return {**{k: v for k, v in loader.safe(facts, system, holds, holds_vram).items() if v is not None},
            "server.port": port}


def check_name(name) -> str:
    if not isinstance(name, str) or not name.strip():
        raise ValueError("name: give the profile a name")
    name = " ".join(name.split())
    if len(name) > NAME_MAX:
        raise ValueError(f"name: at most {NAME_MAX} characters")
    return name


def check_load(values) -> dict:
    """A load profile's values, each checked as the config file would be; None/absent = the engine's default."""
    if not isinstance(values, dict):
        raise ValueError("values: an object of Loader fields")
    out = {}
    for name, value in values.items():
        if name in settings.REMOVED_KEYS:
            continue
        if name not in LOAD_FIELDS:
            raise ValueError(f"{name}: not a field a load profile keeps")
        if value is None or value == "":
            continue
        section, key = name.split(".", 1)
        if name == "engine.kv-resident" and loader.is_kv_auto(value):    # the switch "KV cache in RAM: automatic": kept as the word
            out[name] = "auto"
            continue
        out[name] = settings.check_value(section, key, value)
    settings.check_combination({k.split(".", 1)[1]: v for k, v in out.items() if k.startswith("engine.")})
    return out


def check_model(value) -> str | None:
    """A load profile's model: None (the config file's model stays) or a .basalt file the engine can open."""
    if value is None or value == "":
        return None
    from serve import models
    try:
        return models.check_basalt(value)
    except ValueError as e:
        raise ValueError(f"model: {e}") from None


def _model_facts(model: str | None, fallback: dict | None) -> dict | None:
    if not model:
        return fallback
    try:
        from serve import models
        return models.facts_for(model)
    except (OSError, ValueError, KeyError):
        return fallback


def check_inference(values) -> dict:
    if not isinstance(values, dict):
        raise ValueError("settings: an object of chat settings")
    out = {k: v for k, v in values.items() if k in INFERENCE_KEYS}
    for key in function_levels.keys():
        if key in out:
            try:
                out[key] = function_levels.check(out[key])
            except ValueError as exc:
                raise ValueError(f"{key}: {exc}") from None
    if "context_patterns" in out:
        from tadamoo.context_patterns import check_config
        out["context_patterns"] = check_config(out["context_patterns"])
    if out.get("end_turn_bias") not in (None, ""):
        from serve.api.logit_bias import add_end_turn
        if isinstance(out["end_turn_bias"], str) and re.fullmatch(r"\s*-?\d+(\.\d+)?\s*", out["end_turn_bias"]):
            out["end_turn_bias"] = float(out["end_turn_bias"])                 # the page keeps its fields as typed
        add_end_turn({"end_turn_bias": out["end_turn_bias"]}, [0])          # the one rule for the value
    if out.get("max_turns") not in (None, ""):
        steps = out["max_turns"]
        if isinstance(steps, str) and re.fullmatch(r"-?\d{1,9}", steps.strip()):
            steps = int(steps)
        if isinstance(steps, bool) or not isinstance(steps, int) or not (steps == -1 or steps >= 1):
            raise ValueError("max_turns: -1 for no limit, or a whole number from 1")
    if out.get("auto_continue") not in (None, ""):
        times = out["auto_continue"]
        if isinstance(times, str) and re.fullmatch(r"\d{1,3}", times.strip()):
            times = int(times)
        if isinstance(times, bool) or not isinstance(times, int) or not 0 <= times <= 20:
            raise ValueError("auto_continue: a whole number from 0 (off) to 20")
    if out.get("words_per_token") not in (None, ""):
        share = out["words_per_token"]
        if isinstance(share, str) and re.fullmatch(r"\d{1,3}", share.strip()):
            share = int(share)
        if isinstance(share, bool) or not isinstance(share, int) or not 10 <= share <= 200:
            raise ValueError("words_per_token: a whole percent from 10 to 200, or empty")
    for key in ("abstract_on", "cold_tools", "frequent_tools", "code_mode", "billion_on", "billion_compress", "darkweb", "darkweb_search", "darkweb_read", "darkweb_watches", "darkweb_leaks"):
        if out.get(key) is not None and not isinstance(out[key], bool):
            raise ValueError(f"{key}: true or false")
    for key, low, high in (("abstract_keep", 1, 20), ("code_keep", 3, 5), ("billion_port", 1024, 65535)):
        if out.get(key) not in (None, ""):
            n = out[key]
            if isinstance(n, str) and re.fullmatch(r"\d{1,6}", n.strip()):
                n = int(n)
            if isinstance(n, bool) or not isinstance(n, int) or not low <= n <= high:
                raise ValueError(f"{key}: a whole number from {low} to {high}")
    if out.get("autonomy") not in (None, "") and out["autonomy"] not in AUTONOMY_LEVELS:
        raise ValueError(f"autonomy: one of {', '.join(AUTONOMY_LEVELS)}, or empty")
    for key in ("images", "charts"):
        if out.get(key) not in (None, "") and out[key] not in VISUAL_LEVELS:
            raise ValueError(f"{key}: one of {', '.join(VISUAL_LEVELS)}, or empty")
    for key in ("show_reasoning", "show_tooling"):
        if out.get(key) not in (None, "") and out[key] not in ("full", "compact", "absent"):
            raise ValueError(f"{key}: full, compact or absent")
    if out.get("darkweb_navigation") not in (None, "") and out["darkweb_navigation"] not in ("default", "own", "agent-browser"):
        raise ValueError("darkweb_navigation: default, own or agent-browser")
    if out.get("reader_override") not in (None, ""):
        from tadamoo.websearch import READERS
        if out["reader_override"] not in READERS:
            raise ValueError(f"reader_override: one of {', '.join(READERS)}, or empty")
    if out.get("browser_override") not in (None, ""):
        from tadamoo.browser import BACKENDS
        if out["browser_override"] not in BACKENDS:
            raise ValueError(f"browser_override: one of {', '.join(BACKENDS)}, or empty")
    if len(json.dumps(out)) > 256 << 10:
        raise ValueError("settings: larger than 256 KiB")
    return out


def listing(system: dict | None = None, facts: dict | None = None, holds: dict | None = None,
            holds_vram: int = 0) -> dict:
    """Both kinds, the built-in first, each load profile with a one-line summary (context, KV, spec, VRAM, speed).
    The summaries are the plans of a load: with the model loaded, its engine's memory (`holds`, `holds_vram`:
    loader_api._holds) counts as free, as in the Loader's own plan, since the load stops that engine first."""
    data = _read()
    facts = facts or loader.DEMO_FACTS
    loads = [{"name": SAFE_NAME, "values": safe_values(facts=facts, system=system or {}, holds=holds,
                                                       holds_vram=holds_vram), "builtin": True, "model": None, "voice": None}]
    loads += [{"name": n, "values": p.get("values", {}), "builtin": False, "saved": p.get("saved"),
               "model": p.get("model") if isinstance(p.get("model"), str) else None,
               "voice": p.get("voice") if isinstance(p.get("voice"), dict) else None}
              for n, p in sorted(data["load"].items(), key=lambda kv: kv[0].lower()) if engine_of(p) == "basalt"]
    default = default_of(data)
    for p in loads:
        p["default"] = p["name"] == default
        p["summary"] = summary(p["values"], _model_facts(p["model"], facts), system, holds, holds_vram)
        if p["model"]:
            p["summary"]["model"] = Path(p["model"]).stem
            p["summary"]["model_missing"] = not os.path.isfile(p["model"])
        if p["voice"]:
            p["summary"]["voice"] = [f for f in VOICE_FUNCTIONS if (p["voice"].get(f) or {}).get("on") is True]
    infer = [{"name": n, "id": p.get("id"), "version": p.get("version"), "settings": p.get("settings", {}), "saved": p.get("saved"),
              "summary": inference_summary(p.get("settings", {}))}
             for n, p in sorted(data["inference"].items(), key=lambda kv: kv[0].lower())]
    return {"load": loads, "inference": infer, "default": default, "inference_default": inference_default(data),
            "machine": MACHINE_NAME, "file": str(path())}


def summary(values: dict, facts: dict, system: dict | None, holds: dict | None = None, holds_vram: int = 0) -> dict:
    values = loader.with_model_context(values, facts)
    v = loader.effective(values)
    ctx = int(v["engine.max-context"])
    parts = [f"{ctx // 1024}K" if ctx >= 1024 and ctx % 1024 == 0 else str(ctx), str(v["engine.kv"]),
             f"spec {v['engine.spec']}" if int(v["engine.spec"] or 0) >= 2 else "no MTP"]
    if int(v["server.max-running"]) > 1:
        parts.append(f"{v['server.max-running']} slots")
    if int(v["server.side-slot"] or 0) > 0:
        parts.append(f"technical session {v['server.side-slot']}")
    if loader.is_kv_auto(v["engine.kv-resident"]):
        parts.append("KV in RAM auto")
    out = {"text": " · ".join(parts), "port": values.get("server.port", DEFAULT_PORT), "context_over": loader.context_over(v, facts)}
    if system:
        p = loader.plan(values, facts, system, holds, holds_vram)
        s = loader.predict_speed(p, loader.best_calibration(facts, {**values, "engine.kv-resident": p["values"]["engine.kv-resident"]}))   # as the Loader's own prediction
        out.update(vram_gb=round(p["vram"]["need"] / 1e9, 1), tok_s=round(s["decode"]), fits=p["fits"])
    return out


def inference_summary(s: dict) -> str:
    parts = []
    if s.get("temperature") not in (None, ""):
        parts.append(f"temp {s['temperature']}")
    effort = {"": "the model's own", "none": "off"}.get(s.get("effort") or "", s.get("effort"))
    parts.append(f"reasoning {effort}")
    if s.get("max_tokens") not in (None, ""):
        n = int(float(s["max_tokens"]))
        parts.append(f"max {n // 1024}K" if n >= 1024 and n % 1024 == 0 else f"max {n}")
    parts.append({"stop": "stop", "rolling": "rolling", "compact": "compact"}.get(s.get("policy") or "stop", "stop"))
    if s.get("format") == "json_schema":
        parts.append("JSON schema")
    elif s.get("format") == "json_object":
        parts.append("JSON")
    return " · ".join(parts)


def get_load(name: str, facts: dict | None = None) -> dict | None:
    """A load profile's values; Valori sicuri computed for this PC now and `facts` (the model's sizes)."""
    if name == SAFE_NAME:
        return safe_values(facts=facts)
    p = _read()["load"].get(name)
    return dict(p.get("values", {})) if p and engine_of(p) == "basalt" else None


def get_model(name: str) -> str | None:
    """The model file a load profile was saved with (None: the config file's model stays)."""
    if name == SAFE_NAME:
        return None
    p = _read()["load"].get(name) or {}
    return p.get("model") if isinstance(p.get("model"), str) else None


def engine_of(item) -> str:
    """The engine a load profile is for: "basalt" unless it was saved with another (serve/engines.py)."""
    return item.get("engine") or "basalt" if isinstance(item, dict) else "basalt"


def _engine_item(engine: str, values, model) -> dict:
    """A profile of another engine: its controls (engines.check_values) and the model file or run config to load."""
    from serve import engines
    if engine not in engines.ENGINES or engine == "basalt":
        raise ValueError(f"engine: one of {', '.join(k for k in engines.ENGINES if k != 'basalt')}")
    if not isinstance(model, str) or not os.path.isfile(model):
        raise ValueError("model: a file on this PC")
    return {"engine": engine, "values": engines.check_values(engine, values), "model": model}


def engine_profiles(engine: str) -> list[dict]:
    """The load profiles saved for `engine`: {"name", "values", "model", "saved", "model_missing"}."""
    out = []
    for n, p in sorted(_read()["load"].items(), key=lambda kv: kv[0].lower()):
        if engine_of(p) == engine:
            m = p.get("model") if isinstance(p.get("model"), str) else None
            out.append({"name": n, "values": p.get("values", {}), "model": m, "saved": p.get("saved"),
                        "model_missing": not (m and os.path.isfile(m))})
    return out


VOICE_FUNCTIONS = ("stt", "tts", "avatar")


def voice_now() -> dict:
    """The voice functions as voice.json holds them: {"stt": {"on", "model", "device", "memory"}, "tts": ..., "avatar": {..., "load"}}."""
    from serve import voice_settings
    return {f: {"on": voice_settings.enabled(f), "model": voice_settings.selected(f), **voice_settings.placement(f),
                **({"load": voice_settings.load_mode(f)} if f in voice_settings.ON_REQUEST_SERVICES else {})}
            for f in VOICE_FUNCTIONS}


def check_voice(value) -> dict:
    """A profile's voice functions, each checked as voice.json would be; a function left out keeps the current one."""
    from serve import voice_catalog, voice_settings
    if not isinstance(value, dict):
        raise ValueError("voice: an object of voice functions")
    out = voice_now()
    for f, want in value.items():
        if f not in VOICE_FUNCTIONS or not isinstance(want, dict):
            raise ValueError(f"voice: {f}: not a voice function")
        merged = {**out[f], **{k: want[k] for k in ("on", "model", "device", "memory", "load") if k in want}}
        entry = voice_catalog.find(merged["model"]) if isinstance(merged["model"], str) else None
        if entry is None or entry["service"] != f:
            raise ValueError(f"voice: {f}: the model is not in the catalog of that service")
        if not isinstance(merged["on"], bool):
            raise ValueError(f"voice: {f}: on is true or false")
        if "load" in merged and (merged["load"] not in voice_settings.LOAD_MODES or (merged["load"] == "on_request" and f not in voice_settings.ON_REQUEST_SERVICES)):
            raise ValueError(f"voice: {f}: load is at_load, or on_request for the avatar")
        try:
            voice_settings.check_placement(merged["device"], merged["memory"])
        except ValueError as e:
            raise ValueError(f"voice: {f}: {e}") from None
        out[f] = merged
    return out


def use_voice(voice: dict) -> None:
    """Write a profile's voice functions into voice.json (they load with the model, or when applied in Models > Voice services). A function
    whose model or placement is not valid here any more keeps what voice.json has."""
    from serve import voice_catalog, voice_settings
    for f in VOICE_FUNCTIONS:
        want = voice.get(f) if isinstance(voice, dict) else None
        if not isinstance(want, dict):
            continue
        entry = voice_catalog.find(want.get("model")) if isinstance(want.get("model"), str) else None
        if entry is not None and entry["service"] == f:
            voice_settings.select(f, want["model"])
        try:
            voice_settings.set_placement(f, want.get("device"), want.get("memory"))
        except ValueError:
            pass
        if isinstance(want.get("on"), bool):
            voice_settings.set_enabled(f, want["on"])
        try:
            if "load" in want:
                voice_settings.set_load_mode(f, want["load"])
        except ValueError:
            pass


def _load_item(values, model, voice=None) -> dict:
    item = {"values": check_load(values)}
    model = check_model(model)
    if model:
        item["model"] = model
    if voice:
        item["voice"] = voice
    return item


def _inference_item(name: str, previous, settings: dict) -> dict:
    """An inference preset as saved: its settings, its id (kept when the name is saved again) and a version that grows with every save."""
    previous = previous if isinstance(previous, dict) else {}
    ident = MACHINE_ID if name == MACHINE_NAME else previous.get("id") or "p-" + secrets.token_hex(5)
    return {"id": ident, "version": int(previous.get("version") or 0) + 1, "settings": settings}


def default_name() -> str:
    return default_of(_read())


def change(req: dict) -> dict:
    """save | use | rename | delete | default | import; ValueError with the reason. A load profile is saved with the voice functions as
    voice.json holds them (stt, tts, avatar: on, model, device, memory); `use` writes them back into voice.json."""
    if not isinstance(req, dict):
        raise ValueError("send a JSON object")
    action, kind = req.get("action"), req.get("kind", "load")
    if kind not in KINDS:
        raise ValueError(f"kind: one of {', '.join(KINDS)}")
    with _lock:
        data = _read()
        box = data[kind]
        if action == "save":
            name = check_name(req.get("name"))
            if kind == "load" and name == SAFE_NAME:
                raise ValueError(f"{SAFE_NAME} is built in: save under another name")
            if kind == "load" and req.get("engine") not in (None, "", "basalt"):
                item = _engine_item(req["engine"], req.get("values"), req.get("model"))
            elif kind == "load":
                voice = check_voice(req["voice"]) if req.get("voice") else None if "voice" in req else voice_now()    # as it is now unless said otherwise
                item = _load_item(req.get("values"), req.get("model"), voice)
            else:
                item = _inference_item(name, box.get(name), check_inference(req.get("settings")))
            box[name] = {**item, "saved": loader.now_iso()}
        elif action == "rename":
            old, new = check_name(req.get("name")), check_name(req.get("new_name"))
            if SAFE_NAME in (old, new) and kind == "load":
                raise ValueError(f"{SAFE_NAME} is built in and cannot be renamed")
            if MACHINE_NAME in (old, new) and kind == "inference":
                raise ValueError(f"{MACHINE_NAME} is the machine's own profile and cannot be renamed")
            if old not in box:
                raise ValueError(f"no {kind} profile named {old!r}")
            if new in box and new != old:
                raise ValueError(f"a {kind} profile named {new!r} exists already")
            box[new] = box.pop(old)
            if kind == "load" and data["default"] == old:
                data["default"] = new
        elif action == "delete":
            name = check_name(req.get("name"))
            if kind == "load" and name == SAFE_NAME:
                raise ValueError(f"{SAFE_NAME} is built in and cannot be deleted")
            if kind == "inference" and name == MACHINE_NAME and name in box:      # never deleted: back to the program's own values
                box[name] = {**_inference_item(name, box[name], {}), "saved": loader.now_iso()}
            elif box.pop(name, None) is None:
                raise ValueError(f"no {kind} profile named {name!r}")
            if kind == "load" and data["default"] == name:
                data["default"] = None
        elif action == "default":
            name = check_name(req.get("name"))
            if kind != "load" or (name != SAFE_NAME and name not in box) or engine_of(box.get(name)) != "basalt":
                raise ValueError(f"no load profile named {name!r}")
            data["default"] = name
        elif action == "use":
            name = check_name(req.get("name"))
            item = box.get(name) if kind == "load" else None
            if item is None and name != SAFE_NAME:
                raise ValueError(f"no load profile named {name!r}")
            voice = (item or {}).get("voice")
            if isinstance(voice, dict):
                use_voice(voice)
            return {"ok": True, "voice": isinstance(voice, dict)}
        elif action == "import":
            items = req.get("data")
            if not isinstance(items, dict):
                raise ValueError("data: the exported JSON object")
            for name, item in (items.get("load") or {}).items():
                name = check_name(name)
                if name == SAFE_NAME:
                    continue
                model = item.get("model")
                if model and not os.path.isfile(str(model)):
                    model = None                         # exported on another PC: the config file's model stays
                try:
                    voice = check_voice(item["voice"]) if isinstance(item.get("voice"), dict) else None
                except ValueError:
                    voice = None                         # exported with a voice model this PC does not list
                data["load"][name] = _load_item(item.get("values"), model, voice) | {"saved": loader.now_iso()}
        else:
            raise ValueError("action: save, use, rename, delete, default or import")
        _write(data, "load" if action == "import" else kind)
    return {"ok": True}


def export() -> dict:
    """The load profiles as the Loader exports them; the inference presets are copied as their own file."""
    return {"format": "basalt-profiles", "version": 1, "load": _read()["load"]}


def _kv_auto_now(values: dict, model: str | None, reserve_mib: int | None):
    """The cells of KV kept in VRAM that "KV cache in RAM: automatic" comes to for `model` on this PC now (0: all in VRAM, "host": all in RAM,
    also when the model or the memory cannot be read)."""
    facts = _model_facts(model, None)
    if not facts:
        return 0
    if reserve_mib is not None:
        values = {**values, "engine.vram-reserve-mib": reserve_mib}
    try:
        cells = loader.kv_auto_value(loader.plan(values, facts, loader.system_now()))
    except (OSError, ValueError, KeyError):
        return 0
    return cells if loader.is_kv_host(cells) else int(cells)


def apply(name: str, config: str, model: str | None = None, reserve_mib: int | None = None) -> dict:
    """Write load profile `name` into the config file (FILE.bak kept, every other key as it was); its values. The
    model is `model` when given, else the profile's, else the config file's stays (Valori sicuri); `reserve_mib`,
    when given, is the VRAM left free instead of the profile's (the start panel's control)."""
    facts = None
    if name == SAFE_NAME:                                # computed for the model it will load
        try:
            facts = _model_facts(model or settings.model_of(config), None)
        except (OSError, ValueError):
            facts = None
    values = get_load(name, facts)
    if values is None:
        raise KeyError(name)
    if loader.is_kv_auto(values.get("engine.kv-resident")):      # the config file gets the number the plan chooses now, never the word
        values = {**values, "engine.kv-resident": _kv_auto_now(values, model or get_model(name) or settings.model_of(config), reserve_mib)}
    if reserve_mib is not None:
        values = {**values, "engine.vram-reserve-mib": settings.check_value("engine", "vram-reserve-mib", reserve_mib)}
    current = settings.values_of(settings.read_file(config), settings.LOADER_FIELDS)
    changes = {f: values.get(f) for f in LOAD_FIELDS if values.get(f) != current.get(f)}
    if changes:
        settings.save(config, changes, settings.LOADER_FIELDS)
    model = model or get_model(name)
    if model:
        from serve import models
        model = settings.check_model_value("model", model)
        try:
            title = models.basalt_info(model, os.path.getsize(model)).get("name")
        except OSError:
            title = None
        settings.set_model(config, model, title or Path(model).stem)
    voice = (_read()["load"].get(name) or {}).get("voice")
    if isinstance(voice, dict):
        use_voice(voice)
    return values


# ------------------------------------------------------------------------------------------------ a running server
COMPARED = [f for f in LOAD_FIELDS if f != "server.port"]


def _same_value(a, b) -> bool:
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool) and not isinstance(b, bool):
        return abs(float(a) - float(b)) < 1e-9
    if isinstance(a, str) and isinstance(b, str):
        return a.strip().lower() == b.strip().lower()
    return a == b


def _same_path(a, b) -> bool:
    if not a or not b:
        return not a and not b
    return os.path.normcase(os.path.abspath(str(a))) == os.path.normcase(os.path.abspath(str(b)))


def compare(running: dict, running_model: str | None, requested: dict, requested_model: str | None,
            running_port: int | None = None, requested_port: int | None = None) -> dict:
    """The loading parameters a start asks for against those of the running server, both with the engine's
    defaults filled in: {"same", "differences": [{"field", "running", "requested"}]}. A requested model of None
    (none chosen) and a port not asked for are not differences."""
    r, q = loader.effective(running or {}), loader.effective(requested or {})
    out = []
    if requested_model and not _same_path(requested_model, running_model):
        out.append({"field": "server.model", "running": running_model, "requested": requested_model})
    for f in COMPARED:
        if f == "engine.kv-resident" and loader.is_kv_auto(q.get(f)):    # the Loader chooses it at each load: nothing to compare
            continue
        if not _same_value(r.get(f), q.get(f)):
            item = {"field": f, "running": r.get(f), "requested": q.get(f)}
            if f == "server.vision":                        # a GPU number is shown with the card's name
                for side in ("running", "requested"):
                    name = hardware.gpu_name(item[side]) if str(item[side]).isdigit() else None
                    if name:
                        item[f"{side}_name"] = name
            out.append(item)
    if requested_port and running_port and int(requested_port) != int(running_port):
        out.append({"field": "server.port", "running": running_port, "requested": requested_port})
    return {"same": not out, "differences": out}


def _get_json(url: str):
    import urllib.request
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(url, timeout=10) as r:
        return json.loads(r.read().decode("utf-8"))


def compare_with_server(url: str, profile: str | None, model: str | None, config: str | None,
                        reserve_mib: int | None = None, port: int | None = None) -> dict:
    """What `Avvia-TaDaMoo.ps1 -server` would load (resolved as a new start: the profile, else the default one; the
    model by --model > profile > default profile > config file) against the server answering at `url`. Valori
    sicuri is the server's own computation (it knows the memory its engine gives back)."""
    from serve import models
    base = url.rstrip("/") + "/"
    s = _get_json(base + "api/settings")
    running, running_model = s.get("running") or {}, s.get("model")
    name = profile or default_name()
    if name == SAFE_NAME:
        requested = {k: v for k, v in (_get_json(base + "api/loader").get("safe") or {}).items()}
    else:
        requested = get_load(name)
        if requested is None:
            raise KeyError(name)
    if reserve_mib is not None:
        requested["engine.vram-reserve-mib"] = int(reserve_mib)
    chosen = models.resolve(model, name, config)
    requested_model = chosen["model"] if chosen.get("status") == "ready" else model
    out = compare(running, running_model, requested, requested_model, running.get("server.port"), port)
    out.update(profile=name, running_model=running_model, requested_model=requested_model)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m serve.profiles", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="the load profiles, one per line (the default marked *)")
    sub.add_parser("default", help="the default load profile's name")
    sub.add_parser("names", help="the load profiles' names as a JSON list")
    ap_json = sub.add_parser("json", help="the profiles with their summaries for this PC now, as JSON")
    ap_json.add_argument("--config", help="the config file whose model the summaries are for")
    ap_json.add_argument("--model", help="the .basalt file the summaries are for (wins over the config file's)")
    ap_apply = sub.add_parser("apply", help="write a load profile into the config file; prints its values as JSON")
    ap_apply.add_argument("name")
    ap_apply.add_argument("--config", required=True)
    ap_apply.add_argument("--model", help="the .basalt file to load instead of the profile's")
    ap_apply.add_argument("--vram-reserve-mib", type=int, help="the VRAM to leave free instead of the profile's")
    ap_cmp = sub.add_parser("compare", help="what a start would load against the server running at --url, as JSON "
                                            "(exit 0 the same, 3 different, 2 an error)")
    ap_cmp.add_argument("--url", required=True)
    ap_cmp.add_argument("--profile", help="the load profile (default: the default profile)")
    ap_cmp.add_argument("--model")
    ap_cmp.add_argument("--config", help="the config file (its model, when nothing else names one)")
    ap_cmp.add_argument("--vram-reserve-mib", type=int)
    ap_cmp.add_argument("--port", type=int, help="the port asked for")
    a = ap.parse_args(argv)
    if a.cmd == "compare":
        try:
            out = compare_with_server(a.url, a.profile, a.model, a.config, a.vram_reserve_mib, a.port)
        except KeyError as e:
            print(json.dumps({"error": f"unknown profile {e}"}))
            return 2
        except (OSError, ValueError) as e:
            print(json.dumps({"error": str(e)}))
            return 2
        print(json.dumps(out, ensure_ascii=False))
        return 0 if out["same"] else 3
    if a.cmd == "list":
        d = default_name()
        for p in listing()["load"]:
            print(("* " if p["name"] == d else "  ") + p["name"])
        return 0
    if a.cmd == "default":
        print(default_name())
        return 0
    if a.cmd == "names":
        print(json.dumps([p["name"] for p in listing()["load"]], ensure_ascii=False))
        return 0
    if a.cmd == "json":
        facts = None
        if a.model:
            try:
                from serve import models
                facts = models.facts_for(models.check_basalt(a.model))
            except (OSError, ValueError, KeyError):
                facts = None
        if a.config and facts is None:
            try:
                model = settings.values_of(settings.read_file(a.config)).get("server.model")
                if model and not os.path.isabs(model):
                    model = str(Path(a.config).resolve().parent / model)
                facts = loader.model_facts(model) if model else None
            except (OSError, ValueError, KeyError):
                facts = None
        print(json.dumps(listing(loader.system_now(), facts), ensure_ascii=False))
        return 0
    try:
        values = apply(a.name, a.config, a.model, a.vram_reserve_mib)
    except KeyError:
        print(lang.t(f"profilo sconosciuto: {a.name!r}. Profili: ", f"unknown profile: {a.name!r}. Profiles: ")
              + ", ".join(p["name"] for p in listing()["load"]),
              file=sys.stderr)
        return 1
    except (OSError, ValueError) as e:
        print(lang.t(f"il profilo {a.name!r} non si può applicare: {e}", f"the profile {a.name!r} cannot be applied: {e}"),
              file=sys.stderr)
        return 2
    try:
        model = settings.model_of(a.config)
    except (OSError, ValueError):
        model = None
    print(json.dumps({"name": a.name, "values": values, "model": model}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
