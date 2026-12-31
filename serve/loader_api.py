"""The Loader's endpoints: what the page reads (GET /api/loader), the live plan of the values being edited
(POST /api/loader/plan) and the load itself (POST /api/loader/load): checked as the server would load the file,
checked against the memory free now (a plan that does not fit is refused unless the request says "force": true),
written to the --config file (FILE.bak kept) and applied by restarting the engine inside this server."""
from __future__ import annotations

import os
import threading

from serve import engines, flag_table, hardware, loader, settings
from serve.config import RUNNING_MAX, engine_flags_of, engine_words
from serve.engine.vision import VISION_MODES
from tadamoo import min_context

FIELD_NAMES = [f"{s}.{k}" for s, k in settings.LOADER_FIELDS]


_flags_cache: dict = {}


def engine_flags(engine_bin: str | None) -> set[str] | None:
    """The flags the engine binary knows (config.engine_flags_of), read again only when the file changes."""
    try:
        st = os.stat(engine_bin)
    except (OSError, TypeError):
        return None
    key = (str(engine_bin), st.st_mtime_ns, st.st_size)
    if _flags_cache.get("key") != key:
        _flags_cache.update(key=key, flags=engine_flags_of(engine_bin))
    return _flags_cache["flags"]


def known_flags(svc) -> set[str] | None:
    """The flags this server's engine binary knows; None for the mock engine or when the binary cannot be read."""
    sup = sup_of(svc)
    if sup.mock:
        return None
    try:
        return engine_flags(sup._parse()[0].engine_bin)
    except (ValueError, SystemExit, AttributeError):
        return None


def engine_bin_of(svc) -> str | None:
    """The engine binary this server starts; None for the mock engine or when the arguments cannot be read."""
    sup = sup_of(svc)
    if sup.mock:
        return None
    try:
        return sup._parse()[0].engine_bin
    except (ValueError, SystemExit, AttributeError):
        return None


def unsupported(values: dict, known: set[str] | None) -> list[str]:
    """The Loader fields among `values` that would pass an engine flag the binary does not know."""
    if known is None:
        return []
    out = []
    for name, value in values.items():
        section, key = name.split(".", 1)
        words = engine_words(key, value) if section == "engine" and value is not None else []
        if words and words[0] not in known:
            out.append(name)
    return out


def not_for_model(arch: str | None) -> list[str]:
    """The Loader fields whose engine flag the architecture does not take (data/flags.toml); none for an unknown one."""
    if not arch:
        return []
    table = flag_table.load()["engine"]
    out = []
    for name in FIELD_NAMES:
        section, key = name.split(".", 1)
        facts = flag_table.facts(table.get(key, {})) if section == "engine" else {}
        takes, but = facts.get("models"), facts.get("except")
        if (takes and arch not in takes) or (but and arch in but):
            out.append(name)
    return out


def drafter_choices(facts: dict) -> list[str]:
    """The values of `--drafter` the selected model can run, in the order of the page: `mtp` needs the pack's MTP section, `dflash2` its block drafter and `dmtp` both.
    Empty when the model's engine has no such flag (data/flags.toml): its drafter, if it has one, is the pack's and is switched on or off with the MTP box."""
    if "engine.drafter" in not_for_model(facts.get("arch")):
        return []
    mtp, block = bool(facts.get("has_mtp")), bool(facts.get("has_dflash2"))
    return [name for name, ok in (("mtp", mtp), ("dflash2", block), ("dmtp", mtp and block)) if ok]


def sup_of(svc):
    """The service's supervisor; a mock one for a service built without (tests, embedding)."""
    sup = getattr(svc, "supervisor", None)
    if sup is None:
        from serve.supervisor import Supervisor
        sup = svc.supervisor = Supervisor(svc, [], mock=not hasattr(svc.engine, "restart"))
    return sup


class Refused(Exception):
    """A load that cannot go ahead: the HTTP status and the body."""

    def __init__(self, status: int, body: dict):
        super().__init__(body.get("error", {}).get("message", ""))
        self.status, self.body = status, body


def _config(svc) -> str | None:
    return (getattr(svc, "settings_info", None) or {}).get("config")


def file_values(svc) -> dict:
    path = _config(svc)
    if not path:
        return {}
    try:
        return settings.migrate_values(settings.values_of(settings.read_file(path), settings.LOADER_FIELDS))
    except (OSError, ValueError):
        return {}


