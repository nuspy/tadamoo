"""The Smart Home settings: cameras and the alarm's actions, kept in `smarthome.json` of the user data folder.

The Settings page writes the file through `save`, the watch reads it again at every turn, so a change takes effect without a restart. `clean`
turns whatever arrives into a complete, well-typed document: unknown keys are dropped, missing ones take the default, and a value out of
range is clamped. Camera passwords are kept in the file and never sent back to the page (`public`)."""
from __future__ import annotations

import copy
import json
import os
import re
import secrets
import tempfile
from pathlib import Path
from typing import Any, Dict, List

FILE = "smarthome.json"
STATUS_FILE = "camera_watch_status.json"
SCHEMA = 1
MAX_CAMERAS = 16
MAX_MESSAGES = 12
TEXT_MAX = 400
LANGUAGES = ("it", "en", "hu", "de", "fr", "es")
_URL = re.compile(r"^rtsps?://[^\s]+$", re.IGNORECASE)
_NUMBER = re.compile(r"^\+?[0-9][0-9 ()\-]{1,19}$")

DEFAULTS: Dict[str, Any] = {
    "schema": SCHEMA,
    "cameras": [],
    "watch": {
        "on": False,                    # the watch program runs: it records motion and sends the video
        "pre_s": 8, "post_s": 15, "max_s": 300,
        "motion_area": 0.004,           # share of the picture that must change to count as motion
        "upload": {"enabled": False, "target": ""},        # a folder, or user@host:/folder over ssh
        "keep_days": 7,
    },
    "alarm": {
        "armed": False,                 # people seen inside start the actions below
        "person_seconds": 3,            # how long a person must stay in view
        "person_confidence": 0.5,
        "notify_app": True,
        "emergency_call": {"enabled": False, "number": "112", "language": "hu", "address": "", "situation": "",
                           "confirm": {"required": False, "timeout_s": 60, "on_timeout": "call"},     # wait for the person's yes before calling
                           "shout": {"enabled": False, "phrases": []}},                              # words said aloud that start the same call
        "owner_call": {"enabled": False, "number": "", "language": "it"},
        "siren": {"enabled": True, "max_volume": True},
        "messages": {"enabled": True, "language": "hu", "pause_s": 4, "texts": []},
    },
}


def _text(value: Any, limit: int = TEXT_MAX) -> str:
    return " ".join(str(value).split())[:limit] if isinstance(value, (str, int, float)) and not isinstance(value, bool) else ""


def _bool(value: Any, default: bool) -> bool:
    return value if isinstance(value, bool) else default


def _num(value: Any, default: float, low: float, high: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    return min(max(float(value), low), high)


def _lang(value: Any, default: str) -> str:
    return value if value in LANGUAGES else default


def _number(value: Any) -> str:
    text = _text(value, 24)
    return text if _NUMBER.match(text) else ""


def _camera(raw: Any, taken: set) -> Dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    url = _text(raw.get("url"), 300)
    if not _URL.match(url):
        return None
    cid = _text(raw.get("id"), 24)
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,24}", cid) or cid in taken:
        cid = "cam" + secrets.token_hex(3)
    taken.add(cid)
    return {"id": cid, "name": _text(raw.get("name"), 60) or cid, "url": url, "user": _text(raw.get("user"), 60),
            "password": _text(raw.get("password"), 120), "enabled": _bool(raw.get("enabled"), True)}


