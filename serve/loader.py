"""The Loader: the engine settings a load uses, the memory they need next to what this PC has free now, and the speed
they should give.

Memory follows the engine's own sizing (src/program/generate.cpp, src/core/layer.cpp, src/core/mtp.cpp,
src/core/expert_source.cpp): the KV and indexer bytes per token of each --kv format, the fixed state of a session,
the dense arena from the model file, the drafter, the expert cache that takes the VRAM left over, and on the host the
resident copy of the experts that are not in that cache. What the engine cannot know before it runs (CUDA's own
context, the server's heap) is an estimate, named as one. Windows charges VRAM allocations to the commit, so the
commit a load needs is its committed host memory plus the VRAM it allocates; file-backed maps (the PLE table with
--ple-io ram) take RAM but no commit.

Rules: a share of the physical RAM and of the commit limit stays free for the other programs (15% unless the user
chose another share in the configuration wizard, never less than FREE_FLOOR), and the page file never grows: a plan
that breaks one of them is refused.

The configuration wizard (wizard_*(), GET/POST /api/wizard, python -m serve.loader wizard) reads this PC, asks what to
leave free and where the monitor is, computes the values with safe(), may measure them on a real load, and saves
them as the "Machine Default" load profile and inference preset; this PC's answers stay in machine.json in the user's
data folder.

Speed is predicted from a calibration measured on this model (or the seed figures until there is one), scaled by a
simple model that is documented on predict_speed()."""
from __future__ import annotations

import ctypes
import datetime
import hashlib
import json
import math
import os
import re
import sys
import tempfile
from pathlib import Path

from serve.config import SIDE_SLOT_DEFAULT
from tadamoo import min_context

GiB, MiB = 1 << 30, 1 << 20
FREE_SHARE = 0.15                       # the share of RAM and of the commit limit that stays free, until the user sets one
FREE_SHARE_MIN, FREE_SHARE_MAX = 0.05, 0.5
FREE_FLOOR = 2 * GiB                    # at least this much RAM and commit stay free, whatever the share
MEASURE_COMMIT_MAX = 0.75               # the wizard measures only with less of the commit limit in use
CONTEXT_UI_MAX = 262144                 # the longest context the Loader offers

# KV + indexer state per token of one session: 12 attention layers x (K/V cell + fp32 pooled indexer key 128 B +
# page table 1 B) + RoPE table and cell scores (layer.cpp qsa_state_bytes, session.cpp session_bytes)
KV_TOKEN_BYTES = {"fp16": 26384, "int8": 14480, "nvfp4": 8720, "k8v5": 12944, "k8v4": 11600}
KV_CELL_BYTES = {"fp16": 2048, "int8": 1056, "nvfp4": 576, "k8v5": 928, "k8v4": 816}    # one layer's K/V of one token
SESSION_FIXED = 126 * MiB               # GDN recurrence and conv history (36 layers) and the scratch of one session
VERIFY_WINDOWS = 96 * MiB               # kWindowMib
LATE_DEVICE = 96 * MiB                  # late allocations the engine keeps back in serve mode
CUDA_CONTEXT = 600 * MiB                # estimate: CUDA context, cuBLAS and kernels (the engine sees less free VRAM)
VISION_SIDECAR = int(2.2 * GiB)         # --vision on: the encoder process on the main GPU
MIN_CACHE_SLOTS = 256                   # below this the prompt reads cannot borrow slots (k + 128 <= slots)
RESIDENT_SPARE_BLOBS = 96               # spare places of the resident copy
PROMPT_CHECKPOINT = 118 * MiB           # one --prompt-cache checkpoint of the recurrent state
ATTENTION_LAYERS = 12                   # layers with a KV cache; KV_CELL_BYTES is one of them
KV_HOST = "host"                       # ... or this word, for the models whose KV cells move to RAM whole (settings.KV_HOST)
KV_RESIDENT_MIN = 20480                 # --kv-resident keeps at least this many cells in VRAM
PLE_ROW_CACHE = 1048576 * 90            # --ple-io direct: the row cache
HOST_OTHER = 2 * GiB                    # estimate: the server, the engine heap and CUDA's host runtime
# the prompt path's lend region (generate.cpp plan_lend: at most kAutoLendPct of the cache's slots, 128 left): with
# resident experts the engine also keeps the lent slots' experts in RAM, as far as RAM allows down to its own margin
# (platform ram_margin(): 15% of the RAM, at least 2 GiB, plus kLateHostBytes) of min(free RAM, commit left)
LEND_PCT = 85
LEND_BYTES_PER_TOKEN = 340 * 1024       # the lend region per token of the chunk (measured: 4845 slots of 2.18 MB for
                                        # a 30976-token chunk on the 3-bit file)
ENGINE_LATE_HOST = 2 * GiB
MEMORY_PLAN_VERSION = 2                 # memory records measured against an older plan are not added (plan())
MTP_EXPERT_BLOB = 1382400
MTP_WINDOWS = (5, 7, 8)                 # the maximum verify windows the measurement tries, by drafter (spec_windows)
DFLASH2_WINDOWS = (4, 8, 16)
DFLASH2_FIXED = 176 * MiB               # a DFlash 2 drafter's memory beside its weights: a fixed part, and a part per window position
DFLASH2_ROW = 11 * MiB

# what the engine does without the key (generate.cpp option defaults)
ENGINE_DEFAULTS = {"engine.max-context": 4096, "engine.kv": "fp16", "engine.prefill": None, "engine.spec": 0,
                   "engine.expert-cache": 0, "engine.resident-experts": False,
                   "engine.vram-reserve-mib": 700, "engine.ple-io": "ram", "engine.pool-workers": None,
                   "server.max-running": 1, "server.side-slot": SIDE_SLOT_DEFAULT, "server.vision": "off", "server.vision-projector": "auto", "server.vision-hold": "keep", "server.media-cache": False, "engine.relaxed-drafting": None, "engine.drafter": None,
                   "server.port": 7232,
                   "engine.kv-resident": 0, "engine.resident-budget-gib": None, "engine.mmap-experts": False,
                   "engine.adapt-swaps": 96, "engine.prefill-cpu-share": 0.6, "engine.vram-elastic": True,
                   "engine.keep-vram-commit": False, "engine.expert-profile-save": None,
                   "engine.expert-profile-save-every": 10,
                   "engine.prompt-cache": 6, "engine.prompt-cache-every": 16384, "engine.prompt-cache-root": 2048,
                   "engine.conversation-cache-mib": 0, "engine.conversation-cache-slots": 4,
                   "engine.conversation-cache-min-free-mib": 2560, "engine.conversation-cache-page-lock": "on",
                   "engine.late-edit-checkpoint": False, "server.vision-cache-mib": 1024, "server.terse": False,
                   "engine.draft-vocab": None, "engine.diag-batch-check": False, "engine.diag-gpu-check": False, "engine.diag-gpu-same": False, "engine.diag-serial-prompt": False, "engine.diag-tier-frozen": False, "engine.diag-fixed-experts": False, "engine.diag-main-card-bits": False, "engine.diag-teacher": False, "engine.diag-tree-verify": False, "engine.diag-sleep-refuse": False, "engine.diag-drafter-gpu": -1, "engine.diag-gpu-cut": 0, "engine.diag-rows": 0, "engine.diag-tier-ram": -1, "engine.diag-tier-vram": -1, "engine.diag-dump": None, "engine.diag-gpu-ref": None, "engine.diag-gpu-trace": None, "engine.diag-logits": None, "engine.diag-tensor-link": None, "engine.kv-disk": None, "server.listen-fd": None, "server.log-colors": "auto",
                   "engine.rope-scaling": None, "engine.rope-scale": None, "engine.rope-freq-base": 0,
                   "server.grammar": True, "engine.script-filter": "off",
                   "server.answer-room": 0, "server.video-max-tokens": 8192, "server.max-payload-mib": 256, "server.thinking-loop-tokens": 0,
                   "server.passage-loop-tokens": 12, "server.passage-loop-times": 4, "server.passage-loop-window": 2000,
                   "server.thinking-passage-loop-tokens": 30, "server.thinking-passage-loop-times": 5, "server.thinking-passage-loop-window": 3000}

# "Valori sicuri" are computed from this PC and the model (safe()); SAFE is what that gives on one example PC (an RTX
# 5090 with 32 GiB, 128 GiB of RAM, a processor with 8 performance and 16 efficiency cores, the IQ3_XXS file with its
# drafter and vision projector), kept as a documented example and for the tests
SAFE = {"engine.max-context": 262144, "engine.kv": "nvfp4", "engine.prefill": "auto", "engine.spec": 7,
        "engine.expert-cache": "auto", "engine.resident-experts": True,
        "engine.vram-reserve-mib": 1536, "engine.ple-io": "direct", "engine.pool-workers": 15,
        "server.max-running": 1, "server.side-slot": 0, "server.vision": "dynamic"}

# seed speeds until this model is calibrated; SEED["note"] names their source
SEED = {"source": "seed", "decode_spec0": 184.0, "decode_spec7": 320.0, "hit_rate": 0.984, "cache_share": 0.37,
        "prefill": 892.0, "prefill_chunk": 512, "accept": None, "visible_share": None,
        "note": "README: IQ3_XXS, RTX 5090 @400 W, 184 tok/s spec 0, 320 tok/s spec 7; Strata on this PC: "
                "188 tok/s (spec 4, reasoning off, 98.4% expert-cache hits), prefill 892 tok/s at 512-token chunks"}
SPEC_COST = 0.05          # extra cost of each drafted token in a verify step, as a share of a plain step
MISS_COST = 30.0          # a decode step's slowdown per unit of expert-cache misses
PREFILL_HALF = 768        # the chunk at which prefill runs at half its large-chunk rate

# a demo model for the mock engine: the sizes of the IQ3_XXS file
DEMO_FACTS = {"name": "demo model (mock engine)", "path": None, "experts_bytes": 53477376000, "n_layers": 48,
              "n_expert": 512, "context_length": 262144, "max_blob": 2176000, "dense_bytes": 1538035200, "head_bytes": 437043200,
              "has_mtp": True, "mtp_bytes": 116099072 + 707788800, "n_vocab": 248320, "token_embd_bytes": 273152000,
              "ple_bytes": 28800138240, "mmproj_bytes": 904004352, "profile_slots": 24576, "has_profile": True,
              "sampling": {"temperature": 1.0, "top_p": 0.95, "top_k": 20, "min_p": 0.0, "presence_penalty": 0.0}}


