"""What the agent can use besides its own tools: skills, plugins and MCP servers found on this PC, as a tree it searches on demand.

Listing every skill in the prompt costs thousands of tokens on every call, so the prompt carries only the top of the tree
(a few lines: the roots and how many entries each has) and two tools: `find_capability` searches the index (local FTS5, BM25) and
returns at most five entries, `load_capability` reads a skill, `read_capability` calls a tool a server declares read-only and
`call_capability` calls any tool of a server.

Discovery only reads. It reads names, descriptions, commands and the arguments of a command with anything that looks like a key
blanked out; it never reads a server's environment variables. What is found on this PC is the person's and usable; the person
turns an entry off in Settings, and a folder whose name ends in `.disabled` is off. What the harness finds online is installed only
when the person says so (tadamoo/discovery).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from tadamoo.mcp_apps import APP_CALL, AppError, normalize_settings, tool_ui, visible_to
from tadamoo.mcp_client import MCPToolError, clean_description, declares_read_only
from tadamoo.skills import parse_frontmatter
from tadamoo.tools.registry import ToolArgumentError

_WRITE_LOCK = threading.Lock()                           # one write of the index files at a time, whichever index makes it

ROOTS: Dict[str, Dict[str, str]] = {
    "vision": {"en": "Vision", "it": "Visione"},
    "documents": {"en": "Documents", "it": "Documenti"},
    "data": {"en": "Data", "it": "Dati"},
    "web": {"en": "Web", "it": "Web"},
    "code": {"en": "Code", "it": "Codice"},
    "audio_video": {"en": "Audio and video", "it": "Audio e video"},
    "knowledge": {"en": "Knowledge", "it": "Conoscenza"},
    "communication": {"en": "Communication", "it": "Comunicazione"},
    "other": {"en": "Other", "it": "Altro"},
}
VISION_ANALYSIS, VISION_GENERATION = "vision/analysis", "vision/generation"
RULES: List[Tuple[str, "re.Pattern[str]"]] = [(node, re.compile(rx, re.I)) for node, rx in (
    ("vision", r"\b(ocr|screenshots?|images?|vision|visual\w*|diagrams?|charts?|photos?|pictures?|figures?|png|jpe?g)\b"),
    ("documents", r"\b(pdf|docx|word|xlsx|spreadsheets?|powerpoint|pptx|markdown|documents?|slides?|presentations?)\b"),
    ("data", r"\b(csv|json|sql|database|analytics|dashboards?|pandas|datasets?|tabular)\b"),
    ("web", r"\b(web|browser|search|https?|urls?|scrap\w*|crawl\w*|websites?|chrome)\b"),
    ("code", r"\b(code|git|github|commits?|tests?|debug\w*|refactor\w*|lint\w*|compile\w*|python|javascript|typescript|repo|pull|review)\b"),
    ("audio_video", r"\b(audio|video|transcri\w*|speech|podcasts?|mp3|mp4|ffmpeg|voice)\b"),
    ("knowledge", r"\b(wiki|memory|knowledge|rag|notes|obsidian)\b"),
    ("communication", r"\b(email|mail|phone|calls?|slack|calendar|sms|whatsapp|messages?)\b"),
)]
GENERATION = re.compile(r"\b(generat\w*|draw\w*|render\w*|illustrat\w*|creat\w*|design\w*|retouch\w*|resiz\w*|text-to-image|edit\w*)\b", re.I)
ANALYSIS = re.compile(r"\b(ocr|analy\w*|read\w*|extract\w*|describe|inspect\w*|detect\w*|recogni\w*|critique|review\w*|understand\w*)\b", re.I)
# looking at a picture to say what is in it: a verb of reading next to a picture, or the name of the job; naming pictures is not enough
IMAGE_ANALYSIS = re.compile(r"\b(ocr|computer vision|(image|vision|visual|photo|picture)\s+(analysis|understanding|recognition|question\w*|captioning)|"
                            r"(analy\w*|read\w*|describ\w*|inspect\w*|recogni\w*|understand\w*|caption\w*|look\w* at|interpret\w*)\W+(?:\w+\W+){0,3}?"
                            r"(images?|photos?|pictures?|screenshots?|scans?|diagrams?|charts?|figures?))\b", re.I)
SECRET_FLAG = re.compile(r"(key|token|secret|passw|auth|bearer|credential)", re.I)
LONG_TOKEN = re.compile(r"^[A-Za-z0-9_\-./+=]{28,}$")
MAX_RESULTS = 5
STOP = frozenset("a an the of to in on for from with and or is are be it this that my me i do does you how what which into as at by use using want need please can could".split())
DESC_CHARS = 300
HIT_CHARS = 160


MAX_SKILL_DIRS = 50


def add_skill_folders(directory: Path, paths: Sequence[str | Path]) -> List[str]:
    """Names folders of skills the person chose (a --skills option) in the saved settings, so the Capabilities page lists what is in them. Only folders that exist are added; returns the folders now saved."""
    file = Path(directory) / "settings.json"
    data = _load_json(file)
    data = data if isinstance(data, dict) else {}
    saved = [str(x) for x in data.get("skill_dirs", []) if isinstance(x, str)]
    for p in paths:
        folder = str(Path(p).resolve())
        if Path(folder).is_dir() and folder not in saved:
            saved.append(folder)
    saved = saved[:MAX_SKILL_DIRS]
    if saved != data.get("skill_dirs"):
        data["skill_dirs"] = saved
        Path(directory).mkdir(parents=True, exist_ok=True)
        tmp = file.with_name(file.name + ".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False, sort_keys=True), encoding="utf-8")
        tmp.replace(file)
    return saved


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def redact_args(args: List[Any]) -> List[str]:
    """The arguments of a command as shown: the value after a flag that names a key, and anything that looks like one, is blanked."""
    out: List[str] = []
    blank_next = False
    for raw in args:
        a = str(raw)
        if blank_next:
            out.append("***")
            blank_next = False
        elif "=" in a and SECRET_FLAG.search(a.split("=", 1)[0]):
            out.append(a.split("=", 1)[0] + "=***")
        elif a.startswith("-") and SECRET_FLAG.search(a):
            out.append(a)
            blank_next = True
        elif LONG_TOKEN.match(a) and "/" not in a and "\\" not in a:
            out.append("***")
        else:
            out.append(a)
    return out


@dataclass
class Found:
    """What discovery learned about one entry, before its state is added."""
    id: str
    name: str
    kind: str                  # builtin, skill, mcp
    origin: str                # user, project, plugin:<name>, claude_desktop, builtin ...
    description: str
    tags: List[str]
    path: str = ""
    sha: str = ""
    command: str = ""          # for an MCP server: the command as shown, keys blanked
    raw_command: Optional[List[str]] = None      # what would be run; never written to disk
    url: str = ""              # for a remote MCP server: its address without query or fragment
    uses: List[str] = field(default_factory=list)  # for a skill: the MCP servers whose tools it names (mcp__<server>__<tool>)


def _disabled(path: Path) -> bool:
    return any(part.lower().endswith(".disabled") for part in path.parts)


def _split_tags(value: str) -> List[str]:
    return [t.strip().lower() for t in re.split(r"[,\[\]\s]+", value or "") if t.strip()][:12]


def _read_skill(path: Path, origin: str) -> Optional[Found]:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    meta, body = parse_frontmatter(text)
    name = (meta.get("name") or path.parent.name).strip()
    first = next((ln.strip() for ln in body.splitlines() if ln.strip() and not ln.startswith("#")), "")
    desc = " ".join((meta.get("description") or first).split())[:DESC_CHARS]
    tags = _split_tags(meta.get("tags", "")) + _split_tags(meta.get("category", ""))
    uses = sorted(set(m.group(1) for m in TOOL_OF_SERVER.finditer(text)))
    return Found(id=f"skill:{name}", name=name, kind="skill", origin=origin, description=desc, tags=tags, path=str(path), sha=_sha(text), uses=uses)


def _mcp_entries(config: Any, origin: str, source: str) -> List[Found]:
    """The servers in a config file: name, command and arguments; the `env` of a server is never looked at."""
    servers = config.get("mcpServers") if isinstance(config, dict) else None
    if servers is None and isinstance(config, dict) and config and all(isinstance(v, dict) and ("command" in v or "url" in v) for v in config.values()):
        servers = config                                       # a plugin's .mcp.json may list the servers at the top
    out: List[Found] = []
    for name, spec in (servers or {}).items():
        if not isinstance(spec, dict) or not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_\-.]{1,64}", name):
            continue
        cmd = spec.get("command")
        args = [str(a) for a in spec.get("args", [])] if isinstance(spec.get("args"), list) else []
        url = str(spec.get("url") or "")
        if isinstance(cmd, str) and cmd:
            raw = [cmd, *args]
            shown = " ".join([cmd, *redact_args(args)])
        elif url:
            raw, shown = None, url.split("?", 1)[0].split("#", 1)[0]
        else:
            continue
        out.append(Found(id=f"mcp:{name}", name=name, kind="mcp", origin=origin, description=f"MCP server: {shown}"[:DESC_CHARS], tags=["mcp"],
                         path=source, sha=_sha(json.dumps([cmd, args, url.split("?", 1)[0]])), command=shown, raw_command=raw,
                         url="" if raw else shown))
    return out


def _load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def mcp_spec_sha(command: str, args: List[str], url: str = "") -> str:
    """The hash that identifies a server: what it starts, with which arguments, or the address it is reached at."""
    return _sha(json.dumps([command, args, url.split("?", 1)[0]]))


def _record_found(rec: Any, origin: str, path: str) -> Optional[Found]:
    """An MCP server kept as a record ({name, command (a list), url, env, description}) by TaDaMoo, as an entry."""
    if not isinstance(rec, dict) or not re.fullmatch(r"[A-Za-z0-9_\-.]{1,64}", str(rec.get("name") or "")):
        return None
    command = rec.get("command") if isinstance(rec.get("command"), list) and rec.get("command") else None
    url = str(rec.get("url") or "")
    if command:
        command = [str(c) for c in command]
        shown = " ".join([command[0], *redact_args(command[1:])])
        sha = mcp_spec_sha(command[0], command[1:])
    elif url:
        shown, sha = url.split("?", 1)[0].split("#", 1)[0], mcp_spec_sha("", [], url)
    else:
        return None
    what = " ".join(str(rec.get("description") or "").split())[:DESC_CHARS - 40]
    return Found(id=f"mcp:{rec['name']}", name=rec["name"], kind="mcp", origin=origin, description=f"{what} (MCP server: {shown})"[:DESC_CHARS], tags=["mcp"],
                 path=path, sha=sha, command=shown, raw_command=command, url="" if command else shown)


def installed_entries(root: Path) -> List[Found]:
    """What TaDaMoo installed on the person's choice (tadamoo/discovery): the servers listed in installed.json and the skills in the skills folder."""
    out: List[Found] = []
    data = _load_json(root / "installed.json")
    for rec in ((data.get("items") if isinstance(data, dict) else None) or {}).values():
        if isinstance(rec, dict) and rec.get("kind") == "mcp" and (entry := _record_found(rec, "tadamoo", str(root / "installed.json"))):
            out.append(entry)
    skills = root / "skills"
    if skills.is_dir():
        for f in sorted(skills.rglob("SKILL.md")):
            if entry := _read_skill(f, "tadamoo"):
                out.append(entry)
    return out


