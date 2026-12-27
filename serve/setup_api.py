"""The setup wizard (web/setup.js): TaDaMoo's settings one after the other, with a default for each, on two paths: with the local engine
(model folders, a ready .basalt model from Hugging Face) or with a cloud provider only. The answers are kept as a draft in setup.json while
the wizard runs, so a person who starts again finds them; the settings themselves are written only by `apply`, at the end, through the same
modules the other pages use. Downloads (the model, the voice models) run during the wizard, one after the other, through serve/downloads.py.
API keys are never put in the draft."""
from __future__ import annotations

import json
import os
import shutil
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List

from serve import downloads, hf_models, models, userdata, voice_catalog, voice_settings
from tadamoo.llmswitch.providers import TYPES

FILE = "setup.json"
DRAFT_MAX = 1 << 16
CLOUD = (("orcarouter", "orcarouter/free"), ("openrouter", "openrouter/free"))      # the default provider first, then the backup
CLOUD_KINDS = ("orcarouter", "openrouter", "zai_coding", "zai", "deepseek", "openai", "claude", "gemini", "groq", "cerebras", "nvidia",
               "together", "fireworks", "kimi", "qwen", "qwen_plan", "openai_compat")
VOICE_SERVICES = ("stt", "tts", "vad")
LEVELS = ("plan", "read_only", "default", "auto")

# The connectors offered, none ticked. `query` is what the Connectors tab is searched for; `builtin` ones need no install.
CONNECTORS = [
    {"id": "google", "name": "Google (Gmail, Calendar, Drive)", "query": "google-", "what": "Read and write your mail, calendar and files on Google."},
    {"id": "office", "name": "Office documents (Word, Excel, PowerPoint, PDF)", "builtin": True, "what": "Already built in: TaDaMoo opens and edits these files."},
    {"id": "microsoft365", "name": "Microsoft 365 (Outlook, OneDrive, Teams)", "query": "microsoft 365", "what": "Mail, calendar and files on a Microsoft account."},
    {"id": "imap", "name": "Any mailbox (IMAP/SMTP)", "query": "imap", "what": "Read and send mail from any provider."},
    {"id": "caldav", "name": "Calendars and contacts (CalDAV/CardDAV)", "query": "caldav", "what": "iCloud, Nextcloud, Fastmail and other calendars."},
    {"id": "github", "name": "GitHub", "query": "github", "what": "Code, issues and pull requests."},
    {"id": "projects", "name": "Project boards (Asana, Linear, Jira, Trello)", "query": "linear", "what": "Tasks and projects of your team."},
    {"id": "notion", "name": "Notion", "query": "notion", "what": "Pages and databases in Notion."},
    {"id": "obsidian", "name": "Obsidian and Markdown notes", "query": "obsidian", "what": "Search and edit your notes."},
    {"id": "slack", "name": "Slack", "query": "slack", "what": "Read and send messages in your workspace."},
    {"id": "discord", "name": "Discord", "query": "discord", "what": "Messages and channels of your servers."},
    {"id": "whatsapp", "name": "WhatsApp", "query": "whatsapp", "what": "Read and send WhatsApp messages."},
    {"id": "homeassistant", "name": "Home Assistant", "query": "home assistant", "what": "Lights, heating and the other devices at home."},
    {"id": "spotify", "name": "Spotify", "query": "spotify", "what": "Play music and manage playlists."},
    {"id": "weather", "name": "Weather (Open-Meteo)", "query": "open-meteo", "what": "Forecasts for any place, no account needed."},
    {"id": "maps", "name": "Maps (OpenStreetMap)", "query": "openstreetmap", "what": "Places, addresses and routes."},
    {"id": "wikipedia", "name": "Wikipedia", "query": "wikipedia", "what": "Look things up in the encyclopedia."},
    {"id": "youtube", "name": "YouTube transcripts", "query": "youtube transcript", "what": "Read what is said in a video."},
    {"id": "context7", "name": "Context7 (programming docs)", "query": "context7", "what": "Up-to-date documentation for code libraries."},
    {"id": "papers", "name": "Research papers (arXiv, Semantic Scholar)", "query": "arxiv", "what": "Find and read scientific papers."},
]


