"""The settings dictionary (docs/setting-dictionary.md) as data, and the one way a setting is read and changed from a conversation.

The document is the only source: one entry for each setting, with its tags, what it is for, its limits, the file that keeps it and the route of the
server that changes it. Nothing here writes a settings file: a change goes through the same route the page uses, with the same checks, then the
value is read again, so what is reported is what the server really keeps."""
from __future__ import annotations

import json
import re
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

BOOK = Path(__file__).resolve().parents[1] / "docs" / "setting-dictionary.md"
WHO = ("agent", "ask", "person")
MACHINE = "Machine Default"
Call = Callable[..., Any]                    # call(method, path, payload=None) -> the JSON answer


class SettingError(ValueError):
    """A sentence for the model: what was wrong and what to do."""


@dataclass
class Entry:
    id: str
    name: str = ""
    tags: List[str] = field(default_factory=list)
    what: str = ""
    kind: str = "t"
    default: str = ""
    file: str = ""
    read: str = ""
    base: str = ""
    write: str = ""
    body: str = ""
    applies: str = ""
    page: str = ""
    who: str = "agent"
    text: str = ""

    def said(self) -> str:
        return self.text


_CODE = re.compile(r"`([^`]*)`")


def parse(text: str) -> Dict[str, Entry]:
    out: Dict[str, Entry] = {}
    for block in re.split(r"(?m)^### ", text)[1:]:
        block = re.split(r"(?m)^## ", block)[0].rstrip()
        head, _, rest = block.partition("\n")
        e = Entry(id=head.strip(), text="### " + block)
        for line in rest.splitlines():
            m = re.match(r"- (\w+): (.*)$", line)
            if not m:
                continue
            key, value = m.groups()
            codes = _CODE.findall(value)
            if key == "tags":
                e.tags = [t.lstrip("#") for t in value.split()]
            elif key == "values":
                e.kind = codes[0] if codes else "t"
            elif key == "read" and codes:
                e.read, e.base = codes[0].split(" ", 1)[-1], codes[1] if len(codes) > 1 else ""
            elif key == "write" and codes:
                e.write, e.body = codes[0].split(" ", 1)[-1], codes[1] if len(codes) > 1 else ""
            elif key == "who":
                e.who = value.split()[0].rstrip(",:;")
            elif key in ("name", "what", "default", "file", "applies", "page"):
                setattr(e, key, value)
        out[e.id] = e
    return out


_cache: Tuple[Any, Dict[str, Entry]] = (None, {})


def load(path: Path = BOOK) -> Dict[str, Entry]:
    global _cache
    try:
        stamp = (str(path), path.stat().st_mtime_ns)
    except OSError:
        return {}
    if _cache[0] != stamp:
        _cache = (stamp, parse(path.read_text(encoding="utf-8")))
    return _cache[1]


# ---------------------------------------------------------------------------------------------------------------- search

def _words(text: str) -> List[str]:
    return [w for w in re.findall(r"[a-z0-9àèéìòù]+", text.lower().replace("_", " ")) if len(w) > 1]


def _same(a: str, b: str) -> bool:
    return a == b or (min(len(a), len(b)) >= 4 and (a.startswith(b[:-1]) or b.startswith(a[:-1])))     # voce/voci, permission/permissions


def search(book: Dict[str, Entry], query: str = "", tag: str = "", limit: int = 15) -> List[Entry]:
    tags = [t.lstrip("#").lower() for t in re.split(r"[\s,]+", tag) if t.strip("#")]
    wanted = _words(query)
    rows = []
    for e in book.values():
        if tags and not all(any(_same(t, x) for x in e.tags) for t in tags):
            continue
        in_id, in_name, in_what = _words(e.id.replace(".", " ")), _words(e.name), _words(e.what)
        score, met = 0.0, 0
        for w in wanted:
            s = max((5 if any(_same(w, x) for x in in_id) else 0), (4 if any(_same(w, x) for x in in_name) else 0),
                    (3 if any(_same(w, x) for x in e.tags) else 0), (1 if any(_same(w, x) for x in in_what) else 0))
            score, met = score + s, met + bool(s)
        if wanted and not met:
            continue
        rows.append((-met, -score, len(rows), e))
    return [r[3] for r in sorted(rows, key=lambda r: r[:3])][:limit]


# ---------------------------------------------------------------------------------------------------------------- values