def imported_dir(root: Path) -> Path:
    return Path(root) / "imported"


def imported_entries(root: Path) -> List[Found]:
    """What the person imported (tadamoo/importer): the copies of skills and MCP servers kept in the global space. The harness uses these, never
    the place they were imported from."""
    out: List[Found] = []
    base = imported_dir(root)
    if (base / "skills").is_dir():
        for f in sorted((base / "skills").rglob("SKILL.md")):
            if entry := _read_skill(f, "imported"):
                out.append(entry)
    if (base / "mcp").is_dir():
        for f in sorted((base / "mcp").glob("*.json")):
            if entry := _record_found(_load_json(f), "imported", str(f)):
                out.append(entry)
    return out


class Launch(list):
    """A command to start a server, with the environment to start it in; the environment is not part of the command."""
    env: Optional[Dict[str, str]] = None


TOOL_OF_SERVER = re.compile(r"mcp__([A-Za-z0-9_\-.]+?)__[A-Za-z0-9_\-]")


def installed_plugins(plugins: Path) -> List[Tuple[str, Path]]:
    """(name, folder) of each plugin installed in Claude Code, from its record of installed plugins: the folder of the version in use."""
    data = _load_json(plugins / "installed_plugins.json")
    table = data.get("plugins") if isinstance(data, dict) else None
    out: List[Tuple[str, Path]] = []
    for key, rows in (table or {}).items():
        row = rows[0] if isinstance(rows, list) and rows else rows
        where = row.get("installPath") if isinstance(row, dict) else None
        if isinstance(key, str) and isinstance(where, str) and Path(where).is_dir():
            out.append((key.split("@", 1)[0], Path(where)))
    return sorted(out)