class SetupError(ValueError):
    pass


# ---- the draft ---------------------------------------------------------------------------------------------------
def _path() -> Path:
    return userdata.path(FILE)


def _read() -> Dict[str, Any]:
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write(data: Dict[str, Any]) -> None:
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, p)


def _strip_keys(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _strip_keys(v) for k, v in value.items() if k != "api_key"}
    if isinstance(value, list):
        return [_strip_keys(v) for v in value]
    return value


def save_draft(req: Dict[str, Any]) -> Dict[str, Any]:
    """POST /api/setup/draft {"step", "answers"}: kept as it is, without API keys."""
    draft = req.get("draft") if isinstance(req, dict) else None
    if not isinstance(draft, dict):
        raise SetupError("send {\"draft\": {...}}")
    draft = _strip_keys(draft)
    if len(json.dumps(draft)) > DRAFT_MAX:
        raise SetupError("the draft is too large")
    data = _read()
    data.update(draft=draft, updated=time.time())
    _write(data)
    return {"saved": True}


def forget_draft() -> Dict[str, Any]:
    data = _read()
    data.pop("draft", None)
    _write(data)
    return {"forgotten": True}


# ---- what the wizard starts from ---------------------------------------------------------------------------------
def _drives() -> List[Dict[str, Any]]:
    roots = models._fixed_drives() or [str(Path.home())]
    out = []
    for r in roots:
        try:
            u = shutil.disk_usage(r)
        except OSError:
            continue
        out.append({"root": r, "free": u.free, "total": u.total})
    return out


def _base(drives: List[Dict[str, Any]]) -> str:
    """Where TaDaMoo's big files go by default: a TaDaMoo folder on the disk with the most free space (the home folder elsewhere)."""
    if os.name != "nt":
        return str(Path.home() / "TaDaMoo")
    best = max(drives, key=lambda d: d["free"], default=None)
    return os.path.join(best["root"], "TaDaMoo") if best else str(userdata.path("TaDaMoo"))


def _providers(llm: Any) -> Dict[str, Any]:
    data = llm.registry.load()
    rows = [{"id": p["id"], "type": p.get("type"), "name": p.get("name") or p["id"], "model": p.get("model") or "",
             "base_url": p.get("base_url") or "", "has_key": bool((p.get("api_key") or "").strip())} for p in data.get("providers", [])]
    kinds = [{"type": k, "label": TYPES[k]["label"], "console": TYPES[k].get("console") or "", "model": dict(CLOUD).get(k, ""),
              "base_url": TYPES[k].get("base_url") or ""} for k in CLOUD_KINDS if k in TYPES]
    return {"providers": rows, "primary": llm.registry.primary(), "kinds": kinds}


def _voice_options() -> Dict[str, Any]:
    root = voice_settings.models_dir()
    out = {}
    for service in ("stt", "tts", "avatar"):
        out[service] = [{"id": e["id"], "name": e["name"], "size": e["size"], "license": voice_catalog.license_of(e)["name"],
                         "noncommercial": e["noncommercial"], "installed": voice_catalog.installed(e, root), "languages": list(e["languages"] or [])}
                        for e in voice_catalog.models_of(service) if e["selectable"] and voice_catalog.downloadable(e)[0]]
    return out


