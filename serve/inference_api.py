"""One way for every screen (web, desktop, Android) to read and change the inference settings of a component, from the same data.

A component is a conversation (`session`), a plan (`plan`), a personal skill (`skill`), or an archive's profile for making it (`rag_build`) or for using it (`rag_use`).
Each keeps a profile and its differences from it (serve/inference_profiles.py); this module gives them as the screens draw them and takes a change in one of two forms:

    {"settings": {...}, "profile": "<id>"}    the whole panel as typed, and the profile it follows (left out: the one it follows now)
    {"set": {key: value}, "clear": [key], "reset": [key], "profile": "<id>"}     one setting set, emptied (no value) or given back to the profile

The answer is `{kind, id, profile, profiles, settings, overrides, fields, effort}`: `fields` says, for each setting a screen shows, where its value comes from
(`profile`, `override` or `cleared`) so that a difference is drawn apart, and `effort` has the thinking level kept, the one used on the route that answers and the levels it offers.
"""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional

from serve import inference, profiles
from serve import inference_profiles as ip
from tadamoo import function_levels
from tadamoo.llmswitch import reasoning

KINDS = ("session", "plan", "skill", "rag_build", "rag_use")
#: The settings every screen shows, with how to draw them; the web panel shows more (serve/web/chatset.js).
FIELDS = (
    {"key": "effort", "type": "level"}, {"key": "temperature", "type": "number", "min": 0, "max": 5}, {"key": "top_p", "type": "number", "min": 0, "max": 1},
    {"key": "top_k", "type": "integer", "min": 0}, {"key": "min_p", "type": "number", "min": 0, "max": 1}, {"key": "repetition_penalty", "type": "number", "min": 0},
    {"key": "presence_penalty", "type": "number"}, {"key": "frequency_penalty", "type": "number"}, {"key": "max_tokens", "type": "integer", "min": 1},
    {"key": "seed", "type": "integer"},
)


class InferenceError(ValueError):
    def __init__(self, message: str, code: str = "bad_request") -> None:
        super().__init__(message)
        self.code = code