def catalogue_plugins(plugins: Path) -> List[Dict[str, Any]]:
    """The plugins the marketplaces offer and that are not installed: name, marketplace, description, folder, and the skills and servers they would bring."""
    have = {name for name, _root in installed_plugins(plugins)}
    out: List[Dict[str, Any]] = []
    base = plugins / "marketplaces"
    for meta in sorted(base.glob("*/*/*/.claude-plugin/plugin.json")) if base.is_dir() else []:
        root = meta.parent.parent
        info = _load_json(meta) if meta.is_file() else {}
        name = str((info or {}).get("name") or root.name)
        if name in have or _disabled(root):
            continue
        skills = [f.parent.name for f in sorted(root.rglob("SKILL.md"))]
        servers = [x.name for m in sorted(root.rglob(".mcp.json")) for x in _mcp_entries(_load_json(m), "", str(m))]
        out.append({"name": name, "marketplace": root.relative_to(base).parts[0], "description": " ".join(str((info or {}).get("description") or "").split())[:DESC_CHARS],
                    "path": str(root), "skills": skills, "servers": servers})
    return out


def discover(workspace: Path, home: Optional[Path] = None, appdata: Optional[Path] = None, folders: Sequence[str] = ()) -> List[Found]:
    """Everything found, in a fixed order; the first of a name wins (the folders the person named, then their own, then the project's,
    then plugins')."""
    home = home or Path.home()
    appdata = appdata if appdata is not None else (Path(os.environ["APPDATA"]) if os.environ.get("APPDATA") else None)
    found: List[Found] = []

    def skills_in(base: Path, origin: str) -> None:
        if base.is_dir() and not _disabled(base):
            for f in sorted(base.rglob("SKILL.md")):
                if not _disabled(f) and (entry := _read_skill(f, origin)):
                    found.append(entry)

    for folder in folders:
        skills_in(Path(folder), "folder")
    skills_in(home / ".claude" / "skills", "user")
    skills_in(workspace / ".claude" / "skills", "project")
    skills_in(workspace / ".agents" / "skills", "project")
    plugins = home / ".claude" / "plugins"
    if plugins.is_dir() and not _disabled(plugins):
        # the plugins installed in Claude Code, each from its own folder; the marketplaces' folders are only catalogues of what can be installed
        for plugin, root in installed_plugins(plugins):
            for f in sorted(root.rglob("SKILL.md")):
                if not _disabled(f) and (entry := _read_skill(f, f"plugin:{plugin}")):
                    found.append(entry)
            for f in sorted(root.rglob(".mcp.json")):
                if not _disabled(f):
                    found += _mcp_entries(_load_json(f), f"plugin:{plugin}", str(f))
        skills_in(plugins / "synced", "plugin:synced")               # the skills Claude.ai keeps in step with the account
    for cfg, origin in ((home / ".claude.json", "user"), (workspace / ".mcp.json", "project"),
                        (appdata / "Claude" / "claude_desktop_config.json" if appdata else None, "claude_desktop")):
        if cfg is not None and cfg.is_file():
            data = _load_json(cfg)
            found += _mcp_entries(data, origin, str(cfg))
            if cfg.name == ".claude.json" and isinstance(data, dict):
                project = (data.get("projects") or {}).get(str(workspace)) if isinstance(data.get("projects"), dict) else None
                found += _mcp_entries(project, "project", str(cfg))
    unique: Dict[str, Found] = {}
    for e in found:
        unique.setdefault(e.id, e)
    return list(unique.values())