def _holds(svc, sup):
    """What the running engine gives back when a load stops it: its process memory, and the VRAM its own settings
    planned (the GPU cannot say per process under WDDM)."""
    holds = loader.engine_holds(svc.engine)
    side = loader.engine_holds(getattr(svc, "vision", None))        # the image encoder's own process, when it has one
    holds = {"ram": holds["ram"] + side["ram"], "commit": holds["commit"] + side["commit"]}
    vram = 0
    if holds["ram"] or holds["commit"]:
        running = (getattr(svc, "settings_info", None) or {}).get("running") or {}
        now = loader.system_now(getattr(svc, "gpu_index", 0))
        total, free = now.get("vram_total") or 0, now.get("vram_free") or 0
        reserve = int(loader.effective(running)["engine.vram-reserve-mib"]) * loader.MiB
        vram = max(0, min(total - free, total - reserve))  # the GPU's use, at most what the engine could take
    return holds, vram


def engine_holds(svc) -> tuple[dict, int]:
    """(_holds) what the running engine gives back when a load stops it, for any plan of a load (the profiles'
    summaries too)."""
    return _holds(svc, sup_of(svc))


def _same(a, b) -> bool:
    return bool(a) and bool(b) and os.path.normcase(os.path.abspath(str(a))) == os.path.normcase(os.path.abspath(str(b)))


def facts_of(svc, model: str | None) -> dict:
    """The sizes a plan uses: the running model's, or another .basalt file's (from its header), with the engine's own KV report for an
    architecture the Loader does not size itself."""
    sup = sup_of(svc)
    running = (getattr(svc, "settings_info", None) or {}).get("model")
    if not model or _same(model, running) or _same(model, sup.facts.get("path")):
        return loader.with_engine_kv(sup.facts, engine_bin_of(svc))
    from serve import models
    try:
        facts = models.facts_for(models.check_basalt(model))
    except (OSError, KeyError) as e:
        raise ValueError(f"model: {model}: {e}") from None
    except ValueError as e:
        raise ValueError(f"model: {e}") from None
    return loader.with_engine_kv(facts, engine_bin_of(svc))


def with_projectors(facts: dict) -> dict:
    """The facts with the projector files of the models folders, which a model can read images with, and their control vectors."""
    from serve import models
    return {**facts, "projectors": models.projector_files(), "cvecs": models.control_vector_files()}


def evaluate(svc, values: dict, lang: str = "en", model: str | None = None, voice_commit: int | None = None) -> dict:
    """The plan and speed of `values` ({"engine.kv": "nvfp4", ...}; None = the engine's default) against now, for the
    running model or `model` (a .basalt file). The voice functions that load before the model take commit too: `voice_commit` bytes
    (by default what voice_loader.pending_commit says) are counted as in use already."""
    sup = sup_of(svc)
    facts = with_projectors(facts_of(svc, model))
    holds, holds_vram = _holds(svc, sup)
    system = loader.system_now(getattr(svc, "gpu_index", 0))
    if voice_commit is None:
        from serve import voice_loader
        voice_commit = voice_loader.pending_commit(svc)
    seen = system
    if voice_commit and system.get("commit_used") is not None:
        system = {**system, "commit_used": system["commit_used"] + voice_commit}
    p = loader.plan(values, facts, system, holds, holds_vram)
    if voice_commit:
        p["voice_commit"] = voice_commit
        for x in p["problems"]:
            if x["code"] == "commit":
                x["voice"] = voice_commit
    p["model"] = {k: v for k, v in facts.items() if k != "path"} | {"path": facts.get("path")}
    p["unavailable"] = not_for_model(facts.get("arch"))
    p["drafters"] = drafter_choices(facts)
    mode = str(p["values"].get("server.vision"))
    p["vision_gpu"] = {"index": int(mode), "name": hardware.gpu_name(mode)} if mode.isdigit() else None
    p["gpu"] = hardware.gpu(getattr(svc, "gpu_index", 0))
    p["warnings"] = loader.reserve_warnings(values, p["gpu"])
    p["context_over"] = loader.context_over(p["values"], facts)
    p["context_missing"] = loader.context_missing(values, facts)
    cal = loader.best_calibration(facts, {**values, "engine.kv-resident": p["values"]["engine.kv-resident"]})   # "auto" as the number it came to
    p["speed"] = loader.predict_speed(p, cal)
    p["warnings"] = p["warnings"] + loader.experts_warning(p, cal)
    p["problems"] = [{**x, "text": loader.problem_text(x, "en"), "text_it": loader.problem_text(x, "it")}
                     for x in p["problems"]]
    p["system"] = seen
    return p


