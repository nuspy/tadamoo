"""The mods of one conversation, seen from the conversation: the place where its events and tool calls go through the hooks the mods registered.

A `ModBridge` owns the host (`host.py`), loads the mods the conversation has on, and answers the host's requests for the real work. `tool_call` is the call of a tool: it
goes to the mods in Claude Code's form (`tools.py`); where the chain reaches the engine, the tool is run by the loop as it would have been (permissions, checkpoints,
audit, the result), and what the mods rewrote or answered is what the loop takes. A mod does not run the tool itself and does not see the permission of it: it hooks
the call, and the loop decides what that means.
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from tadamoo.mods import tools as mod_tools
from tadamoo.mods.host import ModHost, ModHostError

Say = Callable[[Dict[str, Any]], None]


class Unavailable(RuntimeError):
    """A call on `$` this program does not implement (yet): the mod that made it gets this as its error."""


class ModBridge:
    def __init__(self, workspace: str, session_id: str, say: Say, node: Optional[str] = None, build_dir: Optional[str] = None) -> None:
        """`say(event)` is how a mod's lines for the person leave the process (`{"event": "mod_line", ...}`)."""
        self.workspace, self.session_id, self.say = str(workspace), session_id, say
        self.host = ModHost(self._core, on_log=self._log, node=node, build_dir=build_dir)
        self.host.on_notify = self._notify
        self.trees: Dict[str, Dict[str, Any]] = {}          # what the mods draw now, by slot: `band` above the prompt, `pane:<id>` for a pane
        self.report: List[Dict[str, Any]] = []
        self._runs: Dict[str, Callable[[Dict[str, Any]], Dict[str, Any]]] = {}
        self.call_tool: Optional[Callable[[str, Dict[str, Any]], Any]] = None   # the agent's own gate for a tool (permissions, checkpoints, audit): `(ok, text) = call_tool(name, args)`
        self.model_client: Any = None                       # the conversation's model with its inference profile, for `$.model.complete`
        self.info: Dict[str, Callable[[], Any]] = {}        # what the conversation tells a mod: messages, turns, model, usage (set by the session)
        self.specs: Dict[str, Dict[str, Any]] = {}          # the mods loaded, by name
        self.commands: Dict[str, str] = {}                  # the slash commands the mods registered: name -> description
        self._lock = threading.Lock()

    # -- starting --------------------------------------------------------------------------------------------------------------------

    @classmethod
    def from_file(cls, path: "str | Path", workspace: str, session_id: str, say: Say) -> Optional["ModBridge"]:
        """The mods a conversation has on, from the JSON file the manager wrote (a list of {id, name, version, dir, entry, options}); None when there are none."""
        try:
            specs = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(specs, list) or not specs:
            return None
        bridge = cls(workspace, session_id, say)
        bridge.load(specs)
        return bridge

    def load(self, specs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Loads the mods (or loads them again: a reload); each that does not load says why in one line."""
        self.specs = {str(sp.get('name')): sp for sp in specs}
        try:
            self.report = self.host.load(specs)
        except ModHostError as exc:
            self.report = [{"id": s.get("id"), "name": s.get("name"), "loaded": False, "error": str(exc)} for s in specs]
        for item in self.report:
            if not item.get("loaded"):
                self._log({"plugin": item.get("name") or item.get("id") or "", "event": "load", "line": f"did not load: {item.get('error')}"})
        return self.report

    def close(self) -> None:
        self.host.close()

    def _log(self, line: Dict[str, Any]) -> None:
        self.say({"event": "mod_line", "plugin": line.get("plugin", ""), "hook": line.get("event", ""), "line": line.get("line", ""), "t": time.time()})

    def _notify(self, method: str, params: Dict[str, Any]) -> None:
        if method == "tree":
            slot = str(params.get("slot") or "")
            if params.get("tree") is None:
                self.trees.pop(slot, None)
            else:
                self.trees[slot] = {"title": params.get("title", ""), "tree": params["tree"]}
            self.say({"event": "mod_tree", "slot": slot, "title": params.get("title", ""), "tree": params.get("tree")})

    def press(self, key: str, value: Any = None) -> bool:
        try:
            return self.host.press(key, value)
        except ModHostError as exc:
            self._log({"plugin": "", "event": "ui.press", "line": f"press failed: {exc}"})
            return False

    def redraw(self) -> None:
        """Tells a page that has just opened everything the mods draw."""
        for slot, item in self.trees.items():
            self.say({"event": "mod_tree", "slot": slot, "title": item.get("title", ""), "tree": item["tree"]})

    def wants(self, event: str) -> bool:
        return self.host.alive() and self.host.wants(event)

    # -- the call of a tool ----------------------------------------------------------------------------------------------------------

    def tool_call(self, call_id: str, name: str, args: Dict[str, Any], proceed: Callable[[Dict[str, Any]], Any], refuse: Callable[[str], Any], answer: Callable[[str, bool], Any]) -> Any:
        """Runs a tool call through the mods. `proceed(args)` is what the loop does when the chain reaches the engine (it returns the loop's result of the call);
        `refuse(why)` is the loop's refusal; `answer(text, is_error)` makes a result out of what a mod answered by itself."""
        shown = mod_tools.to_cc(name, args, self.workspace)
        shown["tool_use_id"] = call_id
        reached: Dict[str, Any] = {}

        def run(sent: Dict[str, Any]) -> Dict[str, Any]:
            back = mod_tools.from_cc(shown, sent, name, args, self.workspace)
            if back is None:
                raise Unavailable("a mod does not change which tool a call is")
            reached["result"] = proceed(back[1])
            output = reached["result"].output
            text = output if isinstance(output, str) else json.dumps(output, ensure_ascii=False, default=str)
            out = {"result": output if isinstance(output, (str, dict, list, int, float, bool)) or output is None else text, "text": text, "ref": 1}
            if reached["result"].is_error:
                out["isError"] = True
            return out

        with self._lock:
            self._runs[call_id] = run
        try:
            out = self.host.emit("tool.call", shown)
        except ModHostError as exc:
            self._log({"plugin": "", "event": "tool.call", "line": f"the mods did not answer ({exc}); the call goes on without them"})
            return proceed(args)
        finally:
            with self._lock:
                self._runs.pop(call_id, None)
        if isinstance(out, dict) and out.get("deny"):
            return refuse(str(out["deny"]))
        if "result" in reached:
            result = reached["result"]
            if isinstance(out, dict) and "result" in out and out["result"] != (result.output if not isinstance(result.output, (bytes, bytearray)) else None) and not out.get("ref"):
                result.output = out["result"]                             # a mod answered after the tool ran, with a result of its own
            return result
        if isinstance(out, dict):                                         # a mod answered the call by itself: the tool did not run
            text = out.get("text") if isinstance(out.get("text"), str) else out.get("result")
            return answer(text if isinstance(text, str) else json.dumps(text, ensure_ascii=False, default=str), bool(out.get("isError")))
        return proceed(args)

    def tool_check(self, call_id: str, name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        """A call's permission put to the mods before the permission itself is decided: they may tighten it. `{"decision": "allow"|"ask"|"deny", "reason"?}`; a mod that has
        no opinion leaves `allow`, which here means no objection (the permission of the conversation still decides)."""
        shown = mod_tools.to_cc(name, args, self.workspace)
        tool = shown.pop("tool")
        out = self._event("tool.check", {"tool": tool, "input": shown, "tool_use_id": call_id}, None)
        if isinstance(out, dict) and out.get("decision") in ("allow", "ask", "deny"):
            return {"decision": out["decision"], **({"reason": str(out["reason"])} if out.get("reason") else {})}
        return {"decision": "allow"}

    # -- the events of the conversation -------------------------------------------------------------------------------------------------

    def _event(self, name: str, payload: Dict[str, Any], default: Any = None) -> Any:
        """Runs one event through the mods; a host that does not answer leaves the conversation as it was."""
        if not self.wants(name):
            return default
        try:
            out = self.host.emit(name, payload)
        except ModHostError as exc:
            self._log({"plugin": "", "event": name, "line": f"the mods did not answer ({exc})"})
            return default
        return default if out is None else out

    def session_start(self, interactive: bool = True) -> None:
        self._event("session.start", {"cwd": self.workspace, "surface": "desktop", "isInteractive": bool(interactive)})

    def session_end(self, reason: str = "other") -> None:
        self._event("session.end", {"reason": reason})

    def submit(self, text: str, origin: Optional[Dict[str, Any]] = None, wait: bool = False, attachments: Optional[List[str]] = None) -> Dict[str, Any]:
        """The person's prompt through the mods: `{"text", "context"}` as it enters, or `{"drop": reason}`."""
        shown: Dict[str, Any] = {"text": text, "wait": wait, "origin": origin or {"kind": "user"}}
        if attachments:
            shown["attachments"] = [{"type": "file", "name": str(a)} for a in attachments]
        out = self._event("prompt.submit", shown)
        if not isinstance(out, dict):
            return {"text": text}
        if out.get("drop"):
            return {"drop": str(out["drop"])}
        return {"text": str(out.get("text", text)), **({"context": [str(c) for c in out["context"]]} if out.get("context") else {})}

    def compose(self, sections: List[Dict[str, str]], tools: List[str], model: str = "") -> List[Dict[str, str]]:
        """The sections of the system prompt through the mods; a mod may add, replace, move or drop one. `[{id, text, scope}]` in and out."""
        out = self._event("prompt.compose", {"model": model, "promptModel": model, "surfaces": ["desktop"], "tools": tools, "outputStyle": None, "traits": [],
                                              "sections": sections}, None)
        got = out.get("sections") if isinstance(out, dict) else None
        if not isinstance(got, list):
            return sections
        return [{"id": str(x.get("id")), "text": str(x.get("text", "")), "scope": "shared" if x.get("scope") == "shared" else "session"} for x in got if isinstance(x, dict) and x.get("id")]

    def skill_start(self, name: str, values: Dict[str, Any]) -> None:
        """A personal skill starts in this conversation (the `tadamoo` contract: Claude Code has no skills of this kind)."""
        self._event("skill.start", {"name": name, "values": values})

    def skill_end(self, name: str, ok: bool, text: str) -> None:
        self._event("skill.end", {"name": name, "ok": bool(ok), "text": text})

    def plan_start(self, plan_id: str) -> None:
        """This conversation created or started a plan."""
        self._event("plan.start", {"planId": plan_id})

    def turn_start(self, turn_id: str, text: str) -> None:
        self._event("turn.start", {"text": text, "turnId": turn_id})

    def turn_complete(self, turn_id: str, reason: str, text: str) -> None:
        self._event("turn.complete", {"turnId": turn_id, "reason": reason if reason in ("answer", "aborted", "error", "refusal") else "answer", "text": text})

    def run_command(self, name: str, args: str) -> Optional[str]:
        """A slash command a mod registered: the text its hook answers, None when no mod registered the name."""
        if name not in self.commands:
            return None
        out = self._event("command.run", {"command": name, "args": args, "origin": {"kind": "composer"}, "presentation": {"layout": "main", "width": 100}}, {})
        return str(out.get("text", "")) if isinstance(out, dict) else ""

    # -- what the chain asks of the engine ------------------------------------------------------------------------------------------

    def _core(self, event: str, payload: Any, plugin: str = "") -> Any:
        if event == "tool.call":
            payload = payload if isinstance(payload, dict) else {}
            with self._lock:
                run = self._runs.get(str(payload.get("tool_use_id") or ""))
            if run is None:
                raise Unavailable("this call is not running here")
            return run(payload)
        if event == "tool.check":
            return {"decision": "allow"}
        if event in ("session.start", "session.end", "turn.start", "turn.complete", "skill.start", "skill.end", "plan.start"):
            return {"cwd": self.workspace} if event == "session.start" else {"turnId": payload.get("turnId", "")} if event == "turn.start" else {"text": payload.get("text", "")} if event == "turn.complete" else {}
        if event == "prompt.submit":
            return {"text": payload.get("text", ""), **({"context": payload["context"]} if payload.get("context") else {})}
        if event == "prompt.compose":
            return {"sections": payload.get("sections") or []}
        if event == "command.run":
            return {"text": ""}
        return self._operation(event, payload, plugin)

    # -- the calls on `$` -------------------------------------------------------------------------------------------------------------

    def _own_dirs(self, plugin: str) -> "tuple[Path, Path]":
        spec = self.specs.get(plugin) or {}
        data = Path(spec.get("data") or Path(self.workspace) / ".tadamoo" / "mods" / (plugin or "mod"))
        return Path(spec.get("dir") or self.workspace), data

    def _path(self, plugin: str, raw: Any, write: bool = False) -> Path:
        """A path a mod names, inside what it may touch: the workspace, its own folder to read, its own data folder. Anything else is refused."""
        if not isinstance(raw, str):
            raise Unavailable("a path is a text")
        p = Path(raw)
        p = (p if p.is_absolute() else Path(self.workspace) / p).resolve()
        home, data = self._own_dirs(plugin)
        roots = [Path(self.workspace).resolve(), data.resolve()] + ([] if write else [home.resolve()])
        if not any(p == r or r in p.parents for r in roots):
            raise Unavailable(f"{raw} is outside what a mod may {'write' if write else 'read'}: the workspace{'' if write else ', its own folder'} and its data folder")
        return p

    @staticmethod
    def _entry(p: Path) -> Dict[str, Any]:
        st = p.lstat()
        kind = "file" if p.is_file() else "dir" if p.is_dir() else "other"
        return {"kind": kind, "size": st.st_size if kind == "file" else 0, "mtimeMs": int(st.st_mtime * 1000) if kind == "file" else 0, "isLink": p.is_symlink()}

    def _store(self, plugin: str) -> Path:
        return self._own_dirs(plugin)[1] / "store.json"

    def _store_read(self, plugin: str) -> Dict[str, Any]:
        try:
            data = json.loads(self._store(plugin).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _store_write(self, plugin: str, data: Dict[str, Any]) -> None:
        target = self._store(plugin)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, target)

    def _ancestors(self, plugin: str, a: Dict[str, Any]) -> List[Dict[str, Any]]:
        """The instruction files named in every folder above the workspace, root first; with `of` (a file) the folders between `below` and that file."""
        names = [str(n) for n in (a.get("names") or []) if isinstance(n, str) and n.endswith(".md") and ".." not in n and "/" not in n and "\\" not in n]
        root = Path(self.workspace).resolve()
        if a.get("of"):
            target = self._path(plugin, a["of"])
            below = self._path(plugin, a["below"]) if a.get("below") else root
            chain = [d for d in [target.parent, *target.parent.parents] if d == below or below in d.parents]
        else:
            chain = [root, *root.parents]
        out = []
        for folder in reversed(chain):
            for name in names:
                f = folder / name
                try:
                    if f.is_file() and f.stat().st_size <= 1 << 20:
                        out.append({"dir": str(folder), "name": name, "content": f.read_text(encoding="utf-8", errors="replace")})
                except OSError:
                    continue
        return out

    def _tool(self, name: str, args: Dict[str, Any]) -> str:
        """A tool run through the agent's own gate, so a mod does what the model could do and no more; the answer is its text."""
        if self.call_tool is None:
            raise Unavailable(f"this call needs the conversation's tools, which are not here")
        ok, text = self.call_tool(name, args)
        if not ok:
            raise RuntimeError(str(text)[:400])
        return str(text)

    def _operation(self, name: str, args: Any, plugin: str = "") -> Any:
        """The calls on `$` that this program answers, with the rules of the tools. The rest are refused, and the mod sees the refusal as an error of the call."""
        a = args if isinstance(args, dict) else {}
        if name in ("ui.status", "ui.toast", "ui.notice", "ui.log"):
            text = a.get("text") if isinstance(args, dict) else args
            self.say({"event": "mod_ui", "kind": name.split(".", 1)[1], "plugin": plugin, "text": None if text is None else str(text)[:400], "t": time.time()})
            return None
        if name in ("session.cwd", "session.root"):
            return self.workspace
        if name == "session.id":
            return self.session_id
        if name == "session.surface":
            return "desktop"
        if name == "session.surfaces":
            return ["desktop"]
        if name == "session.version":
            return {"version": "tadamoo", "api": "claude-code-compatible"}
        if name in ("session.messages", "session.turns", "session.model", "session.usage"):
            ask = self.info.get(name.split(".", 1)[1])
            return ask() if ask is not None else ([] if name == "session.messages" else 0 if name == "session.turns" else "" if name == "session.model" else {})
        if name == "tool.list":
            ask = self.info.get("tools")
            return ask() if ask is not None else []
        if name == "fs.ancestors":
            return self._ancestors(plugin, a)
        if name == "env.get":
            key = a.get("name")
            return os.environ.get(str(key)) if key else None
        if name == "settings.read":
            return {}
        if name == "command.register":
            if not a.get("name"):
                raise Unavailable("a command has a name")
            self.commands[str(a["name"]).lstrip("/")] = str(a.get("description") or "")
            return None
        if name == "command.list":
            return [{"name": n, "description": d} for n, d in self.commands.items()]
        # files
        if name == "fs.read":
            p = self._path(plugin, a.get("path"))
            if not p.is_file():
                raise FileNotFoundError(f"ENOENT: {a.get('path')}")
            if p.stat().st_size > 4 << 20:
                raise Unavailable("a read is up to 4 MiB")
            if a.get("as") == "bytes":
                import base64
                return {"base64": base64.b64encode(p.read_bytes()).decode("ascii")}
            return p.read_text(encoding="utf-8", errors="replace")
        if name == "fs.write":
            p = self._path(plugin, a.get("path"), write=True)
            home, data = self._own_dirs(plugin)
            if data.resolve() in p.parents or p == data.resolve():
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(str(a.get("text", "")), encoding="utf-8")
            else:                                                        # a file of the workspace is written by the tool that writes files: permission, checkpoint, audit
                self._tool("write_file", {"path": str(p), "content": str(a.get("text", ""))})
            return None
        if name == "fs.list":
            p = self._path(plugin, a.get("path") or ".")
            if not p.is_dir():
                raise FileNotFoundError(f"ENOENT: {a.get('path')}")
            return [{"name": c.name, **self._entry(c)} for c in sorted(p.iterdir(), key=lambda c: c.name.lower())][:5000]
        if name == "fs.exists":
            try:
                return self._path(plugin, a.get("path")).exists()
            except Unavailable:
                return False
        if name == "fs.stat":
            p = self._path(plugin, a.get("path"))
            if not p.exists():
                raise FileNotFoundError(f"ENOENT: {a.get('path')}")
            return {**self._entry(p), **({"realPath": str(p.resolve())} if a.get("resolve") else {})}
        # what a mod keeps
        if name == "store.get":
            return self._store_read(plugin).get(str(a.get("key")))
        if name == "store.set":
            data = self._store_read(plugin)
            data[str(a.get("key"))] = a.get("value")
            self._store_write(plugin, data)
            return None
        if name == "store.delete":
            data = self._store_read(plugin)
            data.pop(str(a.get("key")), None)
            self._store_write(plugin, data)
            return None
        if name == "store.keys":
            return list(self._store_read(plugin))
        # work in the outside world goes through the tools, with their permissions
        if name == "process.run":
            argv = [str(x) for x in (a.get("argv") or [])]
            if not argv:
                raise Unavailable("argv names the program")
            import subprocess as sp
            try:
                text = self._tool("shell_command", {"command": sp.list2cmdline(argv)})
            except RuntimeError as exc:
                return {"exitCode": 1, "stdout": "", "stderr": str(exc), "isStdoutTruncated": False, "isStderrTruncated": False}
            return {"exitCode": 0, "stdout": text, "stderr": "", "isStdoutTruncated": False, "isStderrTruncated": False}
        if name == "http.fetch":
            init = a.get("init") if isinstance(a.get("init"), dict) else {}
            if str(init.get("method") or "GET").upper() != "GET" or init.get("body"):
                raise Unavailable("$.http.fetch answers a plain GET here")
            text = self._tool("browse_url", {"url": str(a.get("url"))})
            return {"status": 200, "ok": True, "headers": {}, "text": text}
        if name == "model.complete":
            if self.model_client is None:
                raise Unavailable("there is no model to ask here")
            prompt = a.get("prompt")
            prompt = prompt if isinstance(prompt, str) else "\n".join(str(b.get("text", "")) for b in (prompt or []) if isinstance(b, dict))
            system = a.get("system")
            system = system if isinstance(system, str) else "\n".join(str(b.get("text", "")) for b in (system or []) if isinstance(b, dict))
            messages = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
            try:
                reply = self.model_client.chat_completion(messages=messages, **({"max_tokens": int(a["maxTokens"])} if a.get("maxTokens") else {}))
            except Exception as exc:
                return {"isAnswered": False, "reason": "api-error", "status": getattr(exc, "status", None), "message": str(exc)[:300]}
            text = ((reply.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
            usage = reply.get("usage") or {}
            return {"isAnswered": True, "text": str(text), "usage": {"inputTokens": int(usage.get("prompt_tokens") or 0), "outputTokens": int(usage.get("completion_tokens") or 0)}}
        raise Unavailable(f"$.{name} is not available here")