def classify(entry: Dict[str, Any], overrides: Optional[Dict[str, str]] = None) -> str:
    """The node of the tree an entry belongs to: the person's correction, else a declared tag, else the words of its description."""
    if overrides and overrides.get(entry["id"]) in node_names():
        return overrides[entry["id"]]
    for tag in entry.get("tags", []):
        if tag in ROOTS:
            return tag if tag != "vision" else (VISION_GENERATION if GENERATION.search(entry["description"]) and not ANALYSIS.search(entry["description"]) else VISION_ANALYSIS)
        if tag in node_names():
            return tag
    text = f"{entry['name']} {entry['description']} {' '.join(entry.get('tags', []))}".replace("_", " ").replace("-", " ")
    scores = [(len(set(m.group(0).lower() for m in rx.finditer(text))), -i, node) for i, (node, rx) in enumerate(RULES)]
    best = max(scores)
    if best[0] == 0:
        return "other"
    node = best[2]
    if node == "vision":
        if IMAGE_ANALYSIS.search(text):
            return VISION_ANALYSIS
        if GENERATION.search(text):
            return VISION_GENERATION
        rest = [s for s in scores if s[2] != "vision" and s[0] > 0]        # pictures only named: the subject it is really about
        return max(rest)[2] if rest else "other"
    return node


def node_names() -> List[str]:
    return [*ROOTS, VISION_ANALYSIS, VISION_GENERATION]


def root_of(node: str) -> str:
    return node.split("/", 1)[0]