def clean(values) -> dict:
    """The form's values for the Loader's fields; ValueError for anything else."""
    if not isinstance(values, dict):
        raise ValueError('send {"values": {"engine.kv": "nvfp4", ...}}')
    out = {}
    for name, value in values.items():
        if name in settings.REMOVED_KEYS:
            continue
        if name not in FIELD_NAMES:
            raise ValueError(f"{name}: not a field the Loader sets")
        section, key = name.split(".", 1)
        if name == "engine.kv-resident" and loader.is_kv_auto(value):    # the Loader's own word: resolved to a number at each load
            out[name] = "auto"
            continue
        out[name] = None if value is None or value == "" else settings.check_value(section, key, value)
    return out


def engines_info(show_all: bool = False) -> dict:
    """GET /api/loader/engines: the engines, their Models tabs for this PC and its memory pool modes."""
    from serve import engine_host
    return engines.listing(hardware.machine(), show_all, engine_host.HOST.status())


def info(svc, lang: str = "en") -> dict:
    sup = sup_of(svc)
    path = _config(svc)
    si = getattr(svc, "settings_info", None) or {}
    values = file_values(svc)
    try:
        config_model = settings.model_of(path) if path else None
    except (OSError, ValueError):
        config_model = None
    out = {"config": path, "model": {k: v for k, v in sup.facts.items() if k != "path"},
           "model_path": si.get("model"), "config_model": config_model,
           "values": values, "running": si.get("running") or {},
           "from_command_line": [n for n in si.get("cli") or [] if n in FIELD_NAMES], "fields": FIELD_NAMES,
           "defaults": loader.effective(loader.with_model_context({}, facts_of(svc, None))), "editable": False, "reason": "",
           "limits": {"running_max": RUNNING_MAX, "spec_max": settings.SPEC_MAX, "kv": list(settings.KV_MODES),
                      "vision": list(VISION_MODES), "gpus": hardware.gpu_list(),
                      "windows": os.name == "nt", "ple_io": list(settings.PLE_IO_MODES),
                      "context_max": loader.CONTEXT_UI_MAX, "prefill_ceilings": list(settings.PREFILL_CEILINGS),
                      "pool_workers_max": settings.POOL_WORKERS_MAX, "cpu_threads": os.cpu_count()},
           "status": sup.status(), "mock": sup.mock, "standby": bool(getattr(svc, "standby", False)),
           "relaunch": bool(getattr(svc, "relaunch_on_model_change", False))}
    holds, holds_vram = _holds(svc, sup)
    system = loader.system_now(getattr(svc, "gpu_index", 0))
    try:
        out["plan"] = evaluate(svc, values, lang, config_model)
        facts = facts_of(svc, config_model)
    except ValueError:
        out["plan"] = evaluate(svc, values, lang)
        facts = facts_of(svc, None)
    out["unsupported"] = unsupported({f: 1 for f in FIELD_NAMES}, known_flags(svc))
    out["unavailable"] = not_for_model(facts.get("arch"))
    out["drafters"] = drafter_choices(facts)
    from serve import local_power
    out["start_failed"] = local_power.failed_start()
    why = {}
    out["safe"] = loader.safe(with_projectors(facts), system, holds, holds_vram, why=why)
    out["safe_why"] = {k: {"en": en, "it": it} for k, (en, it) in why.items()}
    out["gpu"] = out["plan"]["gpu"]
    out["gpu_warning"] = {"it": engines.gpu_warning(out["gpu"], "it"), "en": engines.gpu_warning(out["gpu"], "en")}
    out["reserve"] = {"default_mib": out["safe"]["engine.vram-reserve-mib"],
                      "warn_mib": loader.RESERVE_WARN_MIB, "vram_total": system.get("vram_total")}
    out["machine"] = loader.machine_settings()
    out["free_share"] = loader.free_share()
    out["length"] = svc.lengths.summary() if getattr(svc, "lengths", None) is not None else {"known": False}
    runs = loader.read_calibrations(sup.facts)["runs"]
    out["calibrations"] = sorted(({"at": r.get("at"), "fingerprint": fp, "decode_off": r.get("decode_off"),
                                   "decode_on": r.get("decode_on"), "prefill": r.get("prefill"), "mock": r.get("mock")}
                                  for fp, r in runs.items()), key=lambda r: r["at"] or "", reverse=True)
    if not path:
        out["reason"] = "no_config"
    elif not os.access(path, os.W_OK):
        out["reason"] = "read_only"
    else:
        out["editable"] = True
    return out