def check(kind: str, value: Any) -> Any:
    """The value in the type the setting has, within its limits; SettingError says the limits."""
    code, _, rest = kind.partition(" ")
    if isinstance(value, str) and code in "bifjl":
        try:
            value = json.loads(value)
        except ValueError:
            low = value.strip().lower()
            if code == "b" and low in ("on", "off", "yes", "no"):
                value = low in ("on", "yes")
            elif code == "l":
                value = [x.strip() for x in value.split(",") if x.strip()]
            else:
                raise SettingError(f"the value is {describe(kind)}") from None
    ok = True
    if code == "b":
        ok = isinstance(value, bool)
    elif code in "if":
        if isinstance(value, float) and code == "i" and value.is_integer():
            value = int(value)
        ok = isinstance(value, int if code == "i" else (int, float)) and not isinstance(value, bool)
        lo, hi = (rest.split() + ["*", "*"])[:2]
        ok = ok and (lo == "*" or value >= float(lo)) and (hi == "*" or value <= float(hi))
    elif code == "e":
        said = value if isinstance(value, str) else json.dumps(value)
        ok = said in rest.split(",")
        value = json.loads(said) if ok and re.fullmatch(r"\d+(\.\d+)?", said) else said
    elif code == "t":
        value = value if isinstance(value, str) else json.dumps(value)
        ok = not rest or len(value) <= int(rest)
    elif code == "l":
        ok = isinstance(value, list)
    elif code == "j":
        ok = isinstance(value, (dict, list))
    if not ok:
        raise SettingError(f"the value is {describe(kind)}")
    return value


def describe(kind: str) -> str:
    code, _, rest = kind.partition(" ")
    if code == "b":
        return "true or false"
    if code in "if":
        lo, hi = (rest.split() + ["*", "*"])[:2]
        what = "a whole number" if code == "i" else "a number"
        return what + (f" from {lo} to {hi}" if "*" not in (lo, hi) else f" from {lo}" if lo != "*" else f" up to {hi}" if hi != "*" else "")
    if code == "e":
        return "one of " + ", ".join(x or "(empty)" for x in rest.split(","))
    if code == "t":
        return f"text of at most {rest} characters" if rest else "text"
    return "a list" if code == "l" else "a JSON object"


def dig(data: Any, path: str) -> Any:
    """`a.b.c` in a JSON answer; `list[id=x]` takes the row whose id is x. KeyError when it is not there."""
    for part in [p for p in re.split(r"\.(?![^\[]*\])", path) if p]:
        m = re.fullmatch(r"([^\[]*)\[(\w+)=([^\]]*)\]", part)
        if m:
            rows = data[m.group(1)] if m.group(1) else data
            data = next((r for r in rows if isinstance(r, dict) and str(r.get(m.group(2))) == m.group(3)), None)
            if data is None:
                raise KeyError(part)
        elif isinstance(data, dict) and part in data:
            data = data[part]
        else:
            raise KeyError(part)
    return data


def _fill(template: Any, value: Any) -> Any:
    if template == "$V":
        return value
    if isinstance(template, dict):
        return {k: _fill(v, value) for k, v in template.items()}
    if isinstance(template, list):
        return [_fill(v, value) for v in template]
    return template


def _nested(path: str, value: Any) -> Dict[str, Any]:
    for part in reversed(path.split(".")):
        value = {part: value}
    return value


def named_row(data: Any, value: Any) -> Dict[str, Any]:
    """The ids of what was just made or changed (a personality, a group, a contact), found in the server's answer by its name or id: the next change needs them."""
    want = {str(value[k]) for k in ("slug", "id", "name", "label") if isinstance(value, dict) and value.get(k)}
    if isinstance(data, dict):
        if {str(data.get(k)) for k in ("slug", "id", "name", "label")} & want and (data.get("id") or data.get("slug")):
            return {k: data[k] for k in ("slug", "id", "name", "label") if data.get(k)}
        data = list(data.values())
    if isinstance(data, list):
        return next((found for x in data if isinstance(x, (dict, list)) and (found := named_row(x, value))), {})
    return {}


def _merge(doc: Dict[str, Any], path: str, value: Any) -> Dict[str, Any]:
    doc = json.loads(json.dumps(doc))
    at = doc
    *above, last = path.split(".")
    for part in above:
        at = at.setdefault(part, {})
    at[last] = value
    return doc


