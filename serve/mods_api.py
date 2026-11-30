"""The mods on this PC, for the screens: what is installed, the program's on/off for each, and what a conversation, a plan or a skill turns on or off.

    GET  /api/mods                                the mods installed, each with its facts and whether it is on
    POST /api/mods/<id>      {"enabled": bool}    on or off for the program; the conversations that are running load them again
    GET  /api/mods/for/<kind>/<id>                what that component turns on or off ({mod id: bool}) and the mods it has on
    POST /api/mods/for/<kind>/<id> {"set": {mod id: true|false|null}}    kind is session, plan or skill; null follows the level above
"""
from __future__ import annotations

from typing import Any, Callable, Dict

from tadamoo.mods import compat, installer
from tadamoo.mods.registry import ModError, ModRegistry

KINDS = ("session", "plan", "skill")


class ModsApi:
    def __init__(self, registry: ModRegistry, sessions: Callable[[], Any], plans: Callable[[], Any]) -> None:
        self.registry, self.sessions, self.plans = registry, sessions, plans

    def listing(self) -> Dict[str, Any]:
        return {"mods": self.registry.listing()}

    def search(self, source: str, query: str = "") -> Dict[str, Any]:
        return {"found": installer.search(source, query)}

    def install(self, body: Any) -> Dict[str, Any]:
        if not isinstance(body, dict):
            raise ModError("send {\"source\": a folder or owner/repo, \"name\": the mod when the source has several}")
        out = installer.install(self.registry, str(body.get("source") or ""), str(body.get("name") or ""))
        self.sessions().reload_mods()
        return out

    def remove(self, ident: str, body: Any = None) -> Dict[str, Any]:
        out = installer.remove(self.registry, ident, bool(isinstance(body, dict) and body.get("purge")))
        self.sessions().reload_mods()
        return out

    def report(self, ident: str) -> Dict[str, Any]:
        mod = self.registry.get(ident)
        return {"id": ident, "name": mod["name"], "compat": compat.scan(mod["dir"])}

    def toggle(self, ident: str, body: Any) -> Dict[str, Any]:
        if not isinstance(body, dict) or "enabled" not in body:
            raise ModError("send {\"enabled\": true or false}")
        mod = self.registry.set_enabled(ident, body["enabled"])
        told = self.sessions().reload_mods()
        return {"mod": {k: v for k, v in mod.items() if k != "entry"}, "told": told}

    def _mine(self, kind: str, ident: str) -> Dict[str, bool]:
        if kind == "session":
            return dict(self.sessions().get(ident).get("mods") or {})
        if kind == "plan":
            return self.plans().mods_of(ident)
        return dict(self.sessions().skills.get(ident).get("mods") or {})

    def component(self, kind: str, ident: str) -> Dict[str, Any]:
        if kind not in KINDS:
            raise ModError("kind: one of " + ", ".join(KINDS))
        try:
            mine = self._mine(kind, ident)
        except (KeyError, LookupError, ValueError) as exc:
            raise ModError(str(exc) or "not found") from None
        on = [m["id"] for m in self.registry.specs([mine])]
        return {"kind": kind, "id": ident, "mine": mine, "on": on, "mods": self.registry.listing()}

    def change(self, kind: str, ident: str, body: Any) -> Dict[str, Any]:
        if kind not in KINDS or not isinstance(body, dict) or not isinstance(body.get("set"), dict):
            raise ModError("send {\"set\": {mod id: true, false or null}} for session, plan or skill")
        wanted = body["set"]
        if any(not isinstance(k, str) or not (v is None or isinstance(v, bool)) for k, v in wanted.items()):
            raise ModError("each mod is true, false or null")
        known = {m["id"] for m in self.registry.installed()}
        if any(k not in known for k in wanted):
            raise ModError("there is no such mod: " + ", ".join(sorted(k for k in wanted if k not in known)))
        if kind == "session":
            self.sessions().set_mods(ident, wanted)
        elif kind == "plan":
            service = self.plans()
            current = service.store.get(ident, service._replanner()).profile.to_dict()
            mine = {k: v for k, v in {**(current.get("mods") or {}), **wanted}.items() if v is not None}
            result = service.handle_event(ident, {"type": "plan:update_meta", "changes": {"profile": {**current, "mods": mine}}})
            if not result.get("ok"):
                raise ModError(str((result.get("error") or {}).get("message") or result.get("error") or "the plan did not take it"))
            self.sessions().reload_mods()
        else:
            skills = self.sessions().skills
            mine = {k: v for k, v in {**(skills.get(ident).get("mods") or {}), **wanted}.items() if v is not None}
            skills.set_mods(ident, mine)
        return self.component(kind, ident)