def info(svc: Any, llm: Any, levels: Any) -> Dict[str, Any]:
    """GET /api/setup: this PC, the defaults, what is set now, the draft kept from an earlier run, and the downloads."""
    from serve import hardware, loader
    g = hardware.gpu(getattr(svc, "gpu_index", 0) or 0)
    ram = loader.system_now(getattr(svc, "gpu_index", 0) or 0).get("ram_total")
    engine = bool(getattr(svc, "engine_installed", True))
    drives = _drives()
    base = _base(drives)
    store = models.read_store()
    models_dir = store.get("output_dir") or (store["dirs"][0] if store["dirs"] else os.path.join(base, "models"))
    nvidia = bool(g.get("name"))
    voice_chosen = isinstance(voice_settings._read().get("models_dir"), str)
    lang = voice_settings.language()["enabled"]
    prov = _providers(llm)
    defaults = {
        "path": "engine" if engine and g.get("blackwell") else "cloud",
        "models_dir": models_dir,
        "voice_dir": voice_settings.models_dir() if voice_chosen else os.path.join(models_dir if store["dirs"] else base, "voice" if store["dirs"] else os.path.join("models", "voice")),
        "voice_dir_cloud": voice_settings.models_dir() if voice_chosen else os.path.join(base, "voice"),
        "primary": "keep" if prov["providers"] or prov["primary"] else "local" if engine and g.get("blackwell") else "cloud",       # a provider already set stays: nothing is asked
        "cloud": CLOUD[0][0], "cloud_model": CLOUD[0][1], "backup": CLOUD[1][0], "backup_model": CLOUD[1][1],
        "voice": True, "language": lang[0] if lang else "en", "stt": voice_settings.selected("stt"),
        "tts": "xtts-v2" if nvidia else "kokoro", "avatar_download": False,
        "persona": voice_settings.brain()["persona"], "level": levels.get("chat"),
    }
    data = _read()
    return {"hardware": {"gpu": g.get("name"), "vram": g.get("vram_total"), "blackwell": bool(g.get("blackwell")), "nvidia": nvidia,
                         "ram": ram, "engine_installed": engine},
            "drives": drives, "defaults": defaults, "draft": data.get("draft"), "applied": data.get("applied"),
            "llm": prov, "voice": _voice_options(), "languages": list(voice_settings.LANGUAGE_CODES), "levels": list(LEVELS),
            "connectors": CONNECTORS, "queue": QUEUE.status()}