NO_ENGINE = {"type": "invalid_request_error", "code": "no_engine",
             "message": "No engine is installed on this server, so there is nothing to load a model into. Install an engine (docs/deploy.md) or use a provider.",
             "message_it": "Su questo server non è installato nessun motore, quindi non c'è dove caricare un modello. Installa un motore (docs/deploy.md) oppure usa un provider."}


def load(svc, req: dict, voice_done: bool = False) -> dict:
    """Check, write and apply; Refused with the status and body otherwise. The voice functions that are on and not loaded load first
    (serve/voice_loader.py), so that the plan below reads the VRAM they left; `voice_done` is that job calling this again."""
    if not getattr(svc, "engine_installed", True):
        raise Refused(409, {"error": dict(NO_ENGINE)})
    sup = sup_of(svc)
    path = _config(svc)
    if not path:
        raise Refused(409, {"error": {"type": "invalid_request_error", "code": "no_config",
                                      "message": "the server was started without --config: there is no file to load from"}})
    if sup.busy() and not voice_done:
        raise Refused(409, {"error": {"type": "model_busy", "code": "busy",
                                      "message": "a load or a calibration is already running"}})
    model = req.get("model") if isinstance(req, dict) else None
    try:
        values = clean(req.get("values") if isinstance(req, dict) else None)
        auto_kv = values.get("engine.kv-resident") == "auto"       # the file gets the number the plan chooses, never the word
        settings.preview(path, {**values, "engine.kv-resident": 0} if auto_kv else values, settings.LOADER_FIELDS) if values else None
        if model is not None:
            model = settings.check_model_value("model", model)
    except ValueError as e:
        raise Refused(400, {"error": {"type": "invalid_request_error", "message": str(e)}}) from None
    merged = {**file_values(svc), **values}
    merged = {k: v for k, v in merged.items() if v is not None and k in FIELD_NAMES}
    refused = unsupported(merged, known_flags(svc))
    if refused:
        raise Refused(400, {"error": {"type": "invalid_request_error", "code": "unknown_flag",
                                      "message": ", ".join(f"--{n.split('.', 1)[1]}" for n in refused)
                                      + ": this engine binary does not know the flag; build the engine again or leave the field empty"}})
    if loader.context_missing(merged, facts_of(svc, model)):         # also when the load is forced: there is no number to load with
        from serve.engine.modelfile import NO_CONTEXT, NO_CONTEXT_IT
        raise Refused(400, {"error": {"type": "invalid_request_error", "code": "no_context", "message": NO_CONTEXT, "message_it": NO_CONTEXT_IT}})
    running = (getattr(svc, "settings_info", None) or {}).get("model")
    force = isinstance(req, dict) and bool(req.get("force"))
    mine = model is None or _same(model, running)
    voice_commit = None if mine else 0                  # a different model ends this server: the voice functions are not touched
    if not voice_done and mine and (running or sup.mock):
        from serve import voice_loader
        extra = 0 if force else voice_loader.pending_commit(svc)
        if extra:                                       # the functions would take commit first: refuse before anything loads
            early = evaluate(svc, merged, model=model, voice_commit=extra)
            short = [x for x in early["problems"] if x["code"] == "commit"]
            if short:
                raise Refused(422, {"error": {"type": "insufficient_memory", "code": "does_not_fit",
                                              "message": " ".join(x["text"] for x in short)},
                                    "problems": short, "plan": early})
        first = voice_loader.before_load(svc, req)
        if first is not None:
            return first
    p = evaluate(svc, merged, model=model, voice_commit=voice_commit)
    room = p.get("slot_context")
    if p.get("context_over") and not merged.get("engine.rope-scaling"):
        room = min(room or p["context_over"]["longest"], p["context_over"]["longest"])      # a larger number does not make the model read more than its makers declare
    if min_context.too_small(room):                      # also when the load is forced: the least a conversation works with
        raise Refused(400, {"error": {"type": "invalid_request_error", "code": min_context.CODE, "message": min_context.message(room),
                                      "message_it": min_context.message_it(room)}})
    if auto_kv:
        cells = loader.kv_auto_value(p)
        values = {**values, "engine.kv-resident": cells}
        merged = {**merged, "engine.kv-resident": cells}
    if not p["fits"] and not force:
        raise Refused(422, {"error": {"type": "insufficient_memory", "code": "does_not_fit",
                                      "message": " ".join(x["text"] for x in p["problems"])},
                            "problems": p["problems"], "plan": p})
    if model is None and not running and not sup.mock:
        raise Refused(409, {"error": {"type": "invalid_request_error", "code": "no_model",
                                      "message": "no model is chosen: pick one in the Loader's model list first"}})
    if p.get("context_over"):
        print(f"[server] warning: context {p['context_over']['asked']} is over the {p['context_over']['longest']} this model declares; loading with it", flush=True)
    from serve import local_power
    local_power.forget_failed_start()
    result = settings.save(path, values, settings.LOADER_FIELDS) if values else {"changed": [], "values": merged}
    if model is not None:
        from serve import models
        changed = settings.set_model(path, model, models.basalt_info(model, os.path.getsize(model)).get("name"))
        result["changed"] = result["changed"] + changed["changed"]
        if not _same(model, running) and getattr(svc, "relaunch_on_model_change", False):
            # the program that started this server starts it again with the model now in the config file
            print(f"[server] loader: {', '.join(result['changed']) or 'no change'} saved to {path}; the server "
                  "starts again with the new model", flush=True)
            threading.Timer(0.5, svc.exit_request.set).start()
            return {"status": "restarting", "changed": result["changed"], "values": result["values"], "plan": p,
                    "notes": ["model_restart"], "model": model}
        if not _same(model, running):
            # the tokenizer, the chat template and the API name come from the model file when the server starts:
            # a different model is loaded by starting the server again, not by restarting the engine inside it
            print(f"[server] loader: {', '.join(result['changed']) or 'no change'} saved to {path}; the new model "
                  "loads when the server starts again", flush=True)
            return {"status": "saved", "changed": result["changed"], "values": result["values"], "plan": p,
                    "notes": ["model_on_restart"], "model": model}
    print(f"[server] loader: {', '.join(result['changed']) or 'no change'} saved to {path}; reloading the engine",
          flush=True)
    from serve import voice_loader
    voice_loader.llm_reloaded()
    if not (sup.reload(held=True) if voice_done else sup.reload()):
        raise Refused(409, {"error": {"type": "model_busy", "code": "busy",
                                      "message": "a load or a calibration is already running"}})
    notes = []
    port = merged.get("server.port")
    running_port = ((getattr(svc, "settings_info", None) or {}).get("running") or {}).get("server.port")
    if port is not None and running_port is not None and int(port) != int(running_port):
        notes.append("port_on_restart")                 # the HTTP server keeps its port until it starts again
    return {"status": "reloading", "changed": result["changed"], "values": result["values"], "plan": p,
            "notes": notes}