class CapabilityIndex:
    """The entries found, their tree and the person's own settings, kept in one folder."""

    def __init__(self, directory: Path, workspace: Path, home: Optional[Path] = None, appdata: Optional[Path] = None) -> None:
        self.dir = Path(directory)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.workspace, self.home, self.appdata = Path(workspace), home, appdata
        self.online_hint = False                          # set when find_online_capability is offered: find_capability then points to it
        self.vault_dir: Optional[Path] = None             # where the keys a server installed by TaDaMoo asks for are read from, when it starts
        self.activate: Optional[Callable[[str], Optional[str]]] = None    # turns on a builtin's tools for this conversation; None or "not mine" means try the next thing
        self._lock = threading.RLock()
        self.entries: List[Dict[str, Any]] = []
        self._raw: Dict[str, List[str]] = {}
        self._seen: Any = None                            # the index file as this index last wrote or read it (follow)
        self.refresh()
        self.started_ids = {e["id"] for e in self.entries if e["state"] != "off"}     # what was usable when the conversation began

    # -- reading and writing the person's own choices -----------------------------------------------------

    def _file(self, name: str) -> Path:
        return self.dir / name

    def settings(self) -> Dict[str, Any]:
        data = _load_json(self._file("settings.json"))
        data = data if isinstance(data, dict) else {}
        return {"visual": data.get("visual") if isinstance(data.get("visual"), str) else "builtin",
                "off": [str(x) for x in data.get("off", []) if isinstance(x, str)],
                "skill_dirs": [str(x) for x in data.get("skill_dirs", []) if isinstance(x, str)][:MAX_SKILL_DIRS],
                "apps": normalize_settings(data.get("apps"))}

    def folders_changed(self) -> bool:
        """Whether the folders named in the settings are not the ones the last scan looked in."""
        return self.settings()["skill_dirs"] != getattr(self, "_scanned_dirs", [])

    def _write(self, name: str, data: Any) -> None:
        tmp = self._file(name + ".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False, sort_keys=True), encoding="utf-8")
        tmp.replace(self._file(name))

    def overrides(self) -> Dict[str, str]:
        data = _load_json(self._file("overrides.json"))
        return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}

    def save_settings(self, **changes: Any) -> Dict[str, Any]:
        current = self.settings()
        current.update(changes)
        self._write("settings.json", current)
        self.refresh(rescan=False)
        return self.settings()

    # -- the index ------------------------------------------------------------------------------------------

    def _builtins(self) -> List[Dict[str, Any]]:
        out = self._core_builtins()
        if self.vault_dir:                                                       # without a vault there are no codes to give
            out.append({"id": "builtin:authenticator", "name": "Two-step codes (2FA)", "kind": "builtin", "origin": "builtin", "path": "", "sha": "", "command": "",
                        "description": "Gives the one-time code a site asks for after the password, from the person's vault. Load it to see how.",
                        "tags": ["2fa", "totp", "authenticator", "otp", "code", "login", "vault"], "forced_node": "other"})
        return out

    def _core_builtins(self) -> List[Dict[str, Any]]:
        from tadamoo import selfmade
        return selfmade.index_entries() + [
            {"id": "builtin:vision", "name": "The model's vision", "kind": "builtin", "origin": "builtin", "path": "", "sha": "", "command": "",
             "description": "Reads an image with the vision projector of the loaded model, with a crop and zoom for fine detail.",
             "tags": ["vision"], "forced_node": VISION_ANALYSIS},
            {"id": "builtin:phone_media", "name": "Audio and video with the voice service", "kind": "builtin", "origin": "builtin", "path": "", "sha": "", "command": "",
             "description": "Transcribes an audio or video file with the voice service.", "tags": ["audio_video"], "forced_node": "audio_video"},
            {"id": "builtin:orchestration", "name": "Messaging other conversations", "kind": "builtin", "origin": "builtin", "path": "", "sha": "", "command": "",
             "description": "Send a message to another conversation, see whether it is free, start a new one on a task of its own, or make a "
                            "schedule of your own. load_capability turns these tools on for the rest of this conversation.",
             "tags": ["orchestration", "sessions", "messages", "cron", "schedules"], "forced_node": "other"},
        ]

    def _stamp(self) -> Any:
        try:
            st = self._file("index.json").stat()
            return (st.st_mtime_ns, st.st_size)
        except OSError:
            return None

    def follow(self) -> bool:
        """Reads the folders again when another process (the server, after an install, a removal or a switch) rewrote the index since this one
        last saw it; returns whether it did. Nothing is written, so two conversations never wake each other."""
        stamp = self._stamp()
        if stamp is None or stamp == self._seen:
            return False
        self.refresh(write=False)
        self._seen = stamp
        return True

    def changes(self) -> str:
        """What is usable now and was not when the conversation began, and the reverse, in one line; "" when nothing changed."""
        now = {e["id"] for e in self.entries if e["state"] != "off"}
        new, gone = sorted(now - self.started_ids), sorted(self.started_ids - now)
        parts = ([f"new: {', '.join(new[:8])}" + (f" and {len(new) - 8} more" if len(new) > 8 else "")] if new else []) +                 ([f"removed or off: {', '.join(gone[:8])}" + (f" and {len(gone) - 8} more" if len(gone) > 8 else "")] if gone else [])
        return "; ".join(parts) + (" (find_capability, load_capability, call_capability; in run_script caps.* and mcp.*)" if new else "") if parts else ""

    def refresh(self, rescan: bool = True, write: bool = True) -> List[Dict[str, Any]]:
        with self._lock:
            if rescan or not self.entries:
                self._scanned_dirs = self.settings()["skill_dirs"]
                found = imported_entries(self.dir)                  # the copies the person imported come first: they win over a same name elsewhere
                found += [e for e in discover(self.workspace, self.home, self.appdata, self._scanned_dirs) if e.id not in {f.id for f in found}]
                found += [e for e in installed_entries(self.dir) if e.id not in {f.id for f in found}]
                self._raw = {f.id: f.raw_command for f in found if f.raw_command}
                self._urls = {f.id: f.url for f in found if f.url}
                base = [{"id": f.id, "name": f.name, "kind": f.kind, "origin": f.origin, "path": f.path, "sha": f.sha, "command": f.command,
                         "description": f.description, "tags": f.tags, **({"remote": True} if f.url else {}), **({"uses": f.uses} if f.uses else {})} for f in found]
                self._base = self._builtins() + base
            overrides, off = self.overrides(), set(self.settings()["off"])
            entries = []
            for b in self._base:
                e = {k: v for k, v in b.items() if k != "forced_node"}
                e["node"] = b.get("forced_node") or classify(e, overrides)
                e["state"] = "off" if e["kind"] != "builtin" and e["id"] in off else "approved"
                entries.append(e)
            self.entries = entries
            if write:
                with _WRITE_LOCK:                            # another index over the same folder may write at the same moment
                    self._write("index.json", {"entries": entries})
                    (self.dir / "skills.md").write_text(self.skills_md(), encoding="utf-8")
                self._seen = self._stamp()
            return entries

    def get(self, entry_id: str) -> Optional[Dict[str, Any]]:
        return next((e for e in self.entries if e["id"] == entry_id), None)

    def move(self, entry_id: str, node: str) -> Dict[str, Any]:
        if self.get(entry_id) is None:
            raise KeyError(entry_id)
        if node not in node_names():
            raise ValueError(f"node must be one of: {', '.join(node_names())}")
        over = self.overrides()
        over[entry_id] = node
        self._write("overrides.json", over)
        self.refresh(rescan=False)
        return self.get(entry_id)

    def review(self, entry_id: str) -> Dict[str, Any]:
        """What an entry is, to read: the text of a skill or the command of a server."""
        e = self.get(entry_id)
        if e is None or e["kind"] == "builtin":
            raise KeyError(entry_id)
        body = ""
        if e["kind"] == "skill":
            try:
                text = Path(e["path"]).read_text(encoding="utf-8", errors="replace")
                body = parse_frontmatter(text)[1].strip()[:20_000]
            except OSError:
                body = ""
        return {"entry": e, "text": body or e["command"]}

    # -- search -------------------------------------------------------------------------------------------------

    @staticmethod
    def _terms(query: str) -> List[str]:
        """The words of a query that carry meaning, as FTS5 prefix terms: all of them together first, then any of them."""
        words = [w for w in re.findall(r"[a-z0-9]+", query.lower()) if len(w) > 1 and w not in STOP][:10]
        if not words:
            return []
        quoted = [f'"{w}"*' for w in words]
        return [" AND ".join(quoted), " OR ".join(quoted)] if len(quoted) > 1 else quoted

    def search(self, query: str, node: str = "", kind: str = "", limit: int = MAX_RESULTS) -> List[Dict[str, Any]]:
        queries = self._terms(query)
        usable = [e for e in self.entries if e["state"] != "off"]
        if not queries:
            return []
        conn = sqlite3.connect(":memory:")
        try:
            conn.execute("CREATE VIRTUAL TABLE t USING fts5(name, tags, node, description, id UNINDEXED, tokenize='unicode61 remove_diacritics 2')")
            conn.executemany("INSERT INTO t VALUES (?,?,?,?,?)", [(e["name"].replace("-", " ").replace("_", " "), " ".join(e["tags"]), e["node"].replace("/", " "),
                                                                     e["description"], e["id"]) for e in usable])
            rows, seen = [], set()
            for q in queries:
                for (eid,) in conn.execute("SELECT id FROM t WHERE t MATCH ? ORDER BY bm25(t, 10.0, 5.0, 3.0, 1.0), id LIMIT 60", (q,)).fetchall():
                    if eid not in seen:
                        seen.add(eid)
                        rows.append((eid,))
        except sqlite3.OperationalError:
            return []
        finally:
            conn.close()
        by_id = {e["id"]: e for e in usable}
        out = []
        for (eid,) in rows:
            e = by_id[eid]
            if node and not (e["node"] == node or e["node"].startswith(node + "/")):
                continue
            if kind and e["kind"] != kind:
                continue
            out.append({"id": e["id"], "name": e["name"], "kind": e["kind"], "node": e["node"], "state": e["state"], "description": e["description"][:HIT_CHARS]})
            if len(out) >= max(1, min(limit, MAX_RESULTS)):
                break
        return out

    # -- views ----------------------------------------------------------------------------------------------------

    def counts(self) -> Dict[str, int]:
        out: Dict[str, int] = {r: 0 for r in ROOTS}
        for e in self.entries:
            if e["state"] != "off":
                out[root_of(e["node"])] += 1
        return out

    def top_of_tree(self) -> str:
        """The few lines that sit in the prompt: the roots with their counts, in a fixed order."""
        c = self.counts()
        return ("Capabilities you can look up with find_capability (skills, plugins, MCP servers): " +
                ", ".join(f"{ROOTS[r]['en'].lower()} {c[r]}" for r in ROOTS if c[r]) + ".")

    def skills_md(self) -> str:
        """The index as a page to read and rearrange, one section per root."""
        lines = ["# Capabilities", "", "Generated from `index.json`; edit nothing here, move an entry in Settings.", ""]
        for root in ROOTS:
            mine = [e for e in self.entries if root_of(e["node"]) == root]
            if not mine:
                continue
            lines.append(f"## {ROOTS[root]['en']}" + (" (visual analysis)" if root == "vision" else ""))
            for e in sorted(mine, key=lambda x: (x["node"], x["name"].lower())):
                lines.append(f"- **{e['name']}** — {e['description'][:140]}  \n  `{e['id']}` · {e['kind']} · {e['origin']} · {e['node']} · {e['state']}")
            lines.append("")
        return "\n".join(lines)

    def visual_options(self) -> List[Dict[str, str]]:
        """The choices for visual analysis: the model's own, then what was found in the vision/analysis branch, then none."""
        out = [{"id": "builtin", "label": "The model's own vision", "state": "approved"}]
        out += [{"id": e["id"], "label": e["name"], "state": e["state"], "origin": e["origin"], "kind": e["kind"]}
                for e in self.entries if e["node"] == VISION_ANALYSIS and e["kind"] != "builtin" and e["state"] != "off"]
        out.append({"id": "none", "label": "None", "state": "approved"})
        return out

    # -- using an entry ---------------------------------------------------------------------------------------------

    def body(self, entry_id: str) -> str:
        """The instructions of a skill, read now; for a builtin with an activator, turns it on instead and returns its confirmation."""
        e = self.get(entry_id)
        if e is None:
            raise KeyError(f"No capability '{entry_id}'. Search with find_capability.")
        if e["kind"] == "builtin" and self.activate is not None:
            said = self.activate(entry_id)
            if said is not None:
                return said
        if e["kind"] == "builtin":
            from tadamoo import selfmade
            own = selfmade.body(entry_id)                    # a capability TaDaMoo developed for itself: what it does, when, and its tools
            if own is not None:
                return own
        if e["kind"] != "skill":
            raise ValueError(f"'{entry_id}' is not a skill: use call_capability for a server.")
        if e["state"] == "off":
            raise PermissionError(f"'{entry_id}' is turned off by the person in Settings, under Capabilities.")
        text = Path(e["path"]).read_text(encoding="utf-8", errors="replace")
        return parse_frontmatter(text)[1].strip()

    def command(self, entry_id: str) -> List[str]:
        e = self.get(entry_id)
        if e is None or e["kind"] != "mcp":
            raise KeyError(f"No MCP server '{entry_id}'.")
        if e["state"] == "off":
            raise PermissionError(f"'{entry_id}' is turned off by the person in Settings, under Capabilities.")
        raw = self._raw.get(entry_id)
        if not raw:
            raise ValueError(f"'{entry_id}' is a remote server: it is reached at an address, not started.")
        return raw

    def target(self, entry_id: str) -> Any:
        """What a server is reached with: the command to start (a list) or the address of a remote one (a string)."""
        try:
            command = self.command(entry_id)
        except ValueError:
            url = getattr(self, "_urls", {}).get(entry_id)
            if not url:
                raise
            return url
        launch = Launch(command)
        e = self.get(entry_id)
        if e is not None and e["origin"] in ("tadamoo", "imported"):
            from tadamoo.discovery.installed import InstalledStore, launch_env
            record = InstalledStore(self.dir).get(entry_id) if e["origin"] == "tadamoo" else _load_json(Path(e["path"]))
            if record and record.get("env"):
                launch.env = launch_env(record, self.vault_dir)        # a missing key is a ValueError that names the vault entry
        return launch

    def remote_servers(self) -> List[Dict[str, Any]]:
        """The remote servers found, with their address: [{"id", "name", "url", "state"}]."""
        urls = getattr(self, "_urls", {})
        return [{"id": e["id"], "name": e["name"], "url": urls[e["id"]], "state": e["state"]} for e in self.entries if e["id"] in urls]