# ---------------------------------------------------------------------------------------------------------------- reading and changing

class Settings:
    """Reads and changes the settings of the server `call` reaches. `conversation` is the id of this conversation, for the target of that name."""

    def __init__(self, call: Call, conversation: Callable[[], str] = lambda: "", book: Optional[Dict[str, Entry]] = None) -> None:
        self.call, self.conversation, self._book, self.answer = call, conversation, book, None

    @property
    def book(self) -> Dict[str, Entry]:
        return self._book if self._book is not None else load()

    def entry(self, ident: str) -> Entry:
        e = self.book.get(str(ident).strip())
        if e is None:
            near = ", ".join(x.id for x in search(self.book, str(ident).replace(".", " "), limit=5))
            raise SettingError(f"There is no setting '{ident}'." + (f" Near it: {near}." if near else "") + " Search with settings_find.")
        return e

    # -- the presets of the inference settings and the load profiles, which are saved whole ----------------------------------

    def _preset(self, target: str) -> Dict[str, Any]:
        rows = self.call("GET", "/api/inference/profiles")["profiles"]
        name = target or MACHINE
        row = next((p for p in rows if p["name"].lower() == name.lower() or p["id"] == name), None)
        if row is None and name != MACHINE:
            raise SettingError(f"There is no preset '{name}'. There are: " + ", ".join([MACHINE] + [p["name"] for p in rows if p["name"] != MACHINE]) + ", and `conversation` for this one.")
        return row or {"name": MACHINE, "settings": {}, "functions": []}

    def _whole(self, row: Dict[str, Any]) -> Dict[str, Any]:
        saved = self.call("GET", "/api/profiles")["inference"]
        return dict(next((p.get("settings") or {} for p in saved if p["name"] == row["name"]), {}))

    def _component(self, target: str) -> str:
        sid = self.conversation() if target == "conversation" else target.partition(":")[2]
        if not sid:
            raise SettingError("This is not a conversation of the server, so it has no settings of its own: use another target.")
        kind = "session" if target == "conversation" else target.partition(":")[0]
        return f"/api/inference/component/{kind}/{urllib.parse.quote(sid, safe='')}"

    @staticmethod
    def _of_component(target: str) -> bool:
        return target == "conversation" or target.partition(":")[0] in ("session", "plan", "skill", "rag_build", "rag_use") and ":" in target

    @staticmethod
    def _inference_value(got: Dict[str, Any], key: str) -> Any:
        if key.startswith("fx_"):
            return next((f.get("value") for f in got.get("functions") or [] if f.get("key") == key), None)
        return (got.get("settings") or {}).get(key)

    def _profile(self, target: str, engine: str) -> Tuple[str, Dict[str, Any], bool]:
        """(name, profile, builtin) of a load profile: the named one, else the default one of its engine. A new name starts from the default."""
        listing = self.call("GET", "/api/profiles")
        rows = [p for p in listing["load"]]
        if engine != "basalt":
            rows = (self.call("GET", f"/api/loader/engines/{engine}/models") or {}).get("profiles") or []
        named = next((p for p in rows if p["name"].lower() == target.lower()), None) if target else None
        if named is not None:
            return named["name"], named, bool(named.get("builtin"))
        base = next((p for p in rows if p.get("default")), None) or (rows[0] if rows else None)
        if base is None:
            raise SettingError(f"There is no load profile of {engine} yet: the person loads a model once in the Models tab and saves its profile, then its values can be changed here.")
        return (target or base["name"]), base, bool(base.get("builtin")) and not target

    # -- reading ----------------------------------------------------------------------------------------------------------------

    def value(self, e: Entry, target: str = "") -> Any:
        key = e.base.rpartition(".")[2] if e.body != "$PROFILE" else e.base
        if e.body == "$PRESET":
            if self._of_component(target):
                return self._inference_value(self.call("GET", self._component(target)), key)
            return self._inference_value(self._preset(target), key)
        if e.body in ("$PROFILE", "$STRATA"):
            name, profile, _ = self._profile(target, "strata" if e.body == "$STRATA" else "basalt")
            return (profile.get("values") or {}).get(key)
        if not e.read:
            raise SettingError(f"{e.id} has no value to read: " + e.what)
        return dig(self.call("GET", e.read), e.base)

    # -- changing ---------------------------------------------------------------------------------------------------------------

    def change(self, ident: str, value: Any, target: str = "", asked: bool = False) -> Dict[str, Any]:
        """Changes one setting; answers {"id", "old", "new", "file", "applies"}. `asked`: the person confirmed this call."""
        e = self.entry(ident)
        if e.who == "person" or not e.write:
            raise SettingError(f"{e.id} is changed only by the person: {e.page or e.what}. Tell them where it is; do not look for another way.")
        if e.who == "ask" and not asked:
            raise SettingError(f"{e.id} needs the person's confirmation: call settings_change_confirmed with the same arguments.")
        value = check(e.kind, value) if value is not None else None
        if value is None and e.body not in ("$PRESET", "$PROFILE", "$STRATA"):
            raise SettingError("null is only for an inference setting or a load setting (it gives the value back to the default); give a value.")
        listed = e.kind.startswith("j") and "$V" == e.body
        try:
            old = None if listed else self.value(e, target)
        except (KeyError, TypeError, IndexError):
            old = None
        note = self._send(e, value, target)
        out = {"id": e.id, "old": old, "file": e.file, "applies": e.applies}
        if listed:
            return {**out, "new": "done", **({"made": made} if (made := named_row(self.answer, value)) else {})}
        try:
            out["new"] = self.value(e, target)
        except (KeyError, TypeError, IndexError):
            out["new"] = value
        if note:
            out["note"] = note
        if value is not None and out["new"] != value and not (isinstance(value, dict) and isinstance(out["new"], dict)):
            out["warning"] = "the server keeps another value than the one asked for"
        return out

    def _send(self, e: Entry, value: Any, target: str) -> str:
        key = e.base.rpartition(".")[2] if e.body != "$PROFILE" else e.base
        if e.body == "$PRESET":
            if self._of_component(target):
                self.call("POST", self._component(target), {"clear": [key]} if value is None else {"set": {key: value}})
                return ""
            row = self._preset(target)
            whole = self._whole(row)
            whole.pop(key, None)
            if value is not None:
                whole[key] = value
            self.call("POST", "/api/profiles", {"action": "save", "kind": "inference", "name": row["name"], "settings": whole})
            return f"saved in the preset {row['name']}"
        if e.body in ("$PROFILE", "$STRATA"):
            engine = "strata" if e.body == "$STRATA" else "basalt"
            name, profile, builtin = self._profile(target, engine)
            if builtin:
                raise SettingError(f"The load profile '{name}' is built in and is not changed. Give `target` a new name: a profile with that name is made from it, with this change.")
            values = dict(profile.get("values") or {})
            values.pop(key, None)
            if value is not None:
                values[key] = value
            body = {"action": "save", "kind": "load", "name": name, "values": values, "model": profile.get("model")}
            if engine != "basalt":
                body["engine"] = engine
            elif profile.get("voice"):
                body["voice"] = profile["voice"]
            self.call("POST", "/api/profiles", body)
            return f"saved in the load profile {name}; it counts when a model is loaded with it (switch_local_model)"
        if e.body == "$DOC":
            data = self.call("GET", e.read)
            root, _, path = self._split(e)
            self.call("POST", e.write, _merge(dig(data, root), path, value))
            return ""
        path = e.write
        for name in re.findall(r"\{(\w+)\}", path):
            if not isinstance(value, dict) or not value.get(name):
                raise SettingError(f"the value needs \"{name}\"")
            path = path.replace("{" + name + "}", urllib.parse.quote(str(value[name]), safe=""))
            value = {k: v for k, v in value.items() if k != name}
        body = value if e.body == "$V" else _fill(json.loads(e.body), value)
        if '"$=' in e.body:                                  # a field that must be sent with this one: as it is now
            now = self.call("GET", e.read)
            body = {k: dig(now, v[2:]) if isinstance(v, str) and v.startswith("$=") else v for k, v in body.items()}
        self.answer = self.call("POST", path, body)
        return ""

    @staticmethod
    def _split(e: Entry) -> Tuple[str, str, str]:
        """Where the document of a `$DOC` setting starts in the answer: `settings` for the home, `council.settings` for the council."""
        for root in ("council.settings.", "settings."):
            if e.base.startswith(root):
                return root[:-1], ".", e.base[len(root):]
        return "", "", e.base