# ---- the downloads during the wizard -----------------------------------------------------------------------------
class Queue:
    """The wizard's downloads, one after the other (serve/downloads.py runs one at a time): each is planned, then started from its plan."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.items: List[Dict[str, Any]] = []
        self.thread: threading.Thread | None = None
        self.stop = threading.Event()

    def status(self) -> Dict[str, Any]:
        with self.lock:
            items = [dict(i) for i in self.items]
        now = downloads.DOWNLOADS.status()
        cur = next((i for i in items if i["state"] == "running"), None)
        return {"items": items, "current": {k: now.get(k) for k in ("name", "bytes_done", "bytes_total", "speed_bps", "eta_s", "phase")}
                if cur and now.get("id") == cur["id"] else None}

    def add(self, wanted: List[Dict[str, Any]]) -> Dict[str, Any]:
        with self.lock:
            for w in wanted:
                eid, dest = str(w.get("id") or ""), str(w.get("dest") or "")
                if not eid or not os.path.isabs(dest) or downloads.find_entry(eid) is None:
                    raise SetupError(f"cannot download {eid or '?'} to {dest or '?'}")
                old = next((i for i in self.items if i["id"] == eid), None)
                if old and old["state"] in ("waiting", "running", "done"):
                    continue
                if old:
                    self.items.remove(old)
                self.items.append({"id": eid, "name": w.get("name") or eid, "dest": dest, "noncommercial": w.get("noncommercial") is True,
                                   "state": "waiting", "error": None})
            self.stop.clear()
            if self.thread is None or not self.thread.is_alive():
                self.thread = threading.Thread(target=self._run, name="setup-downloads", daemon=True)
                self.thread.start()
        return self.status()

    def cancel(self) -> Dict[str, Any]:
        self.stop.set()
        with self.lock:
            for i in self.items:
                if i["state"] == "waiting":
                    i["state"] = "cancelled"
            running = any(i["state"] == "running" for i in self.items)
        if running:
            downloads.DOWNLOADS.cancel()
        return self.status()

    def _set(self, item: Dict[str, Any], **kw: Any) -> None:
        with self.lock:
            item.update(kw)

    def _run(self) -> None:
        while not self.stop.is_set():
            with self.lock:
                item = next((i for i in self.items if i["state"] == "waiting"), None)
            if item is None:
                return
            while downloads.DOWNLOADS.running() and not self.stop.is_set():
                time.sleep(2)                                   # another page's download first
            if self.stop.is_set():
                return
            try:
                os.makedirs(item["dest"], exist_ok=True)
                p = downloads.plan(item["id"], item["dest"], folders=[item["dest"]])
                if not p["ok"]:
                    self._set(item, state="failed", error=" ".join(x["text"] for x in p["problems"]) or "not possible")
                    continue
                self._set(item, state="running", size=p["total_bytes"])
                downloads.DOWNLOADS.start(item["id"], item["dest"], p["token"], True, True, folders=[item["dest"]], noncommercial=item["noncommercial"])
            except Exception as e:                               # a refusal or a network error ends this item only
                body = getattr(e, "body", None)
                msg = (body.get("error") or {}).get("message") if isinstance(body, dict) else None
                self._set(item, state="failed", error=msg or str(e) or type(e).__name__)
                continue
            while downloads.DOWNLOADS.running():
                time.sleep(1)
            end = downloads.DOWNLOADS.status()
            phase = end.get("phase")
            err = end.get("error") or {}
            self._set(item, state="done" if phase == "done" else "cancelled" if phase == "cancelled" else "failed",
                      error=None if phase in ("done", "cancelled") else (err.get("text") if isinstance(err, dict) else str(err)) or phase)


QUEUE = Queue()


# ---- the end: the settings are written -------------------------------------------------------------------------
def _cloud_provider(llm: Any, kind: str, model: str, key: str, url: str = "") -> str:
    """The provider of that kind: the saved one, updated with the model and (when given) the key and the address, else a new one. Its id."""
    if kind not in TYPES or kind not in CLOUD_KINDS:
        raise SetupError(f"not a provider kind the wizard offers: {kind}")
    saved = next((p for p in llm.registry.load().get("providers", []) if p.get("type") == kind), None)
    if saved is not None:
        body: Dict[str, Any] = {"model": model}
        if key:
            body["api_key"] = key
        if url:
            body["base_url"] = url
        llm.update_provider(saved["id"], body)
        return saved["id"]
    if not key and TYPES[kind].get("auth") == "api_key":
        raise SetupError(f"{TYPES[kind]['label']} needs an API key")
    if not url and not TYPES[kind].get("base_url"):
        raise SetupError(f"{TYPES[kind]['label']} needs an address")
    return llm.add_provider({"type": kind, "name": TYPES[kind]["label"], "model": model, "api_key": key, **({"base_url": url} if url else {})})["id"]


def apply(req: Dict[str, Any], llm: Any, levels: Any) -> Dict[str, Any]:
    """POST /api/setup/apply {"answers": {...}, "keys": {"cloud", "backup"}}: every setting the wizard collected, written now. Each part
    is written on its own: one that fails is reported and the others are still written."""
    a = req.get("answers") if isinstance(req, dict) else None
    keys = req.get("keys") if isinstance(req.get("keys"), dict) else {}
    if not isinstance(a, dict):
        raise SetupError("send {\"answers\": {...}}")
    results: List[Dict[str, Any]] = []

    def part(name: str, fn: Callable[[], str]) -> None:
        try:
            results.append({"part": name, "ok": True, "text": fn()})
        except Exception as e:                                   # the message goes to the summary; the next part is still written
            body = getattr(e, "body", None)
            text = body()["text"] if callable(body) else str(e)
            results.append({"part": name, "ok": False, "text": text})

    engine = a.get("path") == "engine"

    if engine and a.get("models_dir"):
        def folders() -> str:
            d = os.path.normpath(str(a["models_dir"]))
            os.makedirs(d, exist_ok=True)
            have = models.dirs()
            models.set_dirs(have + [d] if all(models._norm(x) != models._norm(d) for x in have) else have, output_dir=d)
            return f"Models folder: {d}"
        part("models", folders)

    def primary() -> str:
        if a.get("primary") == "keep":
            return "Main model: left as it is"
        if a.get("primary") == "local":
            llm.set_primary({"primary": ""})
            text = "Main model: the local engine"
        else:
            kind = str(a.get("cloud") or CLOUD[0][0])
            pid = _cloud_provider(llm, kind, str(a.get("cloud_model") or dict(CLOUD).get(kind, "")).strip(), str(keys.get("cloud") or "").strip(),
                                  str(a.get("cloud_url") or "").strip())
            llm.set_primary({"primary": pid})
            text = f"Main model: {TYPES[kind]['label']}, {a.get('cloud_model') or ''}".rstrip(", ")
        return text
    part("primary", primary)

    if a.get("backup_on") is True and a.get("backup"):
        def backup() -> str:
            kind = str(a["backup"])
            pid = _cloud_provider(llm, kind, str(a.get("backup_model") or dict(CLOUD).get(kind, "")).strip(), str(keys.get("backup") or "").strip(),
                                  str(a.get("backup_url") or "").strip())
            ids = [p["id"] for p in llm.registry.load().get("providers", [])]
            first = llm.registry.primary()
            order = ([first] if first in ids else []) + [pid] + [i for i in ids if i not in (first, pid)]
            llm.order_providers({"ids": list(dict.fromkeys(order))})
            return f"Backup: {TYPES[kind]['label']}"
        part("backup", backup)

    def voice() -> str:
        on = a.get("voice") is True
        if a.get("voice_dir"):
            d = os.path.normpath(str(a["voice_dir"]))
            os.makedirs(d, exist_ok=True)
            voice_settings.set_models_dir(d)
        for service in ("stt", "tts"):
            if on and a.get(service):
                voice_settings.select(service, a[service])
            voice_settings.set_enabled(service, on)
        if on and a.get("language") in voice_settings.LANGUAGE_CODES:
            voice_settings.set_language({"enabled": list(dict.fromkeys([a["language"], "en"]))})
        return f"Voice: {a.get('stt')} and {a.get('tts')}, {a.get('language')}" if on else "Voice: off"
    part("voice", voice)

    def avatar() -> str:
        on = a.get("avatar_download") is True
        voice_settings.set_enabled("avatar", on)
        return "Avatar: MuseTalk" if on else "Avatar: off"
    part("avatar", avatar)

    def assistant() -> str:
        out = []
        if isinstance(a.get("persona"), str):
            voice_settings.set_brain({"persona": a["persona"]})
            out.append(f"personality {a['persona'] or 'none'}")
        if a.get("level") in LEVELS:
            for channel in ("chat", "voice"):
                levels.set(channel, a["level"])
            out.append(f"permission {a['level']}")
        return "Assistant: " + ", ".join(out) if out else "Assistant: unchanged"
    part("assistant", assistant)

    data = _read()
    data.update(applied=time.time(), draft=_strip_keys({"step": 0, "answers": a}))
    _write(data)
    return {"results": results, "connectors": [c for c in CONNECTORS if c["id"] in (a.get("connectors") or [])], "queue": QUEUE.status()}


def models_listing(refresh: bool = False) -> Dict[str, Any]:
    """GET /api/setup/models: the ready .basalt files on Hugging Face; read in the background, the first time it says `loading`."""
    with _list_lock:
        busy = _list_job["thread"] is not None and _list_job["thread"].is_alive()
        have = hf_models._cache["at"] and time.time() - hf_models._cache["at"] < hf_models.TTL
        if not busy and (refresh or not have):
            t = threading.Thread(target=hf_models.listing, args=(True,), name="setup-hf-list", daemon=True)
            _list_job["thread"] = t
            t.start()
            busy = True
    if busy:
        return {"loading": True, "models": hf_models._cache["models"], "error": None}
    out = hf_models.listing()
    return {"loading": False, **out}


_list_lock = threading.Lock()
_list_job: Dict[str, Any] = {"thread": None}