def clean(raw: Any, previous: Dict[str, Any] | None = None) -> Dict[str, Any]:
    """The document `raw` describes, complete. A camera sent without `password` keeps the one it had in `previous`."""
    raw = raw if isinstance(raw, dict) else {}
    d = copy.deepcopy(DEFAULTS)
    before = {c["id"]: c for c in (previous or {}).get("cameras", [])}
    taken: set = set()
    cams: List[Dict[str, Any]] = []
    for c in (raw.get("cameras") if isinstance(raw.get("cameras"), list) else [])[:MAX_CAMERAS]:
        cam = _camera(c, taken)
        if cam is None:
            continue
        if isinstance(c, dict) and "password" not in c and cam["id"] in before:
            cam["password"] = before[cam["id"]]["password"]
        cams.append(cam)
    d["cameras"] = cams

    w, rw = d["watch"], raw.get("watch") if isinstance(raw.get("watch"), dict) else {}
    w["on"] = _bool(rw.get("on"), w["on"])
    w["pre_s"], w["post_s"] = int(_num(rw.get("pre_s"), w["pre_s"], 0, 60)), int(_num(rw.get("post_s"), w["post_s"], 1, 300))
    w["max_s"] = int(_num(rw.get("max_s"), w["max_s"], 10, 3600))
    w["motion_area"] = _num(rw.get("motion_area"), w["motion_area"], 0.0005, 0.5)
    w["keep_days"] = int(_num(rw.get("keep_days"), w["keep_days"], 1, 365))
    ru = rw.get("upload") if isinstance(rw.get("upload"), dict) else {}
    w["upload"] = {"enabled": _bool(ru.get("enabled"), False), "target": _text(ru.get("target"), 300)}
    if not w["upload"]["target"]:
        w["upload"]["enabled"] = False

    a, ra = d["alarm"], raw.get("alarm") if isinstance(raw.get("alarm"), dict) else {}
    a["armed"] = _bool(ra.get("armed"), a["armed"])
    a["person_seconds"] = _num(ra.get("person_seconds"), a["person_seconds"], 0, 60)
    a["person_confidence"] = _num(ra.get("person_confidence"), a["person_confidence"], 0.2, 0.95)
    a["notify_app"] = _bool(ra.get("notify_app"), a["notify_app"])
    e, re_ = a["emergency_call"], ra.get("emergency_call") if isinstance(ra.get("emergency_call"), dict) else {}
    e["number"] = _number(re_.get("number")) or e["number"]
    e["language"] = _lang(re_.get("language"), e["language"])
    e["address"], e["situation"] = _text(re_.get("address")), _text(re_.get("situation"))
    e["enabled"] = _bool(re_.get("enabled"), False) and bool(e["address"])         # a call without an address is of no use
    rc = re_.get("confirm") if isinstance(re_.get("confirm"), dict) else {}
    e["confirm"] = {"required": _bool(rc.get("required"), False), "timeout_s": int(_num(rc.get("timeout_s"), 60, 5, 600)),
                    "on_timeout": rc.get("on_timeout") if rc.get("on_timeout") in ("call", "cancel") else "call"}
    rh = re_.get("shout") if isinstance(re_.get("shout"), dict) else {}
    phrases = rh.get("phrases") if isinstance(rh.get("phrases"), list) else []
    e["shout"] = {"enabled": _bool(rh.get("enabled"), False), "phrases": [t for t in (_text(x, 80) for x in phrases[:MAX_MESSAGES]) if t]}
    o, ro = a["owner_call"], ra.get("owner_call") if isinstance(ra.get("owner_call"), dict) else {}
    o["number"], o["language"] = _number(ro.get("number")), _lang(ro.get("language"), o["language"])
    o["enabled"] = _bool(ro.get("enabled"), False) and bool(o["number"])
    s, rs = a["siren"], ra.get("siren") if isinstance(ra.get("siren"), dict) else {}
    s["enabled"], s["max_volume"] = _bool(rs.get("enabled"), s["enabled"]), _bool(rs.get("max_volume"), s["max_volume"])
    m, rm = a["messages"], ra.get("messages") if isinstance(ra.get("messages"), dict) else {}
    m["enabled"], m["language"] = _bool(rm.get("enabled"), m["enabled"]), _lang(rm.get("language"), m["language"])
    m["pause_s"] = _num(rm.get("pause_s"), m["pause_s"], 0, 60)
    texts = rm.get("texts") if isinstance(rm.get("texts"), list) else []
    m["texts"] = [t for t in (_text(x) for x in texts[:MAX_MESSAGES]) if t]
    return d


def path(directory: Path | str) -> Path:
    return Path(directory) / FILE


def load(directory: Path | str) -> Dict[str, Any]:
    try:
        raw = json.loads(path(directory).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raw = {}
    return clean(raw)


def save(directory: Path | str, raw: Any) -> Dict[str, Any]:
    """Writes the document `raw` describes, over the one that is there, and returns it as kept."""
    doc = clean(raw, load(directory))
    target = path(directory)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(target.parent), prefix=".smarthome-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False, indent=1)
        os.replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return doc


def public(doc: Dict[str, Any]) -> Dict[str, Any]:
    """The document for the page: no camera password, only whether there is one."""
    out = copy.deepcopy(doc)
    for c in out["cameras"]:
        c["has_password"] = bool(c.pop("password", ""))
    return out


def stream_url(camera: Dict[str, Any]) -> str:
    """The camera's address with its user and password in it, as ffmpeg reads it."""
    url = camera["url"]
    if camera.get("user") and "@" not in url.split("//", 1)[1].split("/", 1)[0]:
        from urllib.parse import quote
        scheme, rest = url.split("//", 1)
        return f"{scheme}//{quote(camera['user'], safe='')}:{quote(camera.get('password', ''), safe='')}@{rest}"
    return url