# ------------------------------------------------------------------------------------------------ the model file
def model_facts(path: str | None) -> dict:
    """The sizes a plan needs, read from the .basalt file's sections and meta (DEMO_FACTS without a file)."""
    if not path:
        return dict(DEMO_FACTS)
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
    from model_file import ModelFile, meta_sampling
    mf = ModelFile(path)
    meta = json.loads(mf.read("meta"))
    size = lambda name: mf.section(name)[1] if name in mf.sections else 0   # noqa: E731
    tensors = meta.get("tensors") if isinstance(meta.get("tensors"), dict) else {}
    tb = lambda name: int((tensors.get(name) or {}).get("bytes") or 0)       # noqa: E731
    blobs, n_expert = [], 0
    if "experts.layout" in mf.sections:
        text = mf.read("experts.layout").decode("utf-8", "replace")
        m = re.search(r"n_expert (\d+)", text)
        n_expert = int(m.group(1)) if m else 0
        for line in text.splitlines():
            f = line.split()
            if len(f) == 5 and not line.startswith("#") and f[4].isdigit():
                blobs.append(int(f[4]))
    head = tensors.get("output.weight") or {}
    shape = head.get("shape") or [0, 0]
    profile = meta.get("profile") if isinstance(meta.get("profile"), dict) else {}
    vision_problem, vision_fix, mmproj_bytes = None, None, size("vision/mmproj")
    if "vision/mmproj" in mf.sections:                  # a projector the engine's encoder would refuse at start
        from serve import models
        vision_problem = models.embedded_projector_problem(str(path))
        vision_fix = None if vision_problem else models.embedded_projector_fix(str(path))
        if vision_fix and vision_fix["tensors"]:        # with other tensor types: rewritten at the load, a little larger
            mmproj_bytes = vision_fix["bytes"]
        else:
            vision_fix = None
    return {"name": meta.get("name") or Path(path).stem, "path": str(path), "experts_bytes": size("experts"),
            "n_layers": len(blobs), "n_expert": n_expert, "max_blob": max(blobs) if blobs else 0,
            "dense_bytes": size("dense") or (size("gguf") if "experts" not in mf.sections else 0), "head_bytes": tb("output.weight"),
            "has_mtp": "mtp/dense" in mf.sections, "has_dflash2": "dflash2" in mf.sections, "dflash2_bytes": size("dflash2"), "mtp_bytes": size("mtp/dense") + size("mtp/experts"),
            "n_vocab": int(shape[-1]) if shape else 0, "token_embd_bytes": tb("token_embd.weight"),
            "ple_bytes": tb("per_layer_token_embd.weight"), "mmproj_bytes": mmproj_bytes,
            "profile_slots": int(profile.get("slots") or 0), "has_profile": "profile" in mf.sections,
            "meta_hash": mf.sections["meta"][2].hex()[:16], "sampling": meta_sampling(meta)[0],
            "vision_problem": vision_problem, "vision_fix": vision_fix, **_geometry(meta)}


def _geometry(meta: dict) -> dict:
    """The architecture, width and layer count the pack's GGUF metadata names (what a control vector must match), and the longest context
    its makers declare for it (`<arch>.context_length`; None when the file does not say)."""
    kv = meta.get("gguf_kv") if isinstance(meta.get("gguf_kv"), dict) else {}
    arch = kv.get("general.architecture") if isinstance(kv.get("general.architecture"), str) else None
    num = lambda key: kv.get(f"{arch}.{key}") if arch and isinstance(kv.get(f"{arch}.{key}"), int) else None   # noqa: E731
    return {"arch": arch, "n_embd": num("embedding_length"), "n_block": num("block_count"), "context_length": num("context_length")}


# ------------------------------------------------------------------------------------------------ this PC now
def _windows_memory() -> dict | None:
    class MS(ctypes.Structure):
        _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
    m = MS()
    m.dwLength = ctypes.sizeof(MS)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
        return None
    return {"ram_total": m.ullTotalPhys, "ram_available": m.ullAvailPhys, "commit_limit": m.ullTotalPageFile,
            "commit_used": m.ullTotalPageFile - m.ullAvailPageFile}


def _linux_memory() -> dict | None:
    try:
        info = {k: int(v.split()[0]) * 1024 for k, v in (line.split(":", 1) for line in open("/proc/meminfo"))}
    except (OSError, ValueError):
        return None
    return {"ram_total": info.get("MemTotal"), "ram_available": info.get("MemAvailable"),
            "commit_limit": info.get("CommitLimit"), "commit_used": info.get("Committed_AS")}


def system_now(gpu_index: int = 0) -> dict:
    """RAM, commit and VRAM of this PC now, in bytes; a value that cannot be read is None."""
    fake = os.environ.get("TADAMOO_FAKE_SYSTEM")
    if fake and os.environ.get("TADAMOO_FAKE_SYSTEM_OK") == "1":       # the mock server's demo readings
        return {k: int(v) for k, v in json.loads(fake).items()}
    mem = (_windows_memory() if os.name == "nt" else _linux_memory()) or {}
    out = {"ram_total": mem.get("ram_total"), "ram_available": mem.get("ram_available"),
           "commit_limit": mem.get("commit_limit"), "commit_used": mem.get("commit_used"),
           "vram_total": None, "vram_free": None}
    if os.name == "nt" and mem.get("ram_total") and counts_page_file_max():
        from serve import hardware
        top = hardware.page_file_max_mib()
        if top:
            out["commit_limit_max"] = mem["ram_total"] + top * MiB
    try:
        from serve.util.telemetry import _Nvml
        nv = _Nvml(int(gpu_index or 0))
        if nv.ok():
            m = nv.Mem()
            if nv.lib.nvmlDeviceGetMemoryInfo(nv.dev, ctypes.byref(m)) == 0:
                out["vram_total"], out["vram_free"] = int(m.total), int(m.free)
    except Exception:  # noqa: BLE001 - an unreadable GPU leaves None
        pass
    return out


def engine_holds(engine) -> dict:
    """What the running engine process holds and gives back when it stops: RAM (working set) and commit (private
    bytes); zeros when it is not running or cannot be read."""
    proc = getattr(engine, "proc", None)
    alive = getattr(engine, "alive", None)
    if proc is None or (callable(alive) and not alive()):
        return {"ram": 0, "commit": 0}
    try:
        import psutil
        mi = psutil.Process(proc.pid).memory_info()
        return {"ram": int(mi.rss), "commit": int(getattr(mi, "private", 0) or getattr(mi, "vms", 0))}
    except Exception:  # noqa: BLE001 - psutil missing or the process gone
        return {"ram": 0, "commit": 0}


# ------------------------------------------------------------------------------------------------ this PC's own settings
MONITOR_PLACES = ("primary", "secondary", "none")


def machine_path() -> Path:
    from serve import userdata
    return userdata.path("machine.json")


_machine_cache: dict = {}


def machine_settings() -> dict:
    """This PC's answers to the configuration wizard: {"free_share", "vram_reserve_mib", "monitor": primary |
    secondary | none, "wizard": {...}}; {} before the wizard."""
    p = machine_path()
    try:
        st = p.stat()
    except OSError:
        return {}
    key = (str(p), st.st_mtime_ns, st.st_size)
    if _machine_cache.get("key") != key:
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        _machine_cache.update(key=key, data=data if isinstance(data, dict) else {})
    return dict(_machine_cache["data"])


def save_machine_settings(changes: dict) -> dict:
    data = {**machine_settings(), **changes}
    p = machine_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=p.parent, prefix="machine.", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(tmp, p)
    return data


def check_free_share(value) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or \
            not FREE_SHARE_MIN <= float(value) <= FREE_SHARE_MAX:
        raise ValueError(f"free_share: a share from {FREE_SHARE_MIN} to {FREE_SHARE_MAX} (0.15 = 15%), not {value!r}")
    return round(float(value), 4)


def free_share() -> float:
    """The share of RAM and of the commit limit left to the other programs: the user's, else FREE_SHARE."""
    try:
        return check_free_share(machine_settings().get("free_share", FREE_SHARE))
    except ValueError:
        return FREE_SHARE


def commit_limit_of(system: dict) -> tuple:
    """(the commit limit a plan counts, whether it is the page file's maximum): RAM plus the page file's MAXIMUM when `system_now` gave it
    (a dynamic page file grows on demand, up to that), else the limit now."""
    limit, top = system.get("commit_limit"), system.get("commit_limit_max")
    if limit and top and top > limit:
        return top, True
    return limit, False


def counts_page_file_max() -> bool:
    """Whether the commit the plan counts is RAM plus the page file's MAXIMUM (Windows grows the file while the model loads) instead of its size now. On unless
    the person turns it off: an allocation that arrives faster than the file grows can stop a load."""
    return machine_settings().get("commit_counts_page_file_max") is not False


def free_share_chosen() -> float | None:
    """The share of RAM the person set (Settings or the wizard); None when they never did, and the engine keeps its own."""
    try:
        value = machine_settings().get("free_share")
        return None if value is None else check_free_share(value)
    except ValueError:
        return None


def keep_bytes(total: int | None, share: float) -> int:
    return max(int(share * total), FREE_FLOOR) if total else 0


def pct(share: float) -> str:
    return f"{share * 100:.0f}%"


# ------------------------------------------------------------------------------------------------ the values
def effective(values: dict) -> dict:
    """The values with the engine's defaults filled in for the absent ones."""
    out = dict(ENGINE_DEFAULTS)
    out.update({k: v for k, v in (values or {}).items() if k in ENGINE_DEFAULTS and v is not None})
    return out


def with_model_context(values: dict, facts: dict | None) -> dict:
    """The values with the context of an empty field: the longest the model declares in its file (what the start gives the engine too),
    and the KV format the model's engine starts with when the field is empty."""
    longest = (facts or {}).get("context_length")
    out = {**values, "engine.max-context": int(longest)} if longest and (values or {}).get("engine.max-context") is None else values
    formats = kv_formats(facts)
    if formats and (out or {}).get("engine.kv") is None:
        out = {**out, "engine.kv": formats["default"]}
    return out


def kv_formats(facts: dict | None) -> dict | None:
    """The KV formats the model's engine takes ({"supported", "default", "experimental"}): the engine's own list for the architectures it
    plans (facts["kv_engine"], loader_api.with_engine_kv), the Loader's for the Qwen ones; None when the architecture is unknown."""
    engine = (facts or {}).get("kv_engine")
    if engine:
        return engine
    formats = KV_PYTHON_FORMATS.get((facts or {}).get("arch"))
    return {"supported": list(formats), "default": "fp16", "experimental": ["k8v5"]} if formats else None


def kv_sizes(facts: dict | None, kvf: str) -> tuple[int, int, int]:
    """(bytes of one token's KV, bytes one conversation holds whatever its length, bytes of one token's cells in the layers that stream)
    in format `kvf`: the engine's own figures where it reported them for this model, else the Loader's tables."""
    cost = (((facts or {}).get("kv_engine") or {}).get("cost") or {}).get(kvf)
    if cost:
        return cost["per_token"], cost["fixed"], cost["per_token"]
    kvf = kvf if kvf in KV_TOKEN_BYTES else "fp16"
    return KV_TOKEN_BYTES[kvf], SESSION_FIXED, ATTENTION_LAYERS * KV_CELL_BYTES[kvf]


_engine_kv: dict = {}
KV_PLAN_CONTEXT = 262144                # the context the engine is asked to plan at: its KV bytes are linear in it


def with_engine_kv(facts: dict, engine_bin: str | None) -> dict:
    """The facts with the engine's own KV report (`facts["kv_engine"]`: supported, default, experimental and, per format, the bytes of a
    token and the fixed bytes of a conversation) for an architecture whose KV the Loader's tables do not size. One `--gpu-plan` run per
    format, read again only when the engine binary or the model file changes. The facts as they were when the engine reports no KV
    formats for the model or cannot be asked."""
    path = (facts or {}).get("path")
    if not path or not engine_bin or (facts or {}).get("arch") in KV_PYTHON_FORMATS or "kv_engine" in facts:
        return facts
    try:
        key = (str(engine_bin), os.stat(engine_bin).st_mtime_ns, str(path), os.stat(path).st_mtime_ns)
    except (OSError, TypeError):
        return facts
    if key not in _engine_kv:
        _engine_kv.clear()
        _engine_kv[key] = _ask_engine_kv(engine_bin, str(path))
    report = _engine_kv[key]
    return {**facts, "kv_engine": report} if report else facts