RESTARTS_MAX = 3               # a server whose process ended is started again at most this many times ...
RESTART_WINDOW_S = 300         # ... in this time; then it stays off until the window has passed
LIST_TOOLS_MAX = 40            # tools of a server listed in one answer; the rest are reached with `query`
SEARCH_TOOLS_MAX = 5           # tools a `query` answers with, each with its whole definition


def _schema(tool: Dict[str, Any]) -> Dict[str, Any]:
    schema = tool.get("inputSchema")
    return schema if isinstance(schema, dict) else {"type": "object", "properties": {}}


def _signature(tool: Dict[str, Any]) -> str:
    """`name(city*: string, days: integer)`: the arguments of a tool in one line, a star on the required ones."""
    schema = _schema(tool)
    required = set(schema.get("required") or [])
    parts = [f"{k}{'*' if k in required else ''}: {(v.get('type') if isinstance(v, dict) else None) or 'any'}" for k, v in (schema.get("properties") or {}).items()]
    return f"{tool['name']}({', '.join(parts)})"


def _definition(tool: Dict[str, Any]) -> str:
    """A tool's whole definition for the model: its description, the schema of its arguments and, if the server gave one, of its result."""
    lines = [_signature(tool), clean_description(tool.get("description")) or "(no description)",
             "input schema: " + json.dumps(_schema(tool), ensure_ascii=False)]
    if isinstance(tool.get("outputSchema"), dict):
        lines.append("result schema: " + json.dumps(tool["outputSchema"], ensure_ascii=False))
    return "\n".join(lines)