class InferenceApi:
    def __init__(self, sessions: Callable[[], Any], plans: Callable[[], Any], rag: Callable[[], Any], registry: Callable[[], Any]) -> None:
        self.sessions, self.plans, self.rag, self.registry = sessions, plans, rag, registry

    # -- the reference of a component -------------------------------------------------------------------------

    def _ref(self, kind: str, ident: str) -> Dict[str, Any]:
        if kind == "session":
            return dict(self.sessions().get(ident).get("inference_ref") or {})
        if kind == "plan":
            return dict(self.plans().inference_of(ident) or {})
        if kind == "skill":
            return dict(self.sessions().skills.get(ident).get("inference") or {})
        meta = self.rag().store.load(ident).meta
        return dict(meta.get("inference_build" if kind == "rag_build" else "inference_use") or {})

    def _store(self, kind: str, ident: str, ref: Dict[str, Any]) -> None:
        if kind == "session":
            self.sessions().set_reference(ident, ref)
        elif kind == "plan":
            service = self.plans()
            current = service.store.get(ident, service._replanner()).profile.to_dict()
            result = service.handle_event(ident, {"type": "plan:update_meta", "changes": {"profile": {**current, "inference": ref}}})
            if not result.get("ok"):
                raise InferenceError(str((result.get("error") or {}).get("message") or result.get("error") or "the plan did not take it"))
            self.sessions().profile_changed()                 # the conversations that carry this plan out read its settings again
        elif kind == "skill":
            self.sessions().skills.set_inference(ident, ref)
        else:
            self.rag().store.update(ident, {"inference_build" if kind == "rag_build" else "inference_use": ref})

    # -- reading ---------------------------------------------------------------------------------------------

    def listing(self) -> Dict[str, Any]:
        data = profiles._read()
        return {"machine": profiles.MACHINE_ID, "catalog": self._functions({}), "profiles": sorted(
            ({"id": p.get("id"), "name": n, "version": p.get("version"), "settings": ip.panel_view(ip.complete(ip.canon(p.get("settings")))),
              "functions": self._functions(ip.complete(ip.canon(p.get("settings"))))}
             for n, p in data["inference"].items() if isinstance(p, dict)), key=lambda p: p["name"].lower())}

    @staticmethod
    def _functions(resolved: Dict[str, Any], base: Optional[Dict[str, Any]] = None, overrides: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        """The thinking level of each function, with where it comes from (`program`, `profile`, `override` or `cleared`) when the component's own differences are given."""
        rows = []
        for name, (default, it, en) in function_levels.FUNCTIONS.items():
            key = function_levels.key(name)
            row = {"name": name, "key": key, "label": {"it": it, "en": en}, "default": default, "value": resolved.get(key)}
            if base is not None:
                over = overrides or {}
                row["from"] = ("cleared" if over.get(key) is None else "override") if key in over else "profile"
                row["profile_value"] = base.get(key)
            rows.append(row)
        return rows

    def _effort(self, saved: Any) -> Dict[str, Any]:
        """The thinking level kept, the one used on the route that answers a conversation and the levels it offers."""
        level = saved if reasoning.valid(saved, allow_inherit=False) else reasoning.INHERIT
        try:
            shaped = self.registry().reasoning_for("executor", level)
            offered = shaped.get("available") or list(reasoning.LEVELS)
            used = shaped.get("level") or ""
        except Exception:
            offered, used = list(reasoning.LEVELS), saved or ""
        return {"saved": saved or "", "used": used or "", "available": list(offered), "mapped": bool(saved) and bool(used) and used != saved}

    def get(self, kind: str, ident: str) -> Dict[str, Any]:
        if kind not in KINDS:
            raise InferenceError("kind: one of " + ", ".join(KINDS))
        try:
            ref = self._ref(kind, ident)
        except (KeyError, ValueError, LookupError) as exc:
            raise InferenceError(str(exc) or "not found", "gone") from None
        resolved = ip.resolve(ref)
        base = ip.resolve(ip.following(ref))["settings"]
        overrides = ref.get("overrides") if isinstance(ref.get("overrides"), dict) else {}
        fields: List[Dict[str, Any]] = []
        for spec in FIELDS:
            key = spec["key"]
            origin = ("cleared" if overrides.get(key) is None else "override") if key in overrides else "profile"
            fields.append({**spec, "value": resolved["settings"].get(key), "from": origin, "profile_value": base.get(key)})
        settings = ip.panel_view(resolved["settings"])
        return {"kind": kind, "id": ident, "profile": {"id": resolved["profile_id"], "name": resolved["profile_name"], "version": resolved["profile_version"],
                                                       "missing": resolved["missing_profile"], "plan": ref.get("plan")},
                "settings": settings, "overrides": overrides, "fields": fields, "effort": self._effort(settings.get("effort")),
                "functions": self._functions(resolved["settings"], base, overrides)}

    # -- changing --------------------------------------------------------------------------------------------

    def put(self, kind: str, ident: str, req: Any) -> Dict[str, Any]:
        if kind not in KINDS or not isinstance(req, dict):
            raise InferenceError("send a JSON object for one of: " + ", ".join(KINDS))
        try:
            old = self._ref(kind, ident)
        except (KeyError, ValueError, LookupError) as exc:
            raise InferenceError(str(exc) or "not found", "gone") from None
        head = ip.following(old)
        if isinstance(req.get("functions"), dict):           # {function: level, or null for no value}: a short way to set the `fx_` settings
            req = {**req, "set": {**(req.get("set") or {}), **{function_levels.key(n): v for n, v in req["functions"].items() if v is not None}},
                   "clear": [*(req.get("clear") or []), *[function_levels.key(n) for n, v in req["functions"].items() if v is None]]}
        if req.get("profile"):
            if profiles.inference_by_id(profiles._read(), req["profile"]) is None:
                raise InferenceError("profile: there is no profile with that id")
            head = {"profile": req["profile"]}
        try:
            if isinstance(req.get("settings"), dict):
                ref = ip.reference(inference.normalize(req["settings"]), head.get("profile"), head.get("plan"))
            else:
                ref = {**head, "overrides": dict(old.get("overrides") or {})}
                for key in req.get("reset") or []:
                    ref["overrides"].pop(key, None)
                for key, value in (req.get("set") or {}).items():
                    ref = ip.with_override(ref, key, value)
                for key in req.get("clear") or []:
                    ref = ip.with_override(ref, key, None)
                ref["overrides"] = ip.check_overrides(ref["overrides"])
        except ValueError as exc:
            raise InferenceError(str(exc)) from None
        self._store(kind, ident, ref)
        return self.get(kind, ident)