def _ask_engine_kv(engine_bin: str, path: str) -> dict | None:
    from serve.engine.vision import model_plan
    try:
        first = model_plan(engine_bin, path, None, [])
    except ValueError:
        return None
    formats = first.get("kv")
    if not isinstance(formats, dict) or not formats.get("supported"):
        return None
    cost = {}
    for fmt in formats["supported"]:
        try:
            plan_kv = model_plan(engine_bin, path, None, ["--kv", fmt, "--max-context", str(KV_PLAN_CONTEXT)])
            card = ((plan_kv.get("memory") or {}).get("cards") or [{}])[0].get("kv") or {}
        except ValueError:
            continue
        per_token, full = card.get("per_token"), card.get("full")
        if isinstance(per_token, int) and isinstance(full, int) and per_token > 0 and full >= per_token * KV_PLAN_CONTEXT:
            cost[fmt] = {"per_token": per_token, "fixed": full - per_token * KV_PLAN_CONTEXT}
    return {"supported": list(formats["supported"]), "default": formats.get("default") or formats["supported"][0],
            "experimental": list(formats.get("experimental") or []), "cost": cost}


def safe_kv(facts: dict | None) -> str:
    """The smallest KV format the model takes: nvfp4 for the Qwen architectures, else the least bytes a token by the engine's figures."""
    cost = ((facts or {}).get("kv_engine") or {}).get("cost") or {}
    return min(cost, key=lambda k: cost[k]["per_token"]) if cost else "nvfp4"


def context_missing(values: dict, facts: dict | None) -> bool:
    """Whether nobody says a context: neither the loading settings nor the model's own file. A load then has no number to start with."""
    return (values or {}).get("engine.max-context") is None and "context_length" in (facts or {}) and not facts["context_length"]


def is_kv_auto(value) -> bool:
    """`engine.kv-resident` left to the Loader: the word "auto" instead of a number of cells."""
    return isinstance(value, str) and value.strip().lower() == "auto"


def is_kv_host(value) -> bool:
    """`engine.kv-resident` as "host": the KV cells live in RAM mapped into the GPU (KV_HOST_ARCHS)."""
    return isinstance(value, str) and value.strip().lower() == KV_HOST


def kv_auto_value(p: dict):
    """What the settings file gets for a plan whose KV split the Loader decided: "host" or a number of cells."""
    auto = p.get("kv_auto") or {}
    return KV_HOST if auto.get("host") else auto.get("cells", 0)