def _matching(tools: List[Dict[str, Any]], query: str) -> List[Dict[str, Any]]:
    words = [w for w in re.findall(r"[a-z0-9]+", query.lower()) if len(w) > 1]
    scored = []
    for t in tools:
        name = t["name"].lower()
        hay = name + " " + clean_description(t.get("description")).lower()
        score = sum(3 if w in name else 1 for w in words if w in hay)
        if score:
            scored.append((-score, t["name"], t))
    return [t for _, _, t in sorted(scored, key=lambda x: x[:2])[:SEARCH_TOOLS_MAX]]


def _handed(hub: Any, app: Optional[Dict[str, Any]], host: Any, shown: Optional[str]) -> None:
    """The whole result of a call that has just ended goes to the app that asked for it, or to the page that shows the app the model's call returned."""
    raw = getattr(getattr(hub, "client", None), "take_raw", lambda: None)()
    if app is not None:
        app["raw"] = raw
    elif host is not None:
        host.finish(shown, raw)


def register_capability_tools(registry: Any, index: CapabilityIndex, hub_factory: Optional[Callable[[str, List[str]], Any]] = None,
                              present: Optional[Dict[str, bool]] = None) -> None:
    """`hub_factory(id, command)` starts a server and returns an object with `tools` (the server's tool definitions) and `call(tool, arguments)`.

    `find_capability`, `load_capability`, `read_capability` and `call_capability`: four fixed definitions however many entries there are.
    `read_capability` calls only a tool its server declares read-only, so it is a pure operation; `call_capability` calls any tool.
    `present` (this conversation's `phone`/`browser`/`computer`/`vault`/`voice`/`mcp`): when a query names one of these and it is absent, an
    empty search says so plainly (tadamoo/awareness.py), instead of letting a built-in that is simply off be mistaken for something to keep
    searching or working around."""
    from tadamoo.tools.registry import EffectClass
    hubs: Dict[str, Any] = {}

    def drop_servers() -> int:
        """Stops the servers started so far; the next call to one starts it again with the command and the keys the index has by then."""
        count = len(hubs)
        host = getattr(registry, "mcp_apps", None)
        for server_id in list(hubs):
            if host is not None:
                host.forget_server(server_id)
        for hub in list(hubs.values()):
            try:
                getattr(hub, "close", lambda: None)()
            except Exception:
                pass
        hubs.clear()
        return count

    index.drop_servers = drop_servers
    restarts: Dict[str, List[float]] = {}
    starting = threading.Lock()

    def started(id: str, target: Any) -> Any:
        """The server of an entry, started now if it is not, or again if its process has ended since (with the command and the keys
        the index has now). A server that keeps ending is not started again more than RESTARTS_MAX times in RESTART_WINDOW_S."""
        with starting:
            hub = hubs.get(id)
            if hub is not None and getattr(hub, "alive", lambda: True)():
                return hub
            now = time.monotonic()
            recent = [t for t in restarts.get(id, []) if now - t < RESTART_WINDOW_S]
            words = ""
            if hub is not None:
                words = getattr(hub, "last_words", lambda: "")()
                hubs.pop(id, None)
                try:
                    hub.close()
                except Exception:
                    pass
            if len(recent) >= RESTARTS_MAX:
                raise RuntimeError(f"the server stopped {len(recent) + 1} times in {RESTART_WINDOW_S // 60} minutes and is not started again for now"
                                   + (f"; its last words: {words}" if words else ""))
            if hub is not None:
                restarts[id] = recent + [now]
            hubs[id] = hub_factory(id, target)
            return hubs[id]

    def server_for(id: str) -> Any:
        """The started server of an entry (started now if it is not), for what is not a call of the model: an app's own requests."""
        if hub_factory is None:
            raise AppError("Calling servers is not available in this conversation.")
        return started(id, index.target(id))

    index.server_for = server_for

    def find_capability(query: str, node: str = "", kind: str = "") -> str:
        index.follow()
        hits = index.search(query, node, kind)
        if not hits:
            if present is not None:
                from tadamoo.awareness import missing_feature_note
                note = missing_feature_note(query, present)
                if note:
                    return f"This is a built-in of TaDaMoo, not a skill or a server to find: {note}. Searching further or working around it will not help; tell the person."
            hint = (" If what you need usually exists as an MCP server or a skill, find_online_capability looks for one online and the person chooses."
                    if index.online_hint else "")
            return "Nothing found. Try other words, or a node: " + ", ".join(node_names()) + "." + hint
        return "\n".join(f"{h['id']} [{h['kind']}, {h['node']}] {h['name']}: {h['description']}" for h in hits)

    def load_capability(id: str) -> str:
        index.follow()
        try:
            return index.body(id)
        except (KeyError, ValueError, PermissionError) as exc:
            return str(exc.args[0] if exc.args else exc)

    def use(id: str, tool: str, arguments: Optional[Dict[str, Any]], describe: bool, query: str, read_only: bool) -> str:
        index.follow()
        try:
            cmd = index.target(id)
        except (KeyError, ValueError, PermissionError) as exc:
            return str(exc.args[0] if exc.args else exc)
        if hub_factory is None:
            return "Calling servers is not available in this conversation."
        try:
            hub = started(id, cmd)
            app = APP_CALL.get()
            who = "app" if app else "model"                       # a tool whose visibility leaves the model out is not the model's to see or call (MCP Apps)
            tools = [t for t in hub.tools if isinstance(t, dict) and t.get("name") and visible_to(t, who)]
            if not tool and query:
                found = _matching(tools, query)
                return "\n\n".join(_definition(t) for t in found) or "No tool of this server matches those words. Leave `query` empty to list its tools."
            if not tool:
                if not tools:
                    return "The server offers no tools."
                lines = [f"{_signature(t)}{' [read-only]' if declares_read_only(t) else ''}: {clean_description(t.get('description'))[:200]}" for t in tools[:LIST_TOOLS_MAX]]
                if len(tools) > LIST_TOOLS_MAX:
                    lines.append(f"... and {len(tools) - LIST_TOOLS_MAX} more tools: pass `query` with words to find them.")
                return "\n".join(lines + ["A star marks a required argument. Pass the tool's name and describe=true for its whole definition."])
            definition = next((t for t in tools if t["name"] == tool), None)
            if definition is None:
                return f"The server has no tool '{tool}'. Its tools: {', '.join(t['name'] for t in tools[:LIST_TOOLS_MAX]) or 'none'}."
            if describe:
                return _definition(definition)
            if read_only and not declares_read_only(definition):
                return f"The server does not declare '{tool}' read-only, so read_capability does not call it: use call_capability."
            host = None if app else getattr(registry, "mcp_apps", None)
            shown = host.begin(id, definition, arguments or {}) if host is not None else None      # a tool tied to a page: the person sees the app while the tool runs
            try:
                text = hub.call(tool, arguments or {})
            except ToolArgumentError as exc:
                if host is not None:
                    host.fail(shown, str(exc))
                return f"{exc} The tool's definition:\n{_definition(definition)}"
            except MCPToolError:
                _handed(hub, app, host, shown)
                raise
            except Exception as exc:
                if host is not None:
                    host.fail(shown, f"{type(exc).__name__}: {exc}")
                if not getattr(hub, "alive", lambda: True)():          # it died during the call: not called again by itself, the tool may have done its work
                    words = getattr(hub, "last_words", lambda: "")()
                    return (f"The server stopped during the call of '{tool}': whether the tool did its work is not known, so check before calling it again. "
                            "It is started again at the next call." + (f" Its last words: {words}" if words else ""))
                raise
            _handed(hub, app, host, shown)
            return text
        except MCPToolError as exc:
            return f"The tool '{tool}' ran and reported an error: {exc}"
        except Exception as exc:
            return f"The server could not be used: {type(exc).__name__}: {exc}"

    def server_id(id: str) -> str:
        """The id as find_capability shows it: "mcp:name". A model often drops the prefix; the name alone finds the same server."""
        return id if index.get(id) is not None or index.get("mcp:" + id) is None else "mcp:" + id

    def call_capability(id: str, tool: str = "", arguments: Optional[Dict[str, Any]] = None, describe: bool = False, query: str = "") -> str:
        return use(server_id(id), tool, arguments, describe, query, False)

    def read_capability(id: str, tool: str = "", arguments: Optional[Dict[str, Any]] = None, describe: bool = False, query: str = "") -> str:
        return use(server_id(id), tool, arguments, describe, query, True)

    obj = lambda props, req: {"type": "object", "properties": props, "required": req}
    registry.register("find_capability", "Looks up skills, plugins and MCP servers by what you need (five results at most). " + index.top_of_tree(),
                      obj({"query": {"type": "string", "description": "What you want to do"}, "node": {"type": "string", "description": "optional: a node such as vision/analysis, documents, web"},
                           "kind": {"type": "string", "enum": ["skill", "mcp", "builtin"]}}, ["query"]), EffectClass.PURE, find_capability, untrusted=True)
    registry.register("load_capability", "Reads the instructions of a skill found with find_capability.",
                      obj({"id": {"type": "string"}}, ["id"]), EffectClass.PURE, load_capability)
    call_props = {"id": {"type": "string"}, "tool": {"type": "string"}, "arguments": {"type": "object"},
                  "describe": {"type": "boolean", "description": "Return the tool's definition instead of calling it"},
                  "query": {"type": "string", "description": "With no `tool`: words to find tools of this server"}}
    how = ("Leave `tool` empty to list the server's tools with their arguments, or give `query` words to find some and read their whole definitions. "
           "With `tool` and describe=true you get that tool's definition (arguments and result schema) without calling it.")
    registry.register("read_capability", "Like call_capability, but only for a tool its server declares read-only (the list marks them [read-only]).",
                      obj(call_props, ["id"]), EffectClass.PURE, read_capability, untrusted=True, outward=True)
    registry.register("call_capability", "Calls any tool of an MCP server found with find_capability. " + how,
                      obj(call_props, ["id"]), EffectClass.IRREVERSIBLE, call_capability, untrusted=True, outward=True)