def autoload(svc) -> dict:
    """POST /api/loader/autoload: the Load with the Machine Default (else the default load profile): its voice functions are written to
    voice.json and, as for any Load, they load first and the model after. The Load's own answer with `profile`; Refused as `load` refuses."""
    from serve import profiles
    facts = facts_of(svc, None)
    name = profiles.MACHINE_NAME if profiles.get_load(profiles.MACHINE_NAME) is not None else profiles.default_name()
    values = profiles.get_load(name, facts)
    if values is None:
        raise Refused(404, {"error": {"type": "invalid_request_error", "code": "no_profile", "message": f"there is no load profile named {name!r}"}})
    req = {"values": {k: v for k, v in values.items() if k in FIELD_NAMES}}
    model = profiles.get_model(name)
    if model:
        req["model"] = model
    profiles.change({"action": "use", "name": name})
    return {**load(svc, req), "profile": name}


# ------------------------------------------------------------------------------------------------ the wizard
def _wizard_facts(svc, model):
    if model:
        return facts_of(svc, model), model
    path = _config(svc)
    try:
        config_model = settings.model_of(path) if path else None
    except (OSError, ValueError):
        config_model = None
    return facts_of(svc, config_model), config_model


def wizard_info(svc, model: str | None = None) -> dict:
    """GET /api/wizard: this PC (step 1) and the proposal for `model` (else the config file's model)."""
    sup = sup_of(svc)
    facts, model = _wizard_facts(svc, model)
    holds, holds_vram = _holds(svc, sup)
    hw = loader.wizard_hardware(getattr(svc, "gpu_index", 0))
    running = (getattr(svc, "settings_info", None) or {}).get("model")
    return {"hardware": hw, "proposal": loader.wizard_proposal(hw, facts, {}, holds, holds_vram), "model": model,
            "running_model": running, "standby": bool(getattr(svc, "standby", False)),
            "same_model": not model or _same(model, running) or sup.mock,
            "relaunch": bool(getattr(svc, "relaunch_on_model_change", False)), "status": sup.status()}