def kv_auto_cells(first: dict, v: dict, facts: dict | None = None) -> int:
    """The cells of each layer's KV that stay in VRAM when the Loader decides, from `first`, the plan with all the KV in
    VRAM: 0 (all of it) while that plan fits, else all but what the VRAM is short of, never fewer than KV_RESIDENT_MIN;
    0 as well for a format the engine cannot stream and for a context no longer than the cells a streamed layer keeps."""
    kvf = v["engine.kv"]
    ctx = slot_context(v)
    short = max((x["need"] - x["have"] for x in first["problems"] if x["code"] == "vram" and x.get("have") is not None), default=0)
    if short <= 0 or kvf == "k8v4" or ctx <= KV_RESIDENT_MIN:
        return 0
    keep = ctx - -(-short // kv_sizes(facts, kvf)[2])
    return 0 if keep >= ctx else max(KV_RESIDENT_MIN, keep)


def slot_context(v: dict) -> int:
    """The context a conversation may reach: the whole --max-context (the engine's KV pool always holds one of that size)."""
    return int(v["engine.max-context"])


def side_context(v: dict) -> int:
    """The technical session's context: 0 when it is off, else what was asked, at most the whole context."""
    side = int(v.get("server.side-slot") or 0)
    return min(side, slot_context(v)) if side > 0 else 0


def prefill_chunk(v: dict, resident: bool | None = None) -> int:
    """The chunk the prompt is read in: auto has an 8192 ceiling, auto:N has N (reads are cut at 16384)."""
    p, ctx = v["engine.prefill"], slot_context(v)
    if p is None:
        return min(2048, ctx)
    if isinstance(p, int):
        return max(1, min(p, ctx))
    p = str(p)
    if p == "auto":
        return min(8192, ctx)
    if p.startswith("auto:"):
        return min(int(p[5:]), 16384, ctx)
    return min(2048, ctx)


def lend_tokens(v: dict) -> int:
    """The largest chunk the prompt path may lend cache slots for, with resident experts (generate.cpp: --prefill auto
    goes up to 32768 tokens, auto:N up to N, a number is the chunk; never past the context)."""
    p, ctx = v["engine.prefill"], slot_context(v)
    if isinstance(p, int):
        return max(0, min(p, ctx))
    p = str(p or "")
    if p == "auto":
        return min(32768, ctx)
    if p.startswith("auto:") and p[5:].isdigit():
        return min(int(p[5:]), ctx)
    return min(2048, ctx)


# ------------------------------------------------------------------------------------------------ the vision projector
def projector_options(facts: dict) -> list[dict]:
    """What a model can read images with: its own projector, when the file has one, and the projector files of the models folders
    ({"value": "embedded" or the file, "name", "bytes" held in RAM, "fix" tensors rewritten at the load, "problem"})."""
    out = []
    if facts.get("mmproj_bytes"):
        out.append({"value": "embedded", "name": "embedded", "bytes": int(facts["mmproj_bytes"]),
                    "fix": int((facts.get("vision_fix") or {}).get("tensors") or 0), "problem": facts.get("vision_problem")})
    out += [{"value": p["path"], "name": p["name"], "bytes": int(p["bytes"]), "fix": int(p["fix"]), "problem": None}
            for p in facts.get("projectors") or []]
    return out


def _same_file(a, b) -> bool:
    return os.path.normcase(os.path.abspath(str(a))) == os.path.normcase(os.path.abspath(str(b)))


def pick_projector(choice, facts: dict) -> dict | None:
    """The option `choice` stands for: "embedded" (the model file's own), a file, or "auto" (the model's own when it reads, else the
    first file that does); None when the model has none to offer."""
    options = projector_options(facts)
    choice = str(choice or "auto")
    if choice == "embedded":
        return next((o for o in options if o["value"] == "embedded"), None)
    if choice != "auto":
        found = next((o for o in options if o["value"] != "embedded" and _same_file(o["value"], choice)), None)
        if found:
            return found
        from serve import models
        info = models.projector_info(choice) if os.path.isfile(choice) else None
        if info:
            return {"value": info["path"], "name": info["name"], "bytes": info["bytes"], "fix": info["fix"], "problem": None}
        return {"value": choice, "name": Path(choice).name, "bytes": 0, "fix": 0,
                "problem": {"it": "il file non c'è, o non è un proiettore che il motore legge con questo modello",
                            "en": "the file is not there, or is not a projector the engine reads with this model"}}
    usable = [o for o in options if not o["problem"]]
    own = [o for o in usable if o["value"] == "embedded"]
    return (own or usable or options or [None])[0]


def projector_path(choice, model_path: str) -> str | None:
    """The file to hand the engine for `choice` (None: the model file's own projector); ValueError when the choice cannot be used."""
    from serve import models
    facts = {**model_facts(model_path), "projectors": models.projector_files()}
    picked = pick_projector(choice, facts)
    if picked is None:
        raise ValueError("no vision projector: this model file has none and none was found in the models folders")
    if picked["problem"]:
        raise ValueError(f"the vision projector is not usable: {picked['problem']['en']}")
    return None if picked["value"] == "embedded" else picked["value"]


# ------------------------------------------------------------------------------------------------ control vectors
KV_PYTHON_FORMATS = {"qwen4exp": ("fp16", "int8", "nvfp4", "k8v4", "k8v5"),     # the architectures whose KV the tables above size,
                     "qwen35": ("fp16", "int8", "nvfp4", "k8v5"),                # with the formats their engine takes
                     "qwen35moe": ("fp16", "int8", "nvfp4", "k8v5")}
KV_HOST_ARCHS = frozenset({"mistral5", "museglimmer"})     # their --kv-resident takes `host`, never a number of cells
PREFILL_ARCHS = frozenset({"qwen4exp"})                    # the architectures whose engine takes --prefill; the others read the prompt by their own chunking
CVEC_ARCHS = frozenset({"qwen4exp", "deepseek41", "glm5next", "mistral5", "museglimmer"})   # the architectures whose engine takes an adapter


def cvec_options(facts: dict) -> list[dict]:
    """The control vectors of the models folders made for this model: same architecture, same width, no more layers than it
    has ({"value": the file, "name", "layers", "bytes"}); none for an architecture whose engine takes no adapter."""
    if facts.get("arch") not in CVEC_ARCHS:
        return []
    width, blocks = facts.get("n_embd"), facts.get("n_block")
    return [{"value": c["path"], "name": c["name"], "layers": c["layers"], "bytes": c["bytes"]}
            for c in facts.get("cvecs") or []
            if c.get("hint") == facts["arch"] and (not width or c.get("width") == width)
            and (not blocks or not c.get("layers") or c["layers"] <= blocks)]


# ------------------------------------------------------------------------------------------------ the plan
def _item(key, nbytes, estimate=False):
    return {"key": key, "bytes": int(max(0, nbytes)), "estimate": estimate}


def plan(values: dict, facts: dict, system: dict, holds: dict | None = None, holds_vram: int = 0,
         keep_share: float | None = None, correction: dict | None = None) -> dict:
    """The memory a load with these values needs, next to what is free (plus what the running engine gives back
    when it stops: `holds` from engine_holds(), `holds_vram` its VRAM), with `keep_share` of the RAM and of the commit
    limit left free (the user's share by default). `correction` ({"ram", "commit"}; by default memory_correction())
    adds what an earlier load of this model really took above its plan. Bytes throughout."""
    share = free_share() if keep_share is None else keep_share
    values = with_model_context(values, facts)
    if (facts or {}).get("arch") and facts["arch"] not in PREFILL_ARCHS and values.get("engine.prefill") is not None:
        values = {**values, "engine.prefill": None}
    v = effective(values)
    auto_kv, by_host = None, (facts or {}).get("arch") in KV_HOST_ARCHS
    if is_kv_auto(v["engine.kv-resident"]) and by_host:     # these engines move the cells whole: in VRAM while they fit, else in RAM
        first = plan({**values, "engine.kv-resident": 0}, facts, system, holds, holds_vram, keep_share, correction)
        short = any(x["code"] == "vram" for x in first["problems"])
        auto_kv = 0
        v = effective({**values, "engine.kv-resident": KV_HOST if short else 0})
    elif is_kv_auto(v["engine.kv-resident"]):             # the Loader decides: the plan with all the KV in VRAM says how much does not fit
        first = plan({**values, "engine.kv-resident": 0}, facts, system, holds, holds_vram, keep_share, correction)
        auto_kv = kv_auto_cells(first, v, facts)
        v = effective({**values, "engine.kv-resident": auto_kv})
    holds = holds or {"ram": 0, "commit": 0}
    par = max(1, int(v["server.max-running"]))
    ctx = slot_context(v)
    formats = kv_formats(facts)
    kv_bad = formats is not None and v["engine.kv"] not in formats["supported"]
    kvf = formats["default"] if kv_bad else v["engine.kv"]       # a format the model does not take is a problem below; its sizes are the default's
    kv_token, kv_fixed, pool_cell = kv_sizes(facts, kvf)         # the K/V of one token, all layers, is pool_cell
    kv_notes = []
    spec = int(v["engine.spec"] or 0)
    mode = v["server.vision"]
    # ---- VRAM
    dense = facts["dense_bytes"] + facts["head_bytes"]
    # --kv-resident N: only max(N, KV_RESIDENT_MIN) cells of each layer's K/V stay in VRAM and the whole K/V is pinned
    # in RAM; the per-token state (indexer keys, page table, RoPE table) stays whole. A context that fits in those
    # cells is not streamed; k8v4 cannot stream (the engine refuses it).
    notes = []
    kv_in_ram = is_kv_host(v["engine.kv-resident"])
    kv_res = 0 if kv_in_ram else int(v["engine.kv-resident"] or 0)
    vram_cells = max(kv_res, KV_RESIDENT_MIN)
    streamed = kv_res > 0 and kvf != "k8v4" and vram_cells < ctx
    if kv_res > 0 and kvf == "k8v4":
        notes.append({"code": "kv_k8v4"})
    elif kv_res > 0 and not streamed:
        notes.append({"code": "kv_fits", "cells": vram_cells})
    # the KV pool holds one conversation of the whole context; the other running requests take their cells from it as they grow
    kv = kv_token * ctx - (pool_cell * (ctx - vram_cells) if streamed else 0) + kv_fixed
    kv_host = pool_cell * ctx if streamed or kv_in_ram else 0
    if kv_in_ram:
        kv -= pool_cell * ctx
        notes.append({"code": "kv_host", "host": kv_host})
    if streamed:
        notes.append({"code": "kv_stream", "cells": vram_cells, "vram": kv, "host": kv_host})
    if auto_kv is not None and streamed:
        notes.append({"code": "kv_auto", "cells": auto_kv})
    elif auto_kv is not None and not kv_in_ram:
        notes.append({"code": "kv_auto_fits"})
    # the technical session: one more session of its own, short context (the engine carves it like the others)
    side = side_context(v)
    side_streamed = streamed and side > vram_cells
    side_kv = (kv_token * side - (pool_cell * (side - vram_cells) if side_streamed else 0) + kv_fixed) if side else 0
    if kv_in_ram:
        side_kv -= pool_cell * side
    kv += side_kv
    kv_host += pool_cell * side if side_streamed or kv_in_ram else 0
    if side:
        notes.append({"code": "side", "context": side, "kv": side_kv})
    notes.extend(kv_notes)
    drafter = 0
    if facts.get("has_mtp") and spec >= 2:
        cell = KV_CELL_BYTES["int8" if kvf == "k8v4" or kvf not in KV_CELL_BYTES else kvf] + 128
        drafter = facts["mtp_bytes"] + (ctx + side) * cell + spec * facts.get("n_vocab", 0) * 4
    elif facts.get("has_dflash2") and spec >= 2:
        drafter = facts.get("dflash2_bytes", 0) + DFLASH2_FIXED + spec * DFLASH2_ROW         # its weights and scratch: no cache that grows with the context
    projector = pick_projector(v["server.vision-projector"], facts)
    vision_vram = VISION_SIDECAR if str(mode).isdigit() else (ctx + 64) * 12 if mode == "dynamic" else 0
    buffers = VERIFY_WINDOWS + LATE_DEVICE
    if not facts.get("has_profile"):                    # without a profile the prompt buffers are not borrowed
        buffers += (160 + prefill_chunk(v) * 680 // 1024) * MiB
    fixed = dense + kv + drafter + vision_vram + buffers + CUDA_CONTEXT
    reserve = int(v["engine.vram-reserve-mib"]) * MiB
    vram_free = system.get("vram_free")
    vram_avail = None if vram_free is None else vram_free + holds_vram
    blob = facts["max_blob"] or 1
    total_slots = facts["profile_slots"] or (facts["n_layers"] * facts["n_expert"])
    ec = v["engine.expert-cache"]
    if ec in ("auto", 0, "0", None):
        room = (vram_avail - fixed - reserve) if vram_avail is not None else 0
        slots = max(0, min(total_slots, room // blob))
    else:
        slots = min(total_slots, int(ec))
    cache = slots * blob
    vram_need = fixed + cache
    # ---- host RAM (committed unless file-backed)
    # --mmap-experts keeps the experts in the file mapping and so wins over resident-experts; --resident-budget-gib
    # makes them resident but at most that many GiB (the hottest first), the rest stays in the file
    budget = v["engine.resident-budget-gib"]
    mmap = bool(v["engine.mmap-experts"])
    resident = (bool(v["engine.resident-experts"]) or budget is not None) and not mmap
    if mmap and (v["engine.resident-experts"] or budget is not None):
        notes.append({"code": "mmap_wins"})
    if resident:
        copy = max(0, facts["experts_bytes"] - cache)
        if budget is not None:
            copy = min(copy, int(float(budget) * GiB))
            notes.append({"code": "budget", "bytes": copy})
        arena = copy + RESIDENT_SPARE_BLOBS * blob
    else:
        arena = facts["experts_bytes"] + blob
    # the conversation caches: --prompt-cache checkpoints per slot, and the parked conversations up to their budget
    checkpoints = max(0, int(v["engine.prompt-cache"])) * PROMPT_CHECKPOINT * par
    parked = int(v["engine.conversation-cache-mib"]) * MiB if int(v["engine.conversation-cache-slots"]) > 0 else 0
    if checkpoints != 6 * PROMPT_CHECKPOINT * par or parked:
        notes.append({"code": "caches", "checkpoints": int(v["engine.prompt-cache"]), "slots": par, "parked": parked})
    host = [_item("experts", arena), _item("token_embd", facts["token_embd_bytes"]), _item("checkpoints", checkpoints)]
    if kv_host:
        host.append(_item("kv_host", kv_host, True))
    if parked:
        host.append(_item("conversation", parked, True))
    held = projector["bytes"] if projector else 0
    released = mode == "dynamic" and v["server.vision-hold"] == "release"      # the encoder's weights are read again for each batch of images
    if mode == "dynamic":
        host.append(_item("vision", 0 if released else held))
    elif mode == "cpu":                                  # the sidecar keeps the projector in its own RAM
        host.append(_item("vision", held))
    ple_ram = facts["ple_bytes"] if v["engine.ple-io"] == "ram" else 0
    host.append(_item("ple", ple_ram if ple_ram else PLE_ROW_CACHE))
    host.append(_item("other", HOST_OTHER, True))
    corr = memory_correction(facts) if correction is None else correction
    if corr.get("ram"):                                 # measured at an earlier load of this model, above the plan
        host.append(_item("measured", corr["ram"]))
    # ---- available and the rules
    total, avail = system.get("ram_total"), system.get("ram_available")
    limit, counted_max = commit_limit_of(system)
    used = system.get("commit_used")
    ram_avail = None if avail is None else avail + holds["ram"]
    commit_avail = None if limit is None or used is None else limit - used + holds["commit"]
    # the lent slots' RAM copies: elastic (the engine keeps what fits above its own margin), so they are shown in the
    # need but not held against the share kept free
    lend = 0
    if resident and facts.get("has_profile") and slots > 128 and prefill_chunk(v) > 0:
        cap = min(max(0, min(slots * LEND_PCT // 100, slots - 128)) * blob, lend_tokens(v) * LEND_BYTES_PER_TOKEN)
        before = sum(h["bytes"] for h in host)          # taken before the copies are sized (the PLE table in RAM too)
        rooms = [x for x in (None if ram_avail is None else ram_avail - before,     # the PLE map takes no commit
                             None if commit_avail is None else commit_avail - vram_need - (before - ple_ram))
                 if x is not None]
        if rooms and total:
            margin = max(2 * GiB, total * 15 // 100) + ENGINE_LATE_HOST
            lend = max(0, min(cap, min(rooms) - margin))
        if lend:
            host.insert(1, _item("lend", lend, True))
    ram_need = sum(h["bytes"] for h in host)
    commit_need = ram_need - ple_ram + vram_need        # the PLE map is file-backed; VRAM is charged to the commit
    commit_need += max(0, corr.get("commit", 0) - corr.get("ram", 0))
    ram_keep = keep_bytes(total, share)
    commit_keep = keep_bytes(limit, share)
    problems = []
    if kv_bad:
        problems.append({"code": "kv_format", "kv": v["engine.kv"], "supported": formats["supported"]})
    if vram_avail is not None:
        if ec in ("auto", 0, "0", None):
            if total_slots and slots < MIN_CACHE_SLOTS:               # a dense model has no expert cache to size
                problems.append({"code": "vram", "need": fixed + MIN_CACHE_SLOTS * blob + reserve, "have": vram_avail})
            elif not total_slots and fixed + reserve > vram_avail:
                problems.append({"code": "vram", "need": fixed + reserve, "have": vram_avail})
        elif vram_need + reserve > vram_avail:
            problems.append({"code": "vram", "need": vram_need + reserve, "have": vram_avail})
    if ram_avail is not None and ram_need - lend > ram_avail - ram_keep:
        problems.append({"code": "ple_ram" if ple_ram and ram_need - lend - ple_ram <= ram_avail - ram_keep else "ram",
                         "need": ram_need - lend, "have": ram_avail, "keep": ram_keep, "share": share})
    if commit_avail is not None and commit_need - lend > commit_avail - commit_keep:
        problems.append({"code": "commit", "need": commit_need - lend, "have": commit_avail, "keep": commit_keep,
                         "share": share, "max_counted": counted_max})
    if mode != "off":                                   # the engine would stop at start without a projector it reads
        if projector is None:
            problems.append({"code": "vision", "it": "questo file non ha un proiettore visivo e nelle cartelle dei modelli non ce n'è uno adatto",
                             "en": "this model file has no vision projector and the models folders hold none that fits"})
        elif projector["problem"]:
            problems.append({"code": "vision", "it": projector["problem"]["it"], "en": projector["problem"]["en"]})
    rd = v["engine.relaxed-drafting"]
    p_relaxed = 0.5 if rd is True else float(rd or 0)
    why_not = [] if not p_relaxed else [code for code, bad in (("spec", spec < 2), ("mtp", not facts.get("has_mtp"))) if bad]
    return {
        "relaxed": {"p": p_relaxed, "effective": not why_not, "why": why_not}, "notes": notes,
        "values": v, "slot_context": ctx, "parallel": par, "side_context": side,
        "vram": {"items": [_item("dense", dense), _item("drafter", drafter), _item("kv", kv),
                           _item("vision", vision_vram), _item("buffers", buffers),
                           _item("cuda", CUDA_CONTEXT, True), _item("experts", cache)],
                 "need": vram_need, "reserve": reserve, "available": vram_avail, "free_now": vram_free,
                 "total": system.get("vram_total"), "expert_slots": slots, "expert_slots_total": total_slots},
        "ram": {"items": host, "need": ram_need, "available": ram_avail, "free_now": avail, "total": total,
                "keep": ram_keep, "keep_share": share, "elastic": lend},
        "commit": {"need": commit_need, "available": commit_avail, "free_now": None if limit is None or used is None
                   else limit - used, "limit": limit, "used": used, "keep": commit_keep, "keep_share": share,
                   "ram_part": ram_need - ple_ram, "vram_part": vram_need, "elastic": lend, "counts_page_file_max": counted_max},
        "engine_holds": {"ram": holds["ram"], "commit": holds["commit"], "vram": holds_vram},
        "unknown": [k for k, x in (("vram", vram_avail), ("ram", ram_avail), ("commit", commit_avail)) if x is None],
        "fits": not problems, "problems": problems,
        "kv_bytes_per_token": kv_token, "kv_formats": formats,
        "kv_auto": None if auto_kv is None else {"cells": auto_kv, **({"host": True} if kv_in_ram else {})},
        "kv_by_host": by_host,
        "vision_hold": {"release": released, "bytes": held if released else 0},
        "projector": None if projector is None else {k: projector[k] for k in ("value", "name", "bytes", "fix")},
        "projectors": [{k: o[k] for k in ("value", "name", "bytes", "fix", "problem")} for o in projector_options(facts)],
        "control_vectors": cvec_options(facts),
    }


def problem_text(p: dict, lang: str = "en") -> str:
    """A refusal in words, with the figures."""
    g = lambda n: f"{n / GiB:.1f}".replace(".", "," if lang == "it" else ".")   # noqa: E731
    sh = pct(p.get("share", FREE_SHARE))
    if p["code"] == "vision":
        return (f"Immagini: il motore non legge il proiettore visivo di questo file ({p['it']}) e si fermerebbe "
                "all'avvio. Metti le immagini su «off»."
                if lang == "it" else
                f"Image input: the engine does not read this file's vision projector ({p['en']}) and would stop at "
                "start. Set image input to “off”.")
    if p["code"] == "kv_format":
        taken = ", ".join(p["supported"])
        return (f"Questo modello non prende la cache KV «{p['kv']}»: il suo motore accetta {taken}."
                if lang == "it" else
                f"This model does not take the KV cache format “{p['kv']}”: its engine accepts {taken}.")
    if p["code"] == "vram":
        return (f"Non entra in VRAM: servono {g(p['need'])} GiB (riserva compresa), ne sono liberi {g(p['have'])}. "
                "Riduci il contesto, usa una cache KV più piccola (nvfp4), abbassa la riserva o spegni il drafter."
                if lang == "it" else
                f"Does not fit the VRAM: {g(p['need'])} GiB needed (reserve included), {g(p['have'])} GiB free. "
                "Lower the context, use a smaller KV cache (nvfp4), lower the reserve or turn the drafter off.")
    if p["code"] == "ple_ram":
        return (f"La tabella PLE in RAM non ci sta: servono {g(p['need'])} GiB di RAM, disponibili {g(p['have'])} "
                f"e {g(p['keep'])} devono restare liberi ({sh}). Usa PLE direct."
                if lang == "it" else
                f"The PLE table does not fit in RAM: {g(p['need'])} GiB needed, {g(p['have'])} GiB available and "
                f"{g(p['keep'])} GiB must stay free ({sh}). Use PLE direct.")
    if p["code"] == "ram":
        return (f"Manca RAM: servono {g(p['need'])} GiB, disponibili {g(p['have'])} e {g(p['keep'])} devono restare "
                f"liberi ({sh}). Chiudi altri programmi pesanti, oppure usa meno contesto o meno slot."
                if lang == "it" else
                f"Not enough RAM: {g(p['need'])} GiB needed, {g(p['have'])} GiB available and {g(p['keep'])} GiB must "
                f"stay free ({sh}). Close other heavy programs, or use less context or fewer slots.")
    voice = p.get("voice") or 0                         # the functions that load before the model are counted in the commit in use
    return (f"Manca memoria impegnabile (commit): servono {g(p['need'])} GiB, ne restano {g(p['have'])} sotto il "
            f"limite e {g(p['keep'])} devono restare liberi ({sh}). Il file di paging non deve crescere: chiudi altri "
            "programmi (la VRAM usata conta nel commit)."
            + (f" Le funzioni vocali che si caricano prima ne prendono circa {g(voice)} GiB." if voice else "")
            + (" Il limite conta già il massimo del file di paging." if p.get("max_counted") else "")
            if lang == "it" else
            f"Not enough commit: {g(p['need'])} GiB needed, {g(p['have'])} GiB left under the limit and "
            f"{g(p['keep'])} GiB must stay free ({sh}). The page file must not grow: close other programs (the VRAM "
            "in use counts toward the commit)."
            + (f" The voice functions that load first take about {g(voice)} GiB of it." if voice else "")
            + (" The limit already counts the page file's maximum." if p.get("max_counted") else ""))


def context_over(values: dict, facts: dict) -> dict | None:
    """{"asked", "longest"} when the context set by the person is longer than the longest the model's makers declare in its file; None
    otherwise, and when the file declares none. It is a probable mistake to show, never a reason to change the number or to refuse it."""
    asked, longest = values.get("engine.max-context"), facts.get("context_length")
    return {"asked": int(asked), "longest": int(longest)} if asked and longest and int(asked) > int(longest) else None


CONTEXT_STEPS = (262144, 131072, 65536, 32768, 16384, 8192, 4096)
RESERVE_MIN_MIB, RESERVE_MAX_MIB = 512, 8192
RESERVE_BASE_MIB = 512                  # the driver and the GPU's own needs, when the GPU drives no monitor
RESERVE_MONITOR_MIB = {"primary": 1536, "secondary": 384, "none": 0, None: 1024}   # by where the monitor is
RESERVE_WARN_MIB = 1024                 # below this a GPU that drives the main monitor may run short of VRAM


def reserve_proposal(system: dict, monitor: str | None = None, holds_vram: int = 0) -> tuple[int, str, str]:
    """The VRAM to leave free for the other programs: a base for the driver, and more when this GPU drives the main
    monitor (the desktop compositor and the browsers grow with it) or a secondary one; `monitor` None = not confirmed
    yet. What other programs use on the GPU now is said, not added: the expert cache (auto) sizes itself to the VRAM
    free at the load, which already leaves it to them. Rounded up to 256 MiB, 0.5 to 8 GiB. (MiB, why in English,
    why in Italian)"""
    total, free = system.get("vram_total"), system.get("vram_free")
    others = max(0, total - free - holds_vram) // MiB if total and free is not None else None
    extra = RESERVE_MONITOR_MIB.get(monitor, RESERVE_MONITOR_MIB[None])
    mib = -(-(RESERVE_BASE_MIB + extra) // 256) * 256
    mib = max(RESERVE_MIN_MIB, min(RESERVE_MAX_MIB, mib))
    g = lambda m: f"{m / 1024:.1f}"                                             # noqa: E731
    gi = lambda m: g(m).replace(".", ",")                                      # noqa: E731
    place = monitor if monitor in MONITOR_PLACES else None
    where_en = {"primary": f"+{g(extra)} GB because this GPU drives the main monitor",
                "secondary": f"+{g(extra)} GB for the secondary monitor on this GPU (turning it on takes a little VRAM)",
                "none": "nothing for monitors: this GPU drives none",
                None: f"+{g(extra)} GB until the configuration wizard confirms where the monitor is"}[place]
    where_it = {"primary": f"+{gi(extra)} GB perché questa GPU pilota il monitor principale",
                "secondary": f"+{gi(extra)} GB per il monitor secondario su questa GPU (accenderlo usa un po' di VRAM)",
                "none": "niente per i monitor: questa GPU non ne pilota",
                None: f"+{gi(extra)} GB finché la configurazione guidata non conferma dov'è il monitor"}[place]
    now_en = f" Other programs use {g(others)} GB of it now: the expert cache leaves that to them anyway." \
        if others is not None else ""
    now_it = f" Gli altri programmi ne usano ora {gi(others)} GB: la cache esperti li lascia comunque a loro." \
        if others is not None else ""
    return (mib, f"{g(mib)} GB stay free on the GPU: {g(RESERVE_BASE_MIB)} GB for the driver, {where_en}.{now_en}",
            f"{gi(mib)} GB restano liberi sulla GPU: {gi(RESERVE_BASE_MIB)} GB per il driver, {where_it}.{now_it}")


def safe(facts: dict, system: dict, holds: dict | None = None, holds_vram: int = 0, cpu: dict | None = None,
         why: dict | None = None, reserve_mib: int | None = None, monitor: str | None = None,
         keep_share: float | None = None) -> dict:
    """The safe values for this PC and this model, computed with the same rules as every plan: the user's share of
    the RAM and of the commit limit stays free (`keep_share`, else the saved one, else 15%); the VRAM reserve is
    `reserve_mib`, else the one the wizard saved, else reserve_proposal() for where the monitor is (`monitor`, else
    the wizard's answer); the KV cache is the smallest (nvfp4) and the context the longest that fits; the drafter is
    on (spec 7) when the file has one; prefill auto; the experts are resident in RAM and the PLE table
    in RAM when they fit; the CPU workers follow the cores (hardware.pool_workers). `why`, when given, is filled with
    each value's reason {key: (English, Italian)}."""
    from serve import hardware
    g = lambda n: f"{n / GiB:.1f}"                                               # noqa: E731
    gi = lambda n: g(n).replace(".", ",")                                       # noqa: E731
    reasons = {} if why is None else why
    saved = machine_settings()
    share = free_share() if keep_share is None else keep_share
    monitor = monitor if monitor is not None else saved.get("monitor")
    if reserve_mib is None and isinstance(saved.get("vram_reserve_mib"), int):
        reserve = saved["vram_reserve_mib"]
        r_en = (f"{g(reserve * MiB)} GB stay free on the GPU, as chosen in the configuration wizard.",
                f"{gi(reserve * MiB)} GB restano liberi sulla GPU, come scelto nella configurazione guidata.")
    elif reserve_mib is not None:
        reserve = int(reserve_mib)
        r_en = (f"{g(reserve * MiB)} GB stay free on the GPU, as chosen.", f"{gi(reserve * MiB)} GB restano liberi sulla GPU, come scelto.")
    else:
        reserve, *r_en = reserve_proposal(system, monitor, holds_vram)
        r_en = tuple(r_en)
    workers, w_en, w_it = hardware.pool_workers(cpu)
    mtp = bool(facts.get("has_mtp"))
    windows = spec_windows(facts)
    start_spec = 7 if mtp else windows[-1] if windows else 0           # where the measurement starts: it tries the others and keeps the fastest
    picked = pick_projector("auto", facts)
    vision = "dynamic" if picked and not picked["problem"] else "off"
    steps = [c for c in CONTEXT_STEPS if c >= min_context.minimum()]              # never a context under the least of a conversation
    kv_safe = safe_kv(facts)
    out = {"engine.max-context": steps[-1], "engine.kv": kv_safe, "engine.prefill": "auto",
           "engine.spec": start_spec, "engine.expert-cache": "auto",
           "engine.resident-experts": True, "engine.vram-elastic": True, "engine.vram-reserve-mib": reserve, "engine.ple-io": "direct",
           "engine.pool-workers": workers, "server.max-running": 1, "server.side-slot": 0,
           "server.vision": vision}
    fitted = False
    for resident in (True, False):
        for ctx in steps:
            trial = {**out, "engine.max-context": ctx, "engine.resident-experts": resident}
            if plan(trial, facts, system, holds, holds_vram, share)["fits"]:
                out, fitted = trial, True
                break
        if fitted:
            break
    if facts.get("ple_bytes"):
        with_ram = plan({**out, "engine.ple-io": "ram"}, facts, system, holds, holds_vram, share)
        if with_ram["fits"] and "ram" not in with_ram["unknown"]:
            out["engine.ple-io"] = "ram"
    ctx = out["engine.max-context"]
    kv = kv_sizes(facts, kv_safe)[0] * ctx
    reasons.update({
        "engine.max-context": (
            f"{ctx:,} tokens: the longest context that fits this PC with the rest of these values "
            f"(KV cache {g(kv)} GiB in {kv_safe})." if ctx < CONTEXT_STEPS[0] else
            f"The model's full context; with {kv_safe} its KV cache is {g(kv)} GiB.",
            f"{ctx:,} token: il contesto più lungo che ci sta su questo PC con gli altri valori (cache KV "
            f"{gi(kv)} GiB in {kv_safe}).".replace(",", ".", 1) if ctx < CONTEXT_STEPS[0] else
            f"Il contesto intero del modello; con {kv_safe} la cache KV è di {gi(kv)} GiB."),
    })
    if not fitted:
        reasons["engine.max-context"] = (
            f"{ctx:,} tokens, the shortest offered: with what is free now no context fits; close other programs "
            "(the plan says what is missing).",
            f"{ctx:,} token, il più corto: con quello che è libero ora non ci sta nessun contesto; chiudi altri "
            "programmi (la previsione dice cosa manca).".replace(",", ".", 1))
    reasons.update({
        "engine.kv": (f"{kv_safe}: the smallest KV cache, more VRAM left for experts.",
                      f"{kv_safe}: la cache KV più piccola, più VRAM per gli esperti."),
        "engine.prefill": ("auto: the prompt is read in large chunks that borrow expert-cache slots.",
                           "auto: il prompt si legge a blocchi grandi che prendono in prestito posti della cache esperti."),
        "engine.spec": ((f"{start_spec}: the drafter proposes up to {start_spec - 1} tokens per step; the measurement tries {', '.join(map(str, windows))} and keeps the fastest." if windows else
                         "0: this model file has no drafter."),
                        (f"{start_spec}: il drafter propone fino a {start_spec - 1} token per passo; la misura prova {', '.join(map(str, windows))} e tiene il più veloce." if windows else
                         "0: questo file non ha il drafter.")),
        "engine.expert-cache": ("auto: every MiB of VRAM left after the reserve holds experts.",
                                "auto: tutta la VRAM che resta oltre la riserva contiene esperti."),
        "engine.resident-experts": (
            ("on: the experts outside the GPU cache are copied to RAM once, not read from disk."
             if out["engine.resident-experts"] else
             f"off: a resident copy of the experts would not leave {pct(share)} of the RAM and of the commit free; they are "
             "read from the file."),
            ("attivo: gli esperti fuori dalla cache GPU sono copiati in RAM una volta, non letti dal disco."
             if out["engine.resident-experts"] else
             f"spento: una copia residente degli esperti non lascerebbe liberi il {pct(share)} della RAM e del commit; si "
             "leggono dal file.")),
        "engine.vram-reserve-mib": r_en,
        "engine.ple-io": ((f"ram: the PLE table fits in RAM with {pct(share)} of RAM and of the commit free." if
                           out["engine.ple-io"] == "ram" else
                           f"direct: rows are read from disk (the table in RAM would not leave {pct(share)} free)." if
                           facts.get("ple_bytes") else "direct: this model has no PLE table."),
                          (f"ram: la tabella PLE ci sta in RAM lasciando liberi il {pct(share)} della RAM e del commit." if
                           out["engine.ple-io"] == "ram" else
                           f"direct: le righe si leggono dal disco (in RAM non resterebbe libero il {pct(share)})." if
                           facts.get("ple_bytes") else "direct: questo modello non ha la tabella PLE.")),
        "engine.pool-workers": (w_en, w_it),
        "server.max-running": ("1: one request at a time gets the whole context and the full speed.",
                            "1: una richiesta alla volta ha tutto il contesto e tutta la velocità."),
        "server.side-slot": ("0: the safe values keep the technical session off; it takes one more slot and a little more memory.",
                             "0: i valori sicuri tengono spenta la sessione tecnica; richiede uno slot in più e un po' più di memoria."),
        "server.vision": (("dynamic: images are read inside the engine, no VRAM kept for them." if vision == "dynamic"
                           else f"off: the engine does not read this file's vision projector "
                                f"({picked['problem']['en']})." if picked and picked["problem"]
                           else "off: this model file has no vision projector, and the models folders hold none that fits."),
                          ("dynamic: le immagini si leggono dentro il motore, nessuna VRAM fissa." if vision == "dynamic"
                           else f"off: il motore non legge il proiettore visivo di questo file "
                                f"({picked['problem']['it']})." if picked and picked["problem"]
                           else "off: questo file non ha il proiettore visivo e nelle cartelle dei modelli non ce n'è uno adatto.")),
    })
    return out


def experts_warning(the_plan: dict, calibration: dict | None = None) -> list[dict]:
    """The experts do not all sit in VRAM: the share that does, what holding them all would take, and the speed the estimate gives
    then. Empty when they all do, when the model has none, or when not even a minimum cache fits (a problem says so already)."""
    vr = the_plan["vram"]
    slots, total = vr["expert_slots"], vr["expert_slots_total"]
    if not total or slots <= 0 or slots >= total:
        return []
    held = next((i["bytes"] for i in vr["items"] if i["key"] == "experts"), 0)
    every = held * total // slots
    sp = predict_speed(the_plan, calibration)
    now = sp["decode"]
    full = predict_speed({**the_plan, "vram": {**vr, "expert_slots": total}}, calibration)["decode"] if sp["source"]["kind"] == "calibration" else now   # no figure from another model's seed
    share = slots / total
    g = lambda n: f"{n / GiB:.1f}"                                                        # noqa: E731
    d = lambda n: f"{n:.0f}"                                                              # noqa: E731
    speed_en = f" From this model's measurement on this PC the Loader estimates {d(now)} tok/s; with all of them in VRAM, about {d(full)}." if full > now * 1.05 else ""
    speed_it = f" Dalla misura di questo modello su questo PC il Loader stima {d(now)} tok/s; con tutti in VRAM, circa {d(full)}." if full > now * 1.05 else ""
    return [{"code": "experts_short", "share": round(share, 4), "slots": slots, "total": total, "held": held, "all": every,
             "more": every - held, "decode": now, "decode_all": full,
             "text": f"Only {share * 100:.0f}% of the experts fit in VRAM ({g(held)} of {g(every)} GiB): the others are computed by the CPU "
                     f"from RAM, which slows decoding.{speed_en} Holding them all takes {g(every - held)} GiB more of VRAM, or a pack whose "
                     f"experts total at most {g(held)} GiB.",
             "text_it": f"Solo il {share * 100:.0f}% degli esperti entra in VRAM ({g(held).replace('.', ',')} di {g(every).replace('.', ',')} GiB): "
                        f"gli altri li calcola la CPU dalla RAM, e la generazione rallenta.{speed_it} Per tenerli tutti servono "
                        f"{g(every - held).replace('.', ',')} GiB di VRAM in più, oppure un pacco con esperti per al massimo "
                        f"{g(held).replace('.', ',')} GiB."}]


def reserve_warnings(values: dict, gpu: dict | None, monitor: str | None = ...) -> list[dict]:
    """A VRAM reserve under 1 GiB on a GPU that drives the main monitor (the wizard's answer, else NVML's display
    flag while it is unconfirmed): the desktop and the driver may run short; the other programs on it are named."""
    v = effective(values)
    if v["engine.expert-cache"] not in ("auto", 0, "0", None):
        return []
    if monitor is ...:
        monitor = machine_settings().get("monitor")
    drives = monitor == "primary" or (monitor is None and (gpu or {}).get("display_active") is True)
    reserve = int(v["engine.vram-reserve-mib"])
    if not drives or reserve >= RESERVE_WARN_MIB:
        return []
    others = [p for p in (gpu or {}).get("processes") or []
              if (p.get("name") or "").lower() not in ("basalt.exe", "basalt", "python.exe", "python")]
    names = ", ".join(sorted({p.get("name") or str(p.get("pid")) for p in others}))
    g = lambda n: f"{n / 1024:.1f}"                                              # noqa: E731
    want = RESERVE_WARN_MIB
    return [{"code": "reserve_low", "reserve_mib": reserve, "want_mib": want, "processes": others,
             "text": f"Only {g(reserve)} GB of VRAM stay free on the GPU that drives the main monitor: the desktop and "
                     f"the driver need about {g(want)} GB" + (f" (other programs on the GPU: {names})" if others else "")
                     + ". Raise it to avoid stutters or an engine that cannot allocate.",
             "text_it": f"Restano liberi solo {g(reserve).replace('.', ',')} GB di VRAM sulla GPU che pilota il monitor "
                        f"principale: desktop e driver ne vogliono circa {g(want).replace('.', ',')}"
                        + (f" (altri programmi sulla GPU: {names})" if others else "")
                        + ". Alzala per evitare scatti o un motore che non riesce ad allocare."}]


# ------------------------------------------------------------------------------------------------ speed
SPEED_KEYS = ("engine.kv", "engine.max-context", "engine.prefill", "engine.spec",
              "engine.expert-cache", "engine.resident-experts", "engine.vram-reserve-mib", "engine.ple-io",
              "engine.pool-workers", "server.max-running", "server.vision")


# settings that change speed but are left out of the fingerprint at their default, so a calibration made before they
# existed still matches
SPEED_KEYS_NON_DEFAULT = ("engine.kv-resident", "engine.resident-budget-gib", "engine.mmap-experts", "engine.adapt-swaps",
                          "engine.prefill-cpu-share", "engine.vram-elastic")


def fingerprint(values: dict) -> str:
    v = effective(values)
    key = {k: v.get(k) for k in SPEED_KEYS}
    key.update({k: v.get(k) for k in SPEED_KEYS_NON_DEFAULT if v.get(k) != ENGINE_DEFAULTS[k]})
    return hashlib.sha256(json.dumps(key, sort_keys=True).encode()).hexdigest()[:16]


def spec_windows(facts: dict) -> tuple:
    """The maximum verify windows the measurement tries for this model, from its drafter: an MTP drafter proposes a few tokens
    a step, a DFlash 2 drafter a block of up to 16. Empty when the file holds neither."""
    if facts.get("has_mtp"):
        return MTP_WINDOWS
    return DFLASH2_WINDOWS if facts.get("has_dflash2") else ()


def _drafts(spec: int) -> int:
    """Tokens the drafter proposes per verify step (a window of 0 or 1 is no speculation)."""
    return max(0, int(spec) - 1) if int(spec) >= 2 else 0


def spec_factor(spec: int, accept: float) -> float:
    """Tokens per unit of time against plain decoding: E(accepted + 1) / step cost, with each draft accepted with
    probability `accept` while the ones before it were (geometric), and a step costing 1 + SPEC_COST per draft."""
    d = _drafts(spec)
    if d == 0:
        return 1.0
    a = min(0.99, max(0.01, accept))
    return (1 - a ** (d + 1)) / (1 - a) / (1 + SPEC_COST * d)


def accept_for(ratio: float, spec: int) -> float:
    """The per-draft acceptance that gives the measured speedup `ratio` at window `spec` (bisection)."""
    lo, hi = 0.01, 0.99
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if spec_factor(spec, mid) < ratio else (lo, mid)
    return (lo + hi) / 2


def hit_rate(cache_share: float, ref_share: float, ref_hit: float) -> float:
    """The expert-cache hit rate for a cache holding `cache_share` of the experts: h = share^alpha, alpha fitted to
    the reference point. Routing is skewed, so a small cache already catches most lookups."""
    if cache_share <= 0:
        return 0.0
    if cache_share >= 1:
        return 1.0
    ref_share = min(0.999, max(0.001, ref_share))
    alpha = math.log(max(1e-6, min(0.999999, ref_hit))) / math.log(ref_share)
    return cache_share ** alpha


def prefill_gain(chunk: int) -> float:
    return chunk / (chunk + PREFILL_HALF)


def predict_speed(the_plan: dict, calibration: dict | None = None) -> dict:
    """Predicted tok/s for a plan. The model, all from one reference point (a calibration of this model, else SEED):

      decode   = base(ref) x (1 + MISS_COST (1 - h_ref)) / (1 + MISS_COST (1 - h)) x spec_factor(spec, a) / spec_factor(spec_ref, a)
      h        = expert-cache hit rate from the share of the experts the plan's cache holds (hit_rate())
      a        = the drafts' acceptance, measured (calibration) or fitted to the seed's spec 0 / spec 7 speeds
      reasoning: the same decode rate; the visible share of the tokens is the calibration's (unknown before)
      prefill  = prefill(ref) x prefill_gain(chunk) / prefill_gain(chunk_ref)

    Parallel slots share the GPU: the figures are for one request alone."""
    v = the_plan["values"]
    share = the_plan["vram"]["expert_slots"] / max(1, the_plan["vram"]["expert_slots_total"])
    c = calibration or {}
    ref = c if c.get("decode_off") else None
    if ref:
        ref_hit = ref.get("hit_rate") or SEED["hit_rate"]
        ref_share = ref.get("cache_share") or SEED["cache_share"]
        ref_spec = int(ref.get("spec") or 0)
        accept = ref.get("accept") or accept_for(SEED["decode_spec7"] / SEED["decode_spec0"], 7)
        base = ref["decode_off"] / spec_factor(ref_spec, accept)
        pre_ref, chunk_ref = ref.get("prefill") or SEED["prefill"], ref.get("prefill_chunk") or SEED["prefill_chunk"]
        source = {"kind": "calibration", "at": ref.get("at"), "exact": ref.get("fingerprint") == fingerprint(v)}
    else:
        ref_hit, ref_share = SEED["hit_rate"], SEED["cache_share"]
        accept = accept_for(SEED["decode_spec7"] / SEED["decode_spec0"], 7)
        base = SEED["decode_spec0"]
        pre_ref, chunk_ref = SEED["prefill"], SEED["prefill_chunk"]
        source = {"kind": "seed", "at": None, "exact": False, "note": SEED["note"]}
    h = hit_rate(share, ref_share, ref_hit)
    miss = (1 + MISS_COST * (1 - ref_hit)) / (1 + MISS_COST * (1 - h))
    spec = int(v["engine.spec"] or 0)
    decode = base * miss * spec_factor(spec, accept)
    if ref and source["exact"]:
        decode = ref["decode_off"]                     # measured with these very settings
    chunk = prefill_chunk(v)
    prefill = pre_ref * prefill_gain(chunk) / prefill_gain(chunk_ref)
    if ref and source["exact"] and ref.get("prefill"):
        prefill = ref["prefill"]
    vis = c.get("visible_share") if ref else None
    on_total = (ref.get("decode_on") / ref["decode_off"] * decode) if ref and ref.get("decode_on") else decode
    return {"decode": round(decode, 1), "decode_reasoning": round(on_total, 1),
            "decode_reasoning_visible": round(on_total * vis, 1) if vis else None, "visible_share": vis,
            "prefill": round(prefill, 0), "prefill_chunk": chunk, "hit_rate": round(h, 4), "accept": round(accept, 3),
            "spec": spec, "source": source}


# ------------------------------------------------------------------------------------------------ calibration file
def calibration_path(facts: dict) -> Path:
    from serve import userdata
    return userdata.calibration_file(facts.get("meta_hash") or "mock")


def read_calibrations(facts: dict) -> dict:
    try:
        data = json.loads(calibration_path(facts).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) and isinstance(data.get("runs"), dict) else {"runs": {}}
    except (OSError, ValueError):
        return {"runs": {}}


def best_calibration(facts: dict, values: dict) -> dict | None:
    """The calibration of exactly these settings, else this model's newest one, else None."""
    runs = read_calibrations(facts)["runs"]
    fp = fingerprint(values)
    if fp in runs:
        return runs[fp]
    return max(runs.values(), key=lambda r: r.get("at") or "", default=None)


def save_calibration(facts: dict, record: dict) -> Path:
    path = calibration_path(facts)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = read_calibrations(facts)
    data["model"] = facts.get("name")
    data["runs"][record["fingerprint"]] = record
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix="calibration.", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, path)
    return path


_memory_cache: dict = {}


def memory_correction(facts: dict) -> dict:
    """What the last real load of this model took above its plan: {"ram", "commit"} in bytes (zeros before one, and
    for the demo sizes)."""
    if not facts.get("meta_hash"):
        return {"ram": 0, "commit": 0}
    p = calibration_path(facts)
    try:
        st = p.stat()
    except OSError:
        return {"ram": 0, "commit": 0}
    key = (str(p), st.st_mtime_ns, st.st_size)
    if _memory_cache.get(str(p), (None,))[0] != key:
        m = read_calibrations(facts).get("memory") or {}
        if int(m.get("plan_version") or 1) < MEMORY_PLAN_VERSION:     # measured against a plan that counted less
            m = {}
        _memory_cache[str(p)] = (key, {"ram": max(0, int(m.get("ram_extra") or 0)),
                                       "commit": max(0, int(m.get("commit_extra") or 0))})
    return dict(_memory_cache[str(p)][1])


def record_load_memory(facts: dict, values: dict, before: dict, after: dict) -> dict | None:
    """After a real load: the RAM and commit the load took (the system's readings before and after it) against the
    plan of the same values, kept with the model's calibrations; later plans add what was above (plan()). None when
    the readings are missing or the load took nothing measurable."""
    if not facts.get("meta_hash"):                      # the demo sizes: no model file to keep it with
        return None
    try:
        ram_real = int(before["ram_available"]) - int(after["ram_available"])
        commit_real = int(after["commit_used"]) - int(before["commit_used"])
    except (KeyError, TypeError, ValueError):
        return None
    if ram_real <= 0 and commit_real <= 0:
        return None
    p = plan(values, facts, before, correction={"ram": 0, "commit": 0})
    record = {"at": now_iso(), "plan_version": MEMORY_PLAN_VERSION, "fingerprint": fingerprint(values),
              "ram_real": ram_real, "ram_planned": p["ram"]["need"],
              "commit_real": commit_real, "commit_planned": p["commit"]["need"],
              "ram_extra": max(0, ram_real - p["ram"]["need"]), "commit_extra": max(0, commit_real - p["commit"]["need"])}
    path = calibration_path(facts)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = read_calibrations(facts)
    data["model"] = facts.get("name")
    data["memory"] = record
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix="calibration.", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, path)
    return record


def now_iso() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


# ------------------------------------------------------------------------------------------------ the wizard
def shrink(values: dict) -> dict | None:
    """Smaller values after a load that took more memory than planned: the next shorter context, then the experts
    no longer resident; None when there is nothing left to give."""
    v = dict(values)
    ctx = int(effective(v)["engine.max-context"])
    shorter = [c for c in CONTEXT_STEPS if c < ctx]
    if shorter:
        v["engine.max-context"] = shorter[0]
        return v
    if effective(v)["engine.resident-experts"]:
        v["engine.resident-experts"] = False
        return v
    return None


def wizard_hardware(gpu_index: int = 0) -> dict:
    """Step 1: what this PC has - RAM, commit and page file, the processor, the NVIDIA GPU, the video adapters and
    which one shows the main monitor (detected; the user confirms it)."""
    from serve import engines, hardware
    system = system_now(gpu_index)
    g = hardware.gpu(gpu_index)
    adapters = hardware.displays()
    limit, used = commit_limit_of(system)[0], system.get("commit_used")
    share_used = used / limit if limit and used is not None else None
    return {"system": system, "cpu": hardware.cpu(), "gpu": g, "displays": adapters,
            "monitor": hardware.monitor_on(g, adapters), "page_file": hardware.page_file(),
            "gpu_warning": {"it": engines.gpu_warning(g, "it"), "en": engines.gpu_warning(g, "en")},
            "commit_share_used": share_used,
            "can_measure": share_used is not None and share_used < MEASURE_COMMIT_MAX,
            "measure_commit_max": MEASURE_COMMIT_MAX, "saved": machine_settings(),
            "free_share": {"default": FREE_SHARE, "min": FREE_SHARE_MIN, "max": FREE_SHARE_MAX,
                           "floor_bytes": FREE_FLOOR}}


def check_monitor(value) -> str:
    if value not in MONITOR_PLACES:
        raise ValueError(f"monitor: one of {', '.join(MONITOR_PLACES)}, not {value!r}")
    return value


def wizard_proposal(hw: dict, facts: dict, answers: dict | None = None, holds: dict | None = None,
                    holds_vram: int = 0) -> dict:
    """Steps 2 to 4: the answers (monitor, free_share, vram_reserve_mib; each proposed when absent) and the values
    computed from them with safe(), with their plan and predicted speed. ValueError for a bad answer."""
    a = dict(answers or {})
    detected = (hw.get("monitor") or {}).get("where")
    monitor = check_monitor(a["monitor"]) if a.get("monitor") is not None else \
        hw.get("saved", {}).get("monitor") or (detected if detected in MONITOR_PLACES else None)
    share = check_free_share(a["free_share"]) if a.get("free_share") is not None else free_share()
    proposal = reserve_proposal(hw["system"], monitor, holds_vram)
    reserve = proposal[0]
    if a.get("vram_reserve_mib") is not None:
        from serve import settings
        r = a["vram_reserve_mib"]
        if isinstance(r, bool) or not isinstance(r, (int, float)) or not settings.VRAM_RESERVE_MIN_MIB <= r <= 1 << 20:
            raise ValueError(f"vram_reserve_mib: a whole number of MiB from {settings.VRAM_RESERVE_MIN_MIB}, not {r!r}")
        reserve = int(r)
    why = {}
    values = safe(facts, hw["system"], holds, holds_vram, cpu=hw.get("cpu"), why=why, reserve_mib=reserve,
                  monitor=monitor, keep_share=share)
    values = {k: v for k, v in values.items() if v is not None}
    p = plan(values, facts, hw["system"], holds, holds_vram, share)
    speed = predict_speed(p, best_calibration(facts, values))
    return {"monitor": monitor, "detected": detected, "free_share": share, "vram_reserve_mib": reserve,
            "reserve_proposal": {"mib": proposal[0], "en": proposal[1], "it": proposal[2]},
            "values": values, "why": {k: {"en": en, "it": it} for k, (en, it) in why.items()},
            "fits": p["fits"], "problems": [{**x, "text": problem_text(x, "en"), "text_it": problem_text(x, "it")}
                                            for x in p["problems"]],
            "need": {"vram": p["vram"]["need"] + p["vram"]["reserve"], "ram": p["ram"]["need"],
                     "commit": p["commit"]["need"]},
            "have": {"vram": p["vram"]["available"], "ram": p["ram"]["available"], "commit": p["commit"]["available"]},
            "keep": {"ram": p["ram"]["keep"], "commit": p["commit"]["keep"]},
            "expert_slots": [p["vram"]["expert_slots"], p["vram"]["expert_slots_total"]],
            "speed": speed, "sampling": facts.get("sampling") or {}, "model": facts.get("name")}


INFERENCE_FROM_SAMPLING = ("temperature", "top_p", "top_k", "min_p", "repetition_penalty", "presence_penalty",
                           "frequency_penalty", "penalty_last_n")


def wizard_save(model: str | None, values: dict, free_share_value: float, reserve_mib: int, monitor: str | None,
                sampling: dict | None = None, measured: dict | None = None, port: int | None = None) -> dict:
    """Step 6: this PC's answers in machine.json, the load profile "Machine Default" (with the model) made the
    default, and the inference preset "Machine Default" with the model's own sampling values."""
    from serve import profiles
    share = check_free_share(free_share_value)
    mon = check_monitor(monitor) if monitor is not None else None
    load_values = {k: v for k, v in values.items() if k in profiles.LOAD_FIELDS and v is not None}
    load_values["engine.vram-reserve-mib"] = int(reserve_mib)
    if port:
        load_values["server.port"] = int(port)
    profiles.change({"action": "save", "kind": "load", "name": profiles.MACHINE_NAME, "values": load_values,
                     "model": model})
    preset = {k: (sampling or {})[k] for k in INFERENCE_FROM_SAMPLING if (sampling or {}).get(k) is not None}
    profiles.change({"action": "save", "kind": "inference", "name": profiles.MACHINE_NAME, "settings": preset})
    profiles.change({"action": "default", "kind": "load", "name": profiles.MACHINE_NAME})
    saved = save_machine_settings({"free_share": share, "vram_reserve_mib": int(reserve_mib), "monitor": mon,
                                   "pending_measure": None,
                                   "wizard": {"at": now_iso(), "model": model, "values": load_values,
                                              "measured": measured or None}})
    return {"profile": profiles.MACHINE_NAME, "values": load_values, "preset": preset, "machine": saved}


def wizard_cli(argv) -> int:
    """python -m serve.loader wizard [--model FILE.basalt] [--monitor primary|secondary|none] [--free-share 0.15]
    [--vram-libera GB] [--save] [--json]: steps 1 to 4 without questions (the detected and proposed answers unless
    given), and with --save step 6. The measurement needs a server: the Loader's wizard does it."""
    import argparse
    ap = argparse.ArgumentParser(prog="python -m serve.loader wizard")
    ap.add_argument("--model", help="the .basalt file (default: the default profile's model, else the demo sizes)")
    ap.add_argument("--monitor", choices=MONITOR_PLACES, help="where the main monitor is, as confirmed by the user")
    ap.add_argument("--free-share", type=float, help="the share of RAM and commit left to other programs (0.15)")
    ap.add_argument("--vram-libera", type=float, help="GB of VRAM left to other programs (default: the proposal)")
    ap.add_argument("--port", type=int, help="the port the Machine Default profile keeps")
    ap.add_argument("--gpu", type=int, default=0)
    ap.add_argument("--save", action="store_true", help="save Machine Default (load profile and inference preset)")
    ap.add_argument("--json", action="store_true", help="one JSON object instead of lines")
    a = ap.parse_args(argv)
    from serve import models
    model = a.model or models.profile_model()
    try:
        model = models.check_basalt(model) if model else None
        facts = models.facts_for(model) if model else dict(DEMO_FACTS)
        hw = wizard_hardware(a.gpu)
        answers = {"monitor": a.monitor, "free_share": a.free_share,
                   "vram_reserve_mib": None if a.vram_libera is None else int(round(a.vram_libera * 1024))}
        prop = wizard_proposal(hw, facts, answers)
    except (OSError, ValueError, KeyError) as e:
        from serve import lang
        print(f"{lang.t('configurazione guidata', 'configuration wizard')}: {e}", file=sys.stderr)
        return 2
    saved = None
    if a.save:
        saved = wizard_save(model, prop["values"], prop["free_share"], prop["vram_reserve_mib"], prop["monitor"],
                            prop["sampling"], port=a.port)
    if a.json:
        print(json.dumps({"hardware": hw, "proposal": prop, "saved": saved}, ensure_ascii=False, default=str))
        return 0 if prop["fits"] else 3
    from serve import lang
    L, tr = lang.lang(), lang.t
    dec = "," if L == "it" else "."
    g = lambda n: "—" if n is None else f"{n / GiB:.1f}".replace(".", dec)      # noqa: E731
    s, m = hw["system"], hw["monitor"]
    pf = tr("gestito da Windows (può crescere)", "managed by Windows (it may grow)") if hw["page_file"].get("automatic") \
        else tr("fisso", "fixed")
    print(f"  RAM {g(s.get('ram_total'))} GiB, commit {g(s.get('commit_used'))} {tr('di', 'of')} "
          f"{g(s.get('commit_limit'))} GiB, {tr('file di paging', 'page file')} {pf}")
    c = hw["cpu"]
    print(f"  CPU: {c.get('physical')} core" + (f" ({c['p_cores']} P + {c['e_cores']} E)" if c.get("hybrid") else ""))
    print(f"  GPU: {hw['gpu'].get('name') or tr('nessuna GPU NVIDIA leggibile', 'no NVIDIA GPU could be read')}, "
          f"VRAM {g(s.get('vram_total'))} GiB")
    for d in hw["displays"] or []:
        outputs = f", {d['outputs']} {tr('uscite attive', 'outputs on the desktop')}" if d["outputs"] else ""
        main_mon = f" — {tr('monitor principale', 'main monitor')}" if d["primary"] else ""
        print(f"  {tr('scheda video', 'video adapter')}: {d['name']}{main_mon}{outputs}")
    print(f"  {tr('monitor rispetto alla GPU: rilevato', 'monitor against the GPU: detected')} «{m['where']}», "
          f"{tr('usato', 'used')} «{prop['monitor'] or tr('non confermato', 'not confirmed')}»")
    print(f"  {tr('da lasciare liberi', 'left free')}: {pct(prop['free_share'])} {tr('di RAM e commit', 'of RAM and commit')}; "
          f"VRAM {prop['vram_reserve_mib'] / 1024:.1f} GB".replace(".", dec))
    print(f"  {tr('modello', 'model')}: {prop['model']}; {tr('campionamento', 'sampling')}: {json.dumps(prop['sampling'])}")
    for k, v in prop["values"].items():
        print(f"    {k} = {v}")
    sp = prop["speed"]
    print(f"  {tr('previsione', 'prediction')}: {tr('entra', 'fits') if prop['fits'] else tr('NON entra', 'does NOT fit')}; "
          f"{sp['decode']:.0f} tok/s {tr('in risposta', 'answering')}, {sp['prefill']:.0f} tok/s {tr('in lettura', 'reading')}")
    for x in prop["problems"]:
        print("  " + (x["text_it"] if L == "it" else x["text"]))
    if saved:
        print(f"  {tr('salvato: profilo e preset', 'saved: the load profile and the preset')} «{saved['profile']}» "
              f"({tr('profilo predefinito', 'the default profile')})")
    return 0 if prop["fits"] else 3


def main(argv=None) -> int:
    """python -m serve.loader check --config FILE: the plan of the config file's settings against what is free now,
    in lines of the user's language (serve/lang.py) and a last JSON line; exit 0 when it fits, 3 when it does not, 4 when the GPU cannot run the
    engine (not Blackwell), 2 for a bad file.
    python -m serve.loader wizard [...]: the configuration wizard without questions (wizard_cli)."""
    import argparse
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv[:1] == ["wizard"]:
        return wizard_cli(argv[1:])
    from serve import settings
    ap = argparse.ArgumentParser(prog="python -m serve.loader")
    ap.add_argument("cmd", choices=["check"])
    ap.add_argument("--config", required=True)
    ap.add_argument("--gpu", type=int, default=0)
    a = ap.parse_args(argv)
    from serve import lang
    L, tr = lang.lang(), lang.t
    try:
        raw = settings.read_file(a.config)
        values = settings.values_of(raw, settings.LOADER_FIELDS)
        model = values.get("server.model")
        if model and not os.path.isabs(model):
            model = str(Path(a.config).resolve().parent / model)
        facts = model_facts(model)
    except (OSError, ValueError, KeyError) as e:
        print(f"{tr('configurazione non leggibile', 'the config file cannot be read')}: {e}", file=sys.stderr)
        return 2
    values = {k: v for k, v in values.items() if k != "server.model"}
    p = plan(values, facts, system_now(a.gpu))
    s = predict_speed(p)
    dec, th = ("," if L == "it" else "."), ("." if L == "it" else ",")
    g = lambda n: "—" if n is None else f"{n / GiB:.1f}".replace(".", dec)   # noqa: E731
    dots = lambda n: f"{n:,}".replace(",", th)                                 # noqa: E731
    v, r, c = p["vram"], p["ram"], p["commit"]
    from serve import hardware
    gpu = hardware.gpu(a.gpu)
    if gpu.get("name"):
        cc = ".".join(str(x) for x in gpu["cc"]) if gpu.get("cc") else "?"
        print(f"  GPU:    {gpu['name']} (compute capability {cc})")
    cache = next((i["bytes"] for i in v["items"] if i["key"] == "experts"), 0)
    share = v["expert_slots"] / max(1, v["expert_slots_total"]) * 100
    print(tr(f"  VRAM:   servono {g(v['need'] + v['reserve'])} GiB (riserva compresa), liberi {g(v['available'])} GiB; "
             f"{g(v['reserve'])} GiB lasciati liberi, {g(cache)} GiB per gli esperti: {dots(v['expert_slots'])} di "
             f"{dots(v['expert_slots_total'])} esperti in VRAM ({share:.0f}%)",
             f"  VRAM:   {g(v['need'] + v['reserve'])} GiB needed (reserve included), {g(v['available'])} GiB free; "
             f"{g(v['reserve'])} GiB left free, {g(cache)} GiB for experts: {dots(v['expert_slots'])} of "
             f"{dots(v['expert_slots_total'])} experts in VRAM ({share:.0f}%)"))
    print(tr(f"  RAM:    servono {g(r['need'])} GiB, disponibili {g(r['available'])} GiB, {g(r['keep'])} restano liberi "
             f"({pct(r['keep_share'])})",
             f"  RAM:    {g(r['need'])} GiB needed, {g(r['available'])} GiB available, {g(r['keep'])} stay free "
             f"({pct(r['keep_share'])})"))
    print(tr(f"  commit: servono {g(c['need'])} GiB (RAM {g(c['ram_part'])} + VRAM {g(c['vram_part'])}), liberi "
             f"{g(c['available'])} GiB, {g(c['keep'])} restano liberi ({pct(c['keep_share'])})",
             f"  commit: {g(c['need'])} GiB needed (RAM {g(c['ram_part'])} + VRAM {g(c['vram_part'])}), "
             f"{g(c['available'])} GiB free, {g(c['keep'])} stay free ({pct(c['keep_share'])})"))
    hit = f"{s['hit_rate'] * 100:.1f}".replace(".", dec)
    src = tr("calibrata", "calibrated") if s["source"]["kind"] == "calibration" else tr("stima iniziale", "initial estimate")
    print(tr(f"  velocità stimata: {s['decode']:.0f} tok/s in risposta, {s['prefill']:.0f} tok/s in lettura, {hit}% colpi "
             f"nella cache esperti ({src})",
             f"  predicted speed: {s['decode']:.0f} tok/s answering, {s['prefill']:.0f} tok/s reading the prompt, {hit}% "
             f"expert-cache hits ({src})"))
    for x in reserve_warnings(values, gpu):
        print(tr("  Attenzione: ", "  Warning: ") + (x["text_it"] if L == "it" else x["text"]))
    for x in p["problems"]:
        print("  " + problem_text(x, L))
    warn = hardware.gpu_warning(gpu, L)
    unsupported = gpu.get("blackwell") is False
    if warn:
        print((tr("  GPU NON SUPPORTATA: ", "  UNSUPPORTED GPU: ") if unsupported else tr("  Attenzione: ", "  Warning: ")) + warn)
    print(json.dumps({"fits": p["fits"], "problems": [x["code"] for x in p["problems"]],
                      "port": p["values"].get("server.port"), "gpu_supported": not unsupported,
                      "expert_slots": v["expert_slots"], "expert_slots_total": v["expert_slots_total"],
                      "decode": s["decode"], "prefill": s["prefill"], "hit_rate": s["hit_rate"],
                      "commit_need": c["need"], "reserve_mib": int(v["reserve"] // MiB)}))
    if unsupported:
        return 4
    return 0 if p["fits"] else 3


if __name__ == "__main__":
    raise SystemExit(main())
