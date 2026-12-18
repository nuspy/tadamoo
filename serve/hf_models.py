"""Ready .basalt models published on Hugging Face, for the setup wizard (web/setup.js).

The repositories whose name says Qwen4, Qwen3.8 or DeepSeek and that hold .basalt files, most downloaded first. Every file is read from
its first 64 bytes (magic and format version) before it is listed: only a file the engine opens as it is appears, nothing to convert.
A listed file downloads through serve/downloads.py like a catalog entry: planned from the sizes and SHA-256 Hugging Face reports for the
revision read here. The list is kept in memory for TTL seconds."""
from __future__ import annotations

import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from serve import downloads

TTL = 6 * 3600
REPOS_MAX = 40
SEARCHES = ("basalt",)
FAMILIES = (("qwen4", "Qwen4", re.compile(r"qwen-?4(?![.\d])", re.I)), ("qwen3.8", "Qwen3.8", re.compile(r"qwen-?3\.8", re.I)),
            ("deepseek", "DeepSeek", re.compile(r"deepseek", re.I)))
UNCENSORED = re.compile(r"uncensor|abliterat|heretic|unbound|parasyte", re.I)
PREFIX = "hf:"

_lock = threading.Lock()
_cache: dict = {"at": 0.0, "models": [], "error": None}


def _family(text: str):
    for key, label, rx in FAMILIES:
        if rx.search(text):
            return key, label
    return None


def _get_json(url: str):
    token, _ = downloads.hf_token()
    with downloads._api_open(urllib.request.Request(url, headers=downloads._headers(token))) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def _search() -> list[dict]:
    """The model repositories that hold .basalt files and belong to one of the families, most downloaded first."""
    seen, out = set(), []
    for q in SEARCHES:
        url = (f"{downloads.ENDPOINT}/api/models?search={urllib.parse.quote(q)}&sort=downloads&direction=-1&limit=100"
               "&expand[]=downloads&expand[]=likes&expand[]=siblings&expand[]=sha&expand[]=gated&expand[]=cardData")
        for m in _get_json(url):
            rid = m.get("id") or ""
            if rid in seen or not downloads._REPO_RE.match(rid):
                continue
            files = [s.get("rfilename") for s in m.get("siblings") or [] if str(s.get("rfilename") or "").lower().endswith(".basalt")]
            fam = _family(rid) or next((f for f in (_family(x) for x in files) if f), None)
            if not files or not fam or not downloads._REV_RE.match(str(m.get("sha") or "")):
                continue
            seen.add(rid)
            card = m.get("cardData") if isinstance(m.get("cardData"), dict) else {}
            out.append({"repo": rid, "sha": m["sha"], "downloads": int(m.get("downloads") or 0), "likes": int(m.get("likes") or 0),
                        "gated": bool(m.get("gated")), "license": str(card.get("license") or ""), "family": fam, "files": files})
    out.sort(key=lambda r: -r["downloads"])
    return out[:REPOS_MAX]


def _ready(repo: str, sha: str, path: str) -> bool:
    """The file's first 64 bytes: the .basalt magic and the format version the engine reads."""
    from model_file import HEADER, LEGACY_VERSION, MAGIC, VERSION
    token, _ = downloads.hf_token()
    req = urllib.request.Request(downloads._resolve_url(repo, sha, path), headers=downloads._headers(token, {"Range": f"bytes=0-{HEADER.size - 1}"}))
    try:
        with downloads._api_open(req) as r:
            head = r.read(HEADER.size)
    except (urllib.error.URLError, OSError, ValueError):
        return False
    if len(head) < HEADER.size or head[:8] != MAGIC:
        return False
    return HEADER.unpack_from(head, 0)[1] in (LEGACY_VERSION, VERSION)


def _repo_files(r: dict) -> list[dict]:
    try:
        tree = downloads.repo_tree(r["repo"], r["sha"])
    except downloads.DownloadError:
        return []
    out = []
    for path in r["files"]:
        info = tree.get(path)
        if not info or not info["size"] or not (info.get("sha256") or info.get("git_oid")):
            continue
        try:
            downloads.safe_name(path)
        except downloads.DownloadError:
            continue
        if not _ready(r["repo"], r["sha"], path):
            continue
        name = path.rsplit("/", 1)[-1][:-len(".basalt")]
        out.append({"id": PREFIX + r["repo"] + ":" + path, "repo": r["repo"], "path": path, "name": name, "size": info["size"],
                    "family": r["family"][0], "family_label": r["family"][1], "downloads": r["downloads"], "likes": r["likes"],
                    "gated": r["gated"], "license": r["license"], "uncensored": bool(UNCENSORED.search(r["repo"] + " " + path)),
                    "revision": r["sha"], "url": f"{downloads.ENDPOINT}/{r['repo']}"})
    return out


def listing(refresh: bool = False) -> dict:
    """{"models": [...], "error": None or a message, "at": when it was read}: one row per ready file, most downloaded repository first."""
    with _lock:
        if not refresh and _cache["at"] and time.time() - _cache["at"] < TTL:
            return dict(_cache)
    try:
        repos = _search()
        with ThreadPoolExecutor(max_workers=8) as pool:
            rows = [f for files in pool.map(_repo_files, repos) for f in files]
        state = {"at": time.time(), "models": rows, "error": None}
    except (urllib.error.URLError, OSError, ValueError, downloads.DownloadError) as e:
        state = {"at": 0.0, "models": _cache["models"], "error": f"Hugging Face did not answer: {e}"}
    with _lock:
        if state["error"] is None or not _cache["models"]:
            _cache.update(state)
        return dict(state)


def find(entry_id: str) -> dict | None:
    """The download entry of a listed file (serve/downloads.py plans it like a catalog entry); None for an id the last listing does not hold."""
    if not isinstance(entry_id, str) or not entry_id.startswith(PREFIX):
        return None
    with _lock:
        row = next((m for m in _cache["models"] if m["id"] == entry_id), None)
    if row is None:
        return None
    lic = row["license"] or "the license on the model's page"
    return {"id": row["id"], "name": row["name"], "repo": row["repo"], "revision": row["revision"], "kind": "basalt", "convert": "ready",
            "folder": row["repo"].replace("/", "--"), "files": [row["path"]], "gated": row["gated"], "uncensored": row["uncensored"],
            "approx_bytes": row["size"], "notes": [],
            "license_info": {"name": lic, "url": row["url"],
                             "en": f"Published on Hugging Face by {row['repo'].split('/')[0]} under {lic}. Read it on the model's page before you use the model.",
                             "it": f"Pubblicato su Hugging Face da {row['repo'].split('/')[0]} con licenza {lic}. Leggila sulla pagina del modello prima di usarlo."}}