def wizard_plan(svc, req: dict) -> dict:
    """POST /api/wizard/plan: the values computed from the answers; nothing is written."""
    sup = sup_of(svc)
    facts, model = _wizard_facts(svc, req.get("model") or None)
    holds, holds_vram = _holds(svc, sup)
    hw = loader.wizard_hardware(getattr(svc, "gpu_index", 0))
    out = loader.wizard_proposal(hw, facts, req.get("answers") or {}, holds, holds_vram)
    out["model_path"] = model
    return out


def wizard_measure(svc, req: dict) -> dict:
    """POST /api/wizard/measure {"model", "values"}: measure the values with this server's model now; with another
    model, save it with the values and start the server again with it (when its owner can), then measure."""
    sup = sup_of(svc)
    path = _config(svc)
    if not path:
        raise Refused(409, {"error": {"type": "invalid_request_error", "code": "no_config",
                                      "message": "the server was started without --config: there is no file to load from"}})
    if sup.busy():
        raise Refused(409, {"error": {"type": "model_busy", "code": "busy",
                                      "message": "a load, a calibration or a measurement is already running"}})
    try:
        values = clean(req.get("values"))
        model = settings.check_model_value("model", req["model"]) if req.get("model") else None
    except ValueError as e:
        raise Refused(400, {"error": {"type": "invalid_request_error", "message": str(e)}}) from None
    now = loader.system_now(getattr(svc, "gpu_index", 0))
    limit, used = loader.commit_limit_of(now)[0], now.get("commit_used")
    if limit and used is not None and used / limit >= loader.MEASURE_COMMIT_MAX:
        raise Refused(409, {"error": {"type": "insufficient_memory", "code": "commit_high",
                                      "message": f"the commit in use is {used / limit:.0%} of the limit: the "
                                                 f"measurement starts only below {loader.MEASURE_COMMIT_MAX:.0%}"}})
    running = (getattr(svc, "settings_info", None) or {}).get("model")
    if model and not _same(model, running) and not sup.mock:
        if not getattr(svc, "relaunch_on_model_change", False):
            raise Refused(409, {"error": {"type": "invalid_request_error", "code": "load_first",
                                          "message": "the measurement runs with the model this server has: load the "
                                                     "model first, then measure"}})
        clean_values = {k: v for k, v in values.items() if v is not None}
        loader.save_machine_settings({"pending_measure": {"model": model, "values": clean_values,
                                                          "at": loader.now_iso()}})
        out = load(svc, {"values": clean_values, "model": model})
        return {**out, "measure": "after_restart"}
    if not sup.measure({k: v for k, v in values.items() if v is not None}):
        raise Refused(409, {"error": {"type": "model_busy", "code": "busy",
                                      "message": "a load, a calibration or a measurement is already running"}})
    return {"status": "measuring"}


def pending_measure(svc) -> bool:
    """At the start of a server the wizard restarted with another model: its measurement starts now (True)."""
    pm = loader.machine_settings().get("pending_measure")
    running = (getattr(svc, "settings_info", None) or {}).get("model")
    if not isinstance(pm, dict) or not _same(pm.get("model"), running):
        return False
    loader.save_machine_settings({"pending_measure": None})
    print("[server] the configuration wizard measures the values it chose for this model", flush=True)
    return sup_of(svc).measure(pm.get("values") or {})


def wizard_save(svc, req: dict) -> dict:
    """POST /api/wizard/save: this PC's answers and Machine Default (load profile with the model, inference preset)."""
    facts, model = _wizard_facts(svc, req.get("model") or None)
    values = clean(req.get("values"))
    port = ((getattr(svc, "settings_info", None) or {}).get("running") or {}).get("server.port")
    return loader.wizard_save(model, values, req.get("free_share", loader.free_share()),
                              int(req.get("vram_reserve_mib") or values.get("engine.vram-reserve-mib") or 0),
                              req.get("monitor"), facts.get("sampling") or {}, req.get("measured"), port)
