"""Models > Decision: the small models that answer typed questions, and which function uses which.

A decision engine is a provider of the registry (tadamoo/llm/store.py): `decision` is a small model in a folder of this PC, run by
tadamoo/decision/runtime.py; `jev` is the TypeSafe service. A function that judges (the router, the checks of the pipeline, the triage of the
plan events, the relevance of excerpts, the voice's control of the desktop) is pointed at one of them, or at none: then the loaded model judges.
The route is the registry's own assignment, so the person's yes for personal data and the caps work as they do for any provider.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from serve import decision_catalog, downloads
from tadamoo.decision import desktop as ddesktop
from tadamoo.decision import prompt as dprompt
from tadamoo.decision.runtime import IDLE_DEFAULT_MINUTES, DecisionError, Runtime
from tadamoo.llm import functions
from tadamoo.llm.judge import Judge
from tadamoo.llm.store import Ledger, SecureRegistry
from tadamoo.llmswitch.providers import TYPES

ENGINE_TYPES = ("decision", "jev")
DEVICES = ("cuda", "cpu")
ENVIRONMENT = "decision"
SETTINGS_FILE = "decision.json"
DEFAULT_MODELS = Path("E:/Modelli/decision")
TEST_QUESTION = "Does the text greet someone?"
TEST_OPTIONS = {"yes": "the text is a greeting", "no": "the text is not a greeting"}


class DecisionApiError(ValueError):
    def __init__(self, message: str, code: str = "") -> None:
        super().__init__(message)
        self.code = code


class DecisionApi:
    def __init__(self, registry: SecureRegistry, root: Path, environments: Callable[[], Path], runtime: Optional[Runtime] = None,
                 ledger: Optional[Ledger] = None) -> None:
        self.registry, self.root = registry, Path(root)
        self.environments = environments
        self.runtime = runtime or Runtime(self.python, self.root / "logs")
        self.ledger = ledger or Ledger()

    # -- what the page shows -----------------------------------------------------------------------------

    def _settings(self) -> Dict[str, Any]:
        try:
            data = json.loads((self.root / SETTINGS_FILE).read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def models_dir(self) -> Path:
        named = self._settings().get("models_dir")
        return Path(named) if isinstance(named, str) and named else DEFAULT_MODELS

    def set_models_dir(self, value: Any) -> Dict[str, Any]:
        path = Path(str(value or "").strip())
        if not str(value or "").strip() or not path.is_absolute():
            raise DecisionApiError("Give the full path of the folder that holds the models.", "bad_path")
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / SETTINGS_FILE).write_text(json.dumps({**self._settings(), "models_dir": str(path)}), encoding="utf-8")
        return self.overview()

    def environment(self) -> Dict[str, Any]:
        base = self.environments() / ENVIRONMENT
        python = base / "Scripts" / "python.exe"
        python = python if python.is_file() else base / "bin" / "python"
        packages = next((p for p in (base / "Lib" / "site-packages", *base.glob("lib/python*/site-packages")) if p.is_dir()), None)
        has = lambda *names: bool(packages) and any((packages / n).exists() for n in names)
        return {"installed": python.is_file(), "python": str(python), "id": ENVIRONMENT,
                "fast": {"flash_linear_attention": has("fla"), "causal_conv1d": has("causal_conv1d"), "mamba_ssm": has("mamba_ssm")}}

    def python(self) -> Path:
        info = self.environment()
        return Path(info["python"])

    def found(self) -> List[Dict[str, Any]]:
        out = []
        try:
            for folder in sorted(self.models_dir().iterdir()):
                if (folder / "config.json").is_file():
                    out.append({"name": folder.name, "path": str(folder), "mb": round(sum(f.stat().st_size for f in folder.glob("*.safetensors")) / 1e6)})
        except OSError:
            pass
        return out

    def _engine_view(self, prov: Dict[str, Any], status: Dict[str, Any]) -> Dict[str, Any]:
        kind = prov.get("type") or ""
        run = status.get(prov["id"])
        return {"id": prov["id"], "name": prov.get("name") or prov["id"], "type": kind, "type_label": TYPES.get(kind, {}).get("label", kind),
                "model": prov.get("model") or "", "device": prov.get("device") or "cuda", "idle_minutes": prov.get("idle_minutes", IDLE_DEFAULT_MINUTES),
                "local": kind == "decision", "has_key": bool(prov.get("key_ref") or (prov.get("api_key") or "").strip()), "base_url": prov.get("base_url") or "",
                "state": run["state"] if run else "unloaded", "run": run or {}}

    def overview(self) -> Dict[str, Any]:
        data = self.registry.load()
        status = self.runtime.status()
        engines = [self._engine_view(p, status) for p in data.get("providers", []) if TYPES.get(p.get("type") or "", {}).get("api") == "judge"]
        consent = self.registry.consent()
        features = []
        for fid, spec in functions.FUNCTIONS.items():
            if spec["kind"] != "judge":
                continue
            pid = self.registry.chosen(fid)
            ok, why = self.registry.check(fid, pid or None)
            features.append({"id": fid, "label": spec["label"], "data": spec["data"], "engine": pid, "ok": ok, "why": why,
                             "consent": bool(consent.get(fid)), "needs_consent": spec["data"] == "personal"})
        features.sort(key=lambda f: f["id"] != "voice_desktop")
        return {"engines": engines, "features": features, "environment": self.environment(), "models_dir": str(self.models_dir()), "found": self.found(),
                "devices": list(DEVICES), "idle_default": IDLE_DEFAULT_MINUTES, "catalog": self.catalog(), "download": downloads.DOWNLOADS.status()}

    # -- the models that can be downloaded -----------------------------------------------------------------

    def catalog(self) -> List[Dict[str, Any]]:
        root = str(self.models_dir())
        return [decision_catalog.public(e, root) for e in decision_catalog.CATALOG]

    def _model(self, model_id: Any) -> Dict[str, Any]:
        entry = decision_catalog.find(model_id)
        if entry is None:
            raise DecisionApiError("That model is not in the list of decision models.", "bad_model")
        return entry

    def download_plan(self, model_id: Any) -> Dict[str, Any]:
        """What downloading the model would do and need (the files, the disk, the license) and the token a confirmation carries back."""
        self._model(model_id)
        self.models_dir().mkdir(parents=True, exist_ok=True)
        return downloads.plan(model_id, str(self.models_dir()), folders=[])

    def download(self, body: Dict[str, Any]) -> Dict[str, Any]:
        entry = self._model(body.get("id"))
        self.models_dir().mkdir(parents=True, exist_ok=True)
        return downloads.DOWNLOADS.start(entry["id"], str(self.models_dir()), body.get("token"), body.get("confirm"), body.get("ack"), folders=[])

    def download_cancel(self) -> Dict[str, Any]:
        return {"cancelled": downloads.DOWNLOADS.cancel(), **downloads.DOWNLOADS.status()}

    # -- the engines -------------------------------------------------------------------------------------

    def _fields(self, body: Dict[str, Any]) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        if "device" in body:
            if body["device"] not in DEVICES:
                raise DecisionApiError("The device is the GPU (cuda) or the CPU.", "bad_device")
            out["device"] = body["device"]
        if "idle_minutes" in body:
            try:
                minutes = float(body["idle_minutes"])
            except (TypeError, ValueError):
                raise DecisionApiError("The minutes are a number from 0 (never unload) to 1440.", "bad_idle") from None
            if not 0 <= minutes <= 1440:
                raise DecisionApiError("The minutes are a number from 0 (never unload) to 1440.", "bad_idle")
            out["idle_minutes"] = int(minutes) if minutes == int(minutes) else minutes
        return out

    @staticmethod
    def _model_folder(value: Any) -> str:
        path = Path(str(value or "").strip())
        if not str(value or "").strip() or not (path / "config.json").is_file():
            raise DecisionApiError("The model folder is not there (it holds config.json and the weights).", "bad_model")
        return str(path)

    def _save_fields(self, pid: str, fields: Dict[str, Any]) -> None:
        with self.registry._lock:
            data = self.registry.load()
            prov = self.registry._find(data, pid)
            if prov is None:
                raise DecisionApiError("That engine is not there any more.", "gone")
            prov.update(fields)
            self.registry.save(data)

    def add_engine(self, body: Dict[str, Any]) -> Dict[str, Any]:
        kind = body.get("type") or "decision"
        if kind not in ENGINE_TYPES:
            raise DecisionApiError("Choose a model of this PC or Jev.", "bad_type")
        new = {"type": kind, "name": str(body.get("name") or "").strip()}
        if kind == "decision":
            new["model"] = self._model_folder(body.get("model"))
            new["name"] = new["name"] or Path(new["model"]).name
        else:
            new.update({k: str(body[k]).strip() for k in ("base_url", "model", "api_key") if body.get(k)})
        try:
            prov = self.registry.add(new)
        except ValueError as exc:
            raise DecisionApiError(str(exc), "bad_engine") from None
        if kind == "decision":
            self._save_fields(prov["id"], self._fields({"device": "cuda", "idle_minutes": IDLE_DEFAULT_MINUTES, **body}))
        return self.overview()

    def update_engine(self, pid: str, body: Dict[str, Any]) -> Dict[str, Any]:
        prov = self.registry._find(self.registry.load(), pid)
        if prov is None or prov.get("type") not in ENGINE_TYPES:
            raise DecisionApiError("That engine is not there any more.", "gone")
        changes = {k: str(body[k]).strip() for k in ("name", "base_url") if k in body}
        if prov["type"] == "decision" and "model" in body:
            changes["model"] = self._model_folder(body["model"])
        elif "model" in body:
            changes["model"] = str(body["model"]).strip()
        if isinstance(body.get("api_key"), str) and body["api_key"].strip():
            changes["api_key"] = body["api_key"]
        try:
            self.registry.update(pid, changes)
        except (KeyError, ValueError) as exc:
            raise DecisionApiError(str(exc), "bad_engine") from None
        if prov["type"] == "decision":
            self._save_fields(pid, self._fields(body))
            if {"model", "device"} & set(body):
                self.runtime.unload(pid)                          # the next question loads it as it is now
        return self.overview()

    def remove_engine(self, pid: str) -> Dict[str, Any]:
        prov = self.registry._find(self.registry.load(), pid)
        if prov is None or prov.get("type") not in ENGINE_TYPES:
            raise DecisionApiError("That engine is not there any more.", "gone")
        self.runtime.unload(pid)
        self.registry.remove(pid)
        return self.overview()

    def assign(self, feature: Any, pid: Any) -> Dict[str, Any]:
        if feature not in functions.FUNCTIONS or functions.FUNCTIONS[feature]["kind"] != "judge":
            raise DecisionApiError("That function does not judge.", "bad_function")
        if pid:
            prov = self.registry._find(self.registry.load(), str(pid))
            if prov is None or TYPES.get(prov.get("type") or "", {}).get("api") != "judge":
                raise DecisionApiError("Choose one of the decision engines.", "bad_engine")
        try:
            self.registry.assign_checked(feature, pid or None)
        except ValueError as exc:
            raise DecisionApiError(str(exc), "not_allowed") from None
        return self.overview()

    # -- loading -----------------------------------------------------------------------------------------

    def _local_engine(self, pid: str) -> Dict[str, Any]:
        prov = self.registry._find(self.registry.load(), pid)
        if prov is None or prov.get("type") != "decision":
            raise DecisionApiError("That is not a decision engine of this PC.", "bad_engine")
        return {"id": pid, "model": prov.get("model") or "", "device": prov.get("device") or "cuda", "idle_minutes": prov.get("idle_minutes", IDLE_DEFAULT_MINUTES)}

    def load(self, pid: str) -> Dict[str, Any]:
        try:
            self.runtime.load(self._local_engine(pid))
        except DecisionError as exc:
            raise DecisionApiError(str(exc), "engine") from None
        return self.overview()

    def unload(self, pid: str) -> Dict[str, Any]:
        self._local_engine(pid)
        self.runtime.unload(pid)
        return self.overview()

    def test(self, pid: str) -> Dict[str, Any]:
        """Loads the engine if needed and asks it one fixed question: the time to load and the time to answer."""
        engine = self._local_engine(pid)
        started = time.time()
        try:
            loaded = self.runtime.status().get(pid) is not None
            self.runtime.load(engine)
            load_s = 0.0 if loaded else round(time.time() - started, 2)
            messages, letters, names = dprompt.build(TEST_QUESTION, TEST_OPTIONS, "Good morning, how are you?")
            probs = self.runtime.score(engine, messages, letters)
        except DecisionError as exc:
            return {"ok": False, "error": str(exc)}
        choice, scores = dprompt.pick(probs, letters, names)
        return {"ok": choice == "yes", "choice": choice, "scores": scores, "ms": probs.get("_ms", 0), "load_s": load_s}

    # -- asking ------------------------------------------------------------------------------------------

    def choose(self, body: Dict[str, Any]) -> Dict[str, Any]:
        """A typed question for the engine a function is pointed at: {choice, scores, engine, source}. `choice` is None when nobody answers (no engine
        chosen, the engine failed or was below `min_confidence`): what asked then falls back to its own default."""
        feature = body.get("feature")
        options = body.get("options")
        if feature not in functions.FUNCTIONS or functions.FUNCTIONS[feature]["kind"] != "judge":
            raise DecisionApiError("That function does not judge.", "bad_function")
        if not isinstance(options, dict) or not options or not all(isinstance(k, str) and isinstance(v, str) for k, v in options.items()):
            raise DecisionApiError("Send the options as {name: what it means}.", "bad_options")
        question, context = str(body.get("question") or ""), str(body.get("context") or "")
        pid = self.registry.chosen(feature)
        ok, why = self.registry.check(feature, pid or None)
        none = {"choice": None, "scores": {}, "engine": pid, "source": ""}
        if not pid or not ok:
            return {**none, "reason": why or "no engine is chosen for this function"}
        prov = self.registry._find(self.registry.load(), pid) or {}
        if prov.get("type") == "decision":
            try:
                messages, letters, names = dprompt.build(question, options, context)
                probs = self.runtime.score(self._local_engine(pid), messages, letters)
            except DecisionError as exc:
                return {**none, "reason": str(exc)}
            floor = float(body.get("min_confidence") or 0.0)
            choice, scores = dprompt.pick(probs, letters, names, floor)
            return {"choice": choice, "scores": scores, "engine": pid, "source": "decision", "ms": probs.get("_ms", 0)}
        judge = Judge(feature, self.registry, None, self.ledger)
        choice = judge.choose(question, options, context)
        return {**none, "choice": choice, "source": judge.last_source}

    def desktop(self, body: Dict[str, Any]) -> Dict[str, Any]:
        """Where a spoken command for the desktop goes (`direct` or `agent`) and whether the person is asked first (tadamoo/decision/desktop.py).
        `level` is the permission level of the voice channel."""
        text = str(body.get("text") or "").strip()
        if not text:
            raise DecisionApiError("Say the command to judge.", "bad_request")

        def choose(question: str, options: Dict[str, str], context: str) -> Dict[str, Any]:
            return self.choose({"feature": "voice_desktop", "question": question, "options": options, "context": context})
        return ddesktop.judge(text, str(body.get("level") or "default"), choose)
