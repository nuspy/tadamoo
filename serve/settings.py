"""The settings page's view of the --config file: the main fields, checked as the server and engine check them, written
back with every other key kept. Changes take effect when the server is started again."""
from __future__ import annotations

import ipaddress
import json
import math
import os
import tempfile
import threading
from pathlib import Path

from serve.origin_guard import check_hostname
from serve.config import RUNNING_MAX, REMOVED_ENGINE_KEYS, REMOVED_SERVER_KEYS, SIDE_SLOT_DEFAULT, SIDE_SLOT_MIN, build_parser, single_settings, read_config, ENTRY_OPTIONS, MODEL_OPTIONS
from serve.engine.vision import VISION_MODES, vision_mode

KV_MODES = ("fp16", "fp8", "int8", "nvfp4", "k8v5", "k8v4", "f32")      # the engine's --kv; each model takes its own of these
KV_ENGINE_ONLY = ("fp8", "f32")                                         # the formats whose sizes only the engine knows, model by model
KV_HOST = "host"                       # kv-resident's word for the models that keep the KV cells in RAM mapped into the GPU
RENAMED_KV = {"q4_0": "nvfp4", "q4": "nvfp4"}                          # q4_0 left the engine; nvfp4 takes the same bytes per token
SPEC_MAX = 16                                        # the longest verify window of any drafter (a DFlash 2 block); an MTP model's engine stops at 8 (kVerifyMaxT)
CONTEXT_MAX = 2147483647 - 8                         # the engine keeps positions below 2^31
VRAM_RESERVE_MIN_MIB = 256                         # the engine refuses a smaller reserve
DRAFTERS = ("mtp", "dflash2", "dmtp")               # --drafter: the MTP alone, the block drafter alone, the MTP's first token with a block behind it
PREFILL_CEILINGS = (8192, 16384, 32768)              # --prefill auto:N
BODY_MAX = 64 << 10
_write_lock = threading.Lock()                       # one save at a time

# (section, key): the fields the page edits; `model` is shown, never written
FIELDS = (("server", "port"), ("server", "max-running"), ("server", "vision"),
          ("engine", "max-context"), ("engine", "kv"), ("engine", "spec"),
          ("engine", "expert-cache"), ("engine", "prefill"))
READ_ONLY = (("server", "model"),)
# the Loader's fields: the settings page's engine fields and the memory and slot switches
LOADER_FIELDS = (("server", "port"), ("server", "max-running"), ("server", "side-slot"), ("server", "vision"),
                 ("server", "vision-projector"), ("server", "vision-hold"), ("server", "media-cache"),
                 ("engine", "max-context"), ("engine", "kv"), ("engine", "prefill"), ("engine", "spec"), ("engine", "drafter"),
                 ("engine", "relaxed-drafting"), ("engine", "expert-cache"), ("engine", "resident-experts"),
                 ("engine", "vram-reserve-mib"), ("engine", "ple-io"), ("engine", "pool-workers"),
                 # memory and cache
                 ("engine", "kv-resident"), ("engine", "resident-budget-gib"), ("engine", "mmap-experts"),
                 ("engine", "adapt-swaps"), ("engine", "prefill-cpu-share"), ("engine", "vram-elastic"),
                 ("engine", "keep-vram-commit"), ("engine", "expert-profile-save"),
                 ("engine", "expert-profile-save-every"),
                 # the conversation cache in RAM
                 ("engine", "prompt-cache"), ("engine", "prompt-cache-every"), ("engine", "prompt-cache-root"),
                 ("engine", "conversation-cache-mib"), ("engine", "conversation-cache-slots"),
                 ("engine", "conversation-cache-min-free-mib"), ("engine", "conversation-cache-page-lock"),
                 ("engine", "late-edit-checkpoint"), ("server", "vision-cache-mib"), ("server", "terse"),
                 # context extension, fixed for the run
                 ("engine", "rope-scaling"), ("engine", "rope-scale"), ("engine", "rope-freq-base"),
                 ("server", "grammar"), ("engine", "script-filter"),
                 # what ends or limits the thinking and the answer
                 ("server", "answer-room"), ("server", "thinking-loop-tokens"),
                 ("server", "passage-loop-tokens"), ("server", "passage-loop-times"), ("server", "passage-loop-window"),
                 ("server", "thinking-passage-loop-tokens"), ("server", "thinking-passage-loop-times"), ("server", "thinking-passage-loop-window"),
                 ("server", "reasoning-effort"), ("server", "video-max-tokens"),
                 ("server", "max-payload-mib"), ("engine", "lora-scaled"), ("engine", "no-lora-partial"),
                 # a control vector added to the hidden state: the entry's `adapter` {file, scale, mode}
                 ("engine", "adapter"),
                 # the KV on disk, the socket the server is given and the colours of the log, and the engine's diagnostics
                 # (what they print is in the log)
                 ("server", "listen-fd"), ("server", "log-colors"), ("engine", "kv-disk"), ("engine", "draft-vocab"), ("engine", "diag-batch-check"), ("engine", "diag-gpu-check"), ("engine", "diag-gpu-same"), ("engine", "diag-serial-prompt"), ("engine", "diag-tier-frozen"), ("engine", "diag-fixed-experts"), ("engine", "diag-main-card-bits"), ("engine", "diag-teacher"), ("engine", "diag-tree-verify"), ("engine", "diag-sleep-refuse"), ("engine", "diag-drafter-gpu"), ("engine", "diag-gpu-cut"), ("engine", "diag-rows"), ("engine", "diag-tier-ram"), ("engine", "diag-tier-vram"), ("engine", "diag-dump"), ("engine", "diag-gpu-ref"), ("engine", "diag-gpu-trace"), ("engine", "diag-logits"), ("engine", "diag-tensor-link"))
# Settings > Network: where the server listens and the names it is reached by (a change applies when the server is started again)
NETWORK_FIELDS = (("server", "host"), ("server", "port"), ("server", "allowed-hosts"), ("server", "public-name"))
# the secret of the changes through /api/*: its own route, never part of the values the pages read back
CONTROL_FIELDS = (("server", "control-secret"), ("server", "control-secret-value"))
CONTROL_SECRET_MAX = 200
# the model a load profile or the Loader writes (with the API name, when the file sets one)
MODEL_FIELDS = (("server", "model"), ("server", "alias"))
REASONING_EFFORTS = ("none", "low", "medium", "high", "xhigh", "max")   # the server's default effort for a request that names none
PLE_IO_MODES = ("direct", "mmap", "ram")             # the engine's --ple-io
VISION_HOLDS = ("keep", "release")                   # the image encoder's weights stay in RAM, or are read again for each batch of images
SCRIPT_FILTERS = ("off", "auto", "ban-cjk")          # the engine's --script-filter
POOL_WORKERS_MAX = 256
KV_RESIDENT_MIN = 20480                              # the engine keeps at least this many cells of KV in VRAM
ROPE_SCALINGS = ("none", "linear", "yarn")           # the engine's --rope-scaling
ADAPT_SWAPS_MAX = 1 << 20
PROMPT_CACHE_MAX = 1024                              # checkpoints (about 118 MB of RAM each)
CACHE_MIB_MAX = 1 << 24                              # MiB: the conversation cache's budget and floor
CONVERSATION_SLOTS_MAX = 4096
RESIDENT_BUDGET_MAX_GIB = 65536
PROFILE_SAVE_EVERY_MAX = 525600                      # minutes: a year
PATH_MAX = 1024
# fields an older saved file, profile or form may still carry: ignored, and dropped when the file is next saved
REMOVED_KEYS = frozenset([f"engine.{k}" for k in REMOVED_ENGINE_KEYS] + [f"server.{k}" for k in REMOVED_SERVER_KEYS])
RESTART_NOTE = "Saved to the config file. The running server keeps its settings until it is started again."


def norm(key) -> str:
    """A config key as the server reads it: lowercase, dashes, no leading --."""
    return str(key).strip().lower().replace("_", "-").removeprefix("--")


def _whole(value, what: str, lo: int, hi: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ValueError(f"{what}: expected a whole number, not {value!r}")
    try:
        n = int(str(value).strip()) if isinstance(value, str) else int(value)
    except ValueError:
        raise ValueError(f"{what}: expected a whole number, not {value!r}") from None
    if isinstance(value, float) and value != n:
        raise ValueError(f"{what}: expected a whole number, not {value!r}")
    if n < lo or (hi is not None and n > hi):
        raise ValueError(f"{what}: expected {lo}..{hi}, not {n}" if hi is not None else f"{what}: expected {lo} or more, not {n}")
    return n


def _number(value, what: str, lo: float | None = None, hi: float | None = None, expected: str = "a number") -> int | float:
    """A finite number in lo..hi (a whole one is returned as an int)."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ValueError(f"{what}: expected {expected}, not {value!r}")
    try:
        n = float(str(value).strip().replace(",", ".")) if isinstance(value, str) else float(value)
    except ValueError:
        raise ValueError(f"{what}: expected {expected}, not {value!r}") from None
    if not math.isfinite(n):
        raise ValueError(f"{what}: expected {expected}, not {value!r}")
    if (lo is not None and n < lo) or (hi is not None and n > hi):
        bound = f"{lo:g}..{hi:g}" if lo is not None and hi is not None else f"{lo:g} or more" if lo is not None else f"at most {hi:g}"
        raise ValueError(f"{what}: expected {bound}, not {value!r}")
    return int(n) if n.is_integer() and abs(n) < 1e15 else n


def _path(value, what: str) -> str:
    """A file path for the engine to write: one line, no NUL, not a flag."""
    text = value.strip() if isinstance(value, str) else ""
    if not text or len(text) > PATH_MAX or any(c in text for c in "\n\r\0") or text.startswith("-"):
        raise ValueError(f"{what}: the path of a file, not {value!r}")
    return text


def check_value(section: str, key: str, value):
    """The value as it goes into the file, or ValueError with the rule it breaks (the server's and engine's own)."""
    what = f"{section}.{key}"
    if key == "port":
        return _whole(value, what, 1, 65535)
    if key == "host":                                    # the address to listen on: an IP address or a name
        text = value.strip().strip("[]") if isinstance(value, str) else ""
        if not text or len(text) > 253 or any(c.isspace() or c in "/@" for c in text):
            raise ValueError(f"{what}: an address to listen on such as 127.0.0.1 (this PC only) or 0.0.0.0 (also the network), not {value!r}")
        try:
            return str(ipaddress.ip_address(text))
        except ValueError:
            if text == "*":
                raise ValueError(f"{what}: use 0.0.0.0 to listen on every address") from None
            return check_hostname(text)
    if key == "allowed-hosts":                           # names, one for each entry (a list, or text with commas or spaces)
        items = value if isinstance(value, list) else str(value or "").replace(",", " ").split()
        names = list(dict.fromkeys(check_hostname(i) for i in items if str(i).strip()))
        if not names:
            raise ValueError(f"{what}: at least one name, or remove the setting")
        return names
    if key == "public-name":
        name = check_hostname(value)
        if name == "*":
            raise ValueError(f"{what}: a name, not *")
        return name
    if key == "max-running":
        return _whole(value, what, 1, RUNNING_MAX)
    if key == "side-slot":                               # the technical session: 0 (off) or its context in tokens
        if isinstance(value, bool):
            return SIDE_SLOT_DEFAULT if value else 0
        n = _whole(value, what, 0, CONTEXT_MAX)
        if 0 < n < SIDE_SLOT_MIN:
            raise ValueError(f"{what}: 0 (off) or a number of tokens from {SIDE_SLOT_MIN}, not {value!r}")
        return n
    if key == "vision":
        value = {"on": "0", "peer": "1"}.get(str(value).strip().lower(), value)   # the old names of a card-numbered encoder
        try:
            return vision_mode(value)
        except ValueError:
            raise ValueError(f"{what}: one of {', '.join(VISION_MODES)}, not {value!r}") from None
    if key == "drafter":
        text = value.strip().lower() if isinstance(value, str) else ""
        if text not in DRAFTERS:
            raise ValueError(f"{what}: one of {', '.join(DRAFTERS)}, not {value!r}")
        return text
    if key == "relaxed-drafting":
        if value is True:
            return 0.5                                   # the engine's own default for the bare flag
        try:
            p = float(str(value).strip()) if not isinstance(value, bool) and isinstance(value, (int, float, str)) else None
        except ValueError:
            p = None
        if p is None or not 0 < p <= 1:
            raise ValueError(f"{what}: a number above 0 and up to 1 (the probability a draft needs), or leave it off, not {value!r}")
        return p
    if key == "script-filter":
        text = value.strip().lower() if isinstance(value, str) else ""
        if text not in SCRIPT_FILTERS:
            raise ValueError(f"{what}: one of {', '.join(SCRIPT_FILTERS)}, not {value!r}")
        return text
    if key == "vision-hold":
        text = value.strip().lower() if isinstance(value, str) else ""
        if text not in VISION_HOLDS:
            raise ValueError(f"{what}: one of {', '.join(VISION_HOLDS)}, not {value!r}")
        return text
    if key == "vision-projector":
        text = value.strip() if isinstance(value, str) else ""
        if not text or len(text) > 1024 or any(c in text for c in "\n\r\0"):
            raise ValueError(f"{what}: auto, embedded or the path of a projector file, not {value!r}")
        return text.lower() if text.lower() in ("auto", "embedded") else text
    if key == "max-context":
        return _whole(value, what, 1, CONTEXT_MAX)
    if key == "kv":
        text = str(value).strip().lower() if isinstance(value, str) else None
        text = RENAMED_KV.get(text, text)
        if text not in KV_MODES:
            raise ValueError(f"{what}: one of {', '.join(KV_MODES)}, not {value!r}")
        return text
    if key == "spec":
        return _whole(value, what, 0, SPEC_MAX)
    if key == "expert-cache":
        if isinstance(value, str) and value.strip().lower() == "auto":
            return "auto"
        try:
            return _whole(value, what, 0)
        except ValueError:
            raise ValueError(f"{what}: auto or a whole number of expert slots (0 = none), not {value!r}") from None
    if key == "reasoning-effort":
        text = value.strip().lower() if isinstance(value, str) else ""
        if text not in REASONING_EFFORTS:
            raise ValueError(f"{what}: one of {', '.join(REASONING_EFFORTS)}, not {value!r}")
        return text
    if key == "video-max-tokens":
        return _whole(value, what, 64, 65536)
    if key == "max-payload-mib":
        return _whole(value, what, 1, 1 << 16)
    if key in ("diag-drafter-gpu", "diag-gpu-cut", "diag-rows", "diag-tier-ram", "diag-tier-vram"):
        return _whole(value, what, -1 if key in ("diag-drafter-gpu", "diag-tier-ram", "diag-tier-vram") else 0, 1 << 31)
    if key in ("diag-dump", "diag-gpu-ref", "diag-gpu-trace", "diag-logits"):
        return _path(value, what)
    if key == "diag-tensor-link":
        text = value.strip().lower() if isinstance(value, str) else ""
        if text not in ("host", "p2p"):
            raise ValueError(f"{what}: host or p2p, not {value!r}")
        return text
    if key == "kv-disk":
        return _path(value, what)
    if key == "draft-vocab":
        return "none" if isinstance(value, str) and value.strip().lower() == "none" else _path(value, what)
    if key == "listen-fd":
        return _whole(value, what, 0, 1 << 20)
    if key == "log-colors":
        text = value.strip().lower() if isinstance(value, str) else ""
        if text not in ("auto", "on", "off"):
            raise ValueError(f"{what}: auto, on or off, not {value!r}")
        return text
    if key == "vision-cache-mib":
        return _whole(value, what, 0, 1 << 24)
    if key == "conversation-cache-page-lock":
        text = value.strip().lower() if isinstance(value, str) else ""
        if text not in ("on", "off"):
            raise ValueError(f"{what}: on or off, not {value!r}")
        return text
    if key == "adapter":
        # {"file": FILE, "scale": N, "mode": "add"|"project"}: one adapter file of the entry (a list of several is written by hand)
        if not isinstance(value, dict) or not isinstance(value.get("file"), str) or not value["file"].strip():
            raise ValueError(f"{what}: an object with the adapter's file, not {value!r}")
        out = {"file": value["file"].strip()}
        if "scale" in value:
            scale = value["scale"]
            if isinstance(scale, bool) or not isinstance(scale, (int, float)) or scale != scale or abs(scale) == float("inf"):
                raise ValueError(f"{what}: scale is a number, not {scale!r}")
            out["scale"] = scale
        if "mode" in value:
            mode = value["mode"].strip().lower() if isinstance(value["mode"], str) else ""
            if mode not in ("add", "project"):
                raise ValueError(f"{what}: mode is add or project, not {value['mode']!r}")
            out["mode"] = mode
        if set(value) - {"file", "scale", "mode"}:
            raise ValueError(f"{what}: file, scale and mode only")
        return out
    if key == "lora-scaled":
        # FILE:SCALE, comma-separated (the last colon of an item splits it, as the engine does)
        items = [x.strip() for x in value.split(",")] if isinstance(value, str) else []
        if not items or any(not x for x in items):
            raise ValueError(f"{what}: files with their scales, FILE:SCALE[,FILE:SCALE...], not {value!r}")
        for item in items:
            path, _, scale = item.rpartition(":")
            try:
                float(scale)
            except ValueError:
                path = ""
            if not path:
                raise ValueError(f"{what}: expected FILE:SCALE, got {item!r}")
        return ",".join(items)
    if key == "answer-room":
        if isinstance(value, str) and value.strip().lower() == "auto":
            return "auto"
        try:
            return _whole(value, what, 0)
        except ValueError:
            raise ValueError(f"{what}: auto, or a whole number of tokens (0 = none), not {value!r}") from None
    if key == "prefill":
        if isinstance(value, str):
            text = value.strip().lower()
            if text == "auto" or text in (f"auto:{n}" for n in PREFILL_CEILINGS):
                return text
        try:
            return _whole(value, what, 0)
        except ValueError:
            raise ValueError(f"{what}: auto, auto:8192, auto:16384, auto:32768 or a chunk size in tokens, "
                             f"not {value!r}") from None
    if key == "control-secret-value":
        text = value if isinstance(value, str) else ""
        if not text.strip() or len(text) > CONTROL_SECRET_MAX or any(not 32 <= ord(c) <= 126 for c in text):
            raise ValueError(f"{what}: one line of letters, digits and signs without accents, up to {CONTROL_SECRET_MAX} characters")
        return text
    if key in ("resident-experts", "mmap-experts", "vram-elastic", "keep-vram-commit", "grammar", "media-cache", "control-secret", "no-lora-partial",
               "late-edit-checkpoint", "terse", "diag-batch-check", "diag-gpu-check", "diag-gpu-same", "diag-serial-prompt", "diag-tier-frozen", "diag-fixed-experts", "diag-main-card-bits", "diag-teacher", "diag-tree-verify", "diag-sleep-refuse"):
        if not isinstance(value, bool):
            raise ValueError(f"{what}: true or false, not {value!r}")
        return value
    if key == "vram-reserve-mib":
        return _whole(value, what, VRAM_RESERVE_MIN_MIB, 1 << 20)
    if key == "pool-workers":
        return _whole(value, what, 1, POOL_WORKERS_MAX)
    if key == "ple-io":
        text = str(value).strip().lower() if isinstance(value, str) else None
        if text not in PLE_IO_MODES:
            raise ValueError(f"{what}: one of {', '.join(PLE_IO_MODES)}, not {value!r}")
        return text
    if key == "kv-resident":
        if isinstance(value, str) and value.strip().lower() == KV_HOST:      # Mistral 5 and Muse Glimmer: the KV cells in RAM
            return KV_HOST
        try:
            n = _whole(value, what, 0, CONTEXT_MAX)
        except ValueError:
            raise ValueError(f"{what}: 0 (all the KV in VRAM) or a number of cells from {KV_RESIDENT_MIN}, not {value!r}") from None
        if 0 < n < KV_RESIDENT_MIN:
            raise ValueError(f"{what}: 0 (all the KV in VRAM) or a number of cells from {KV_RESIDENT_MIN}, not {n}")
        return n
    if key == "resident-budget-gib":
        n = _number(value, what, None, RESIDENT_BUDGET_MAX_GIB, "a number of GiB above 0")
        if n <= 0:
            raise ValueError(f"{what}: a number of GiB above 0, or leave it empty for auto, not {value!r}")
        return n
    if key == "adapt-swaps":
        return _whole(value, what, 0, ADAPT_SWAPS_MAX)
    if key == "prefill-cpu-share":
        return _number(value, what, 0, 1, "a number from 0 to 1")
    if key == "expert-profile-save":
        return _path(value, what)
    if key == "expert-profile-save-every":
        return _number(value, what, 0, PROFILE_SAVE_EVERY_MAX, "a number of minutes (0 = on exit only)")
    if key == "prompt-cache":
        return _whole(value, what, 0, PROMPT_CACHE_MAX)
    if key in ("prompt-cache-every", "prompt-cache-root", "thinking-loop-tokens",
               "passage-loop-tokens", "passage-loop-times", "passage-loop-window",
               "thinking-passage-loop-tokens", "thinking-passage-loop-times", "thinking-passage-loop-window"):
        return _whole(value, what, 0, CONTEXT_MAX)
    if key in ("conversation-cache-mib", "conversation-cache-min-free-mib"):
        return _whole(value, what, 0, CACHE_MIB_MAX)
    if key == "conversation-cache-slots":
        return _whole(value, what, 0, CONVERSATION_SLOTS_MAX)
    if key == "rope-scaling":
        text = value.strip().lower() if isinstance(value, str) else None
        if text not in ROPE_SCALINGS:
            raise ValueError(f"{what}: one of {', '.join(ROPE_SCALINGS)}, not {value!r}")
        return text
    if key == "rope-scale":
        return _number(value, what, 1, 1024, "a factor of 1 or more")
    if key == "rope-freq-base":
        n = _number(value, what, 0, 1e12, "0 (the model's own) or a base above 1")
        if 0 < n <= 1:
            raise ValueError(f"{what}: 0 (the model's own) or a base above 1, not {value!r}")
        return n
    raise ValueError(f"{what}: not a field this page sets")


def migrate_values(values: dict) -> dict:
    """Stored settings (a config file's, a saved profile's) with the removed values given their successors: engine.kv q4_0 is nvfp4."""
    out = dict(values)
    kv = out.get("engine.kv")
    if isinstance(kv, str) and kv.strip().lower() in RENAMED_KV:
        out["engine.kv"] = RENAMED_KV[kv.strip().lower()]
    return out


def check_combination(eng: dict) -> None:
    """ValueError for engine settings that cannot go together; `eng` maps engine keys (normalized, no section) to values."""
    resident = eng.get("kv-resident")
    auto = isinstance(resident, str) and resident.strip().lower() == "auto"      # a load profile's word: the Loader decides, and keeps k8v4 whole
    if str(eng.get("kv", "")).lower() == "k8v4" and resident not in (None, False, 0, "0") and not auto:
        raise ValueError("engine.kv: k8v4 does not work with kv-resident streaming")
    if eng.get("mmap-experts") is True and (eng.get("resident-experts") is True
                                            or eng.get("resident-budget-gib") not in (None, False)):
        raise ValueError("engine.mmap-experts: not together with resident-experts or resident-budget-gib "
                         "(mmap-experts keeps the experts in the file mapping)")


def check_model_value(key: str, value):
    """server.model (a .basalt file the engine can open, as a POSIX path) or server.alias (a name), as written by a
    load profile or the Loader; ValueError with the reason."""
    if key == "model":
        from serve import models
        try:
            return models.check_basalt(value)
        except ValueError as e:
            raise ValueError(f"server.model: {e}") from None
    if key == "alias":
        if not isinstance(value, str) or not value.strip() or len(value) > 200:
            raise ValueError(f"server.alias: a name of 1 to 200 characters, not {value!r}")
        return value.strip()
    raise ValueError(f"server.{key}: not a model field")


def read_file(path: str) -> dict:
    """The config file's JSON object, in this format ({"version": 2, "server": ..., "engine": ..., "models": [one entry]});
    OSError / ValueError when it cannot be read or is another format."""
    raw = read_config(path)
    entries = raw["models"]
    if not isinstance(entries, list) or len(entries) > 1 or not all(isinstance(e, dict) for e in entries):
        raise ValueError('this page edits a config file with one model: "models" holds one entry (or none yet)')
    return raw


def _home(section: str, key: str) -> tuple[str, int | None]:
    """Where a field lives in the file: a model's own and per-model settings in its entry of "models", an engine flag in
    "engine", the rest in "server". (The page groups them as it likes; the file is what the server reads.)"""
    if key in ENTRY_OPTIONS or key in MODEL_OPTIONS or key == "adapter":
        return "models", 0
    return ("engine" if section == "engine" else "server"), None


def _block(raw: dict, where: tuple[str, int | None]):
    name, at = where
    block = raw.get(name)
    if at is not None:
        block = block[at] if isinstance(block, list) and len(block) > at else None
    return block if isinstance(block, dict) else None


def values_of(raw: dict, fields=FIELDS) -> dict:
    """{"server.port": value, ...} for the edited and read-only fields the file sets."""
    out = {}
    for section, key in (*fields, *READ_ONLY):
        homes = [_home(section, key), ("server", None), ("engine", None), ("models", 0)]
        for where in homes:
            block = _block(raw, where)
            if block is None:
                continue
            hit = next((v for k, v in block.items() if norm(k) == key), None)
            if hit is not None or any(norm(k) == key for k in block):
                out[f"{section}.{key}"] = hit
                break
    return out


def merge(raw: dict, changes: dict, fields=FIELDS) -> tuple[dict, list[str]]:
    """(new file object, the fields that changed). `changes` maps "section.key" to a value, or None to remove the key
    (back to the default). Existing keys keep their spelling and place; every other key is kept as it was."""
    if not isinstance(changes, dict) or not changes:
        raise ValueError('send {"changes": {"engine.spec": 7, ...}}')
    allowed = {f"{s}.{k}": (s, k) for s, k in fields}
    out = json.loads(json.dumps(raw))                  # a deep copy
    out["version"] = 2
    changed = []
    for name, value in changes.items():
        if name in REMOVED_KEYS:
            continue
        if name not in allowed:
            ro = {f"{s}.{k}" for s, k in READ_ONLY}
            raise ValueError(f"{name}: read-only here" if name in ro else f"{name}: not a field this page sets")
        section, key = allowed[name]
        where = _home(section, key)
        sec = _block(out, where)
        if sec is None:
            if where[0] == "models":
                out.setdefault("models", []).append({})         # the first model of a file that had none
                sec = out["models"][0]
            else:
                sec = out.setdefault(where[0], {})
            if not isinstance(sec, dict):
                raise ValueError(f'"{where[0]}" in the config file is not an object')
        present = [k for k in sec if norm(k) == key]
        if value is None:
            for k in present:
                del sec[k]
            if present:
                changed.append(name)
            continue
        value = check_model_value(key, value) if (section, key) in MODEL_FIELDS else check_value(section, key, value)
        if present:
            if sec[present[0]] != value:
                changed.append(name)
            sec[present[0]] = value
            for k in present[1:]:
                del sec[k]
        else:
            sec[key] = value
            changed.append(name)
    for where, removed in ((("engine", None), REMOVED_ENGINE_KEYS), (("server", None), REMOVED_SERVER_KEYS)):
        block = _block(out, where)
        if block is not None:
            for k in [k for k in block if norm(k) in removed]:
                del block[k]
    for section in ("server", "engine"):
        if section in out and out[section] == {} and section not in raw:
            del out[section]
    return out, changed


def _parser():
    """build_parser() with argparse's exit turned into a ValueError carrying its message."""
    ap = build_parser()

    def error(message):
        raise ValueError(message)
    ap.error = error
    return ap


def check_whole(obj: dict, path: str) -> None:
    """Load the new file exactly as `basalt serve --config` would (server options, engine section, parallel against
    batch/slots, vision), from a copy beside the real one so relative paths resolve the same; ValueError if not."""
    if isinstance(obj.get("engine"), dict):
        check_combination({norm(k): v for k, v in obj["engine"].items()})
    folder = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(prefix=".tadamoo-settings-", suffix=".json", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(obj, f)
        single_settings(_parser(), ["--config", tmp])
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def save(path: str, changes: dict, fields=FIELDS) -> dict:
    """Validate and write the changes; {"changed": [...], "values": {...}}. The old file is kept as FILE.bak."""
    with _write_lock:
        return _save(path, changes, fields)


def control_secret_state(path: str) -> dict:
    """Whether the file asks for the secret and whether it holds one; the secret itself is never returned."""
    values = values_of(read_file(path), CONTROL_FIELDS)
    return {"enabled": values.get("server.control-secret") is True, "set": bool(values.get("server.control-secret-value"))}


def model_of(path: str) -> str | None:
    """The config file's server.model as an absolute path (relative paths are the config file's folder's)."""
    model = values_of(read_file(path)).get("server.model")
    if not isinstance(model, str) or not model:
        return None
    return model if os.path.isabs(model) else str(Path(path).resolve().parent / model)


def set_model(path: str, model: str, name: str | None = None) -> dict:
    """Write `model` (a .basalt file) as the config file's server.model; when the model changes and the file names
    the model for the API (server.alias), that name becomes `name`. {"changed": [...], "values": {...}}."""
    current = model_of(path)
    changes = {"server.model": model}
    same = current is not None and os.path.normcase(os.path.abspath(current)) == os.path.normcase(os.path.abspath(model))
    if same:
        return {"changed": [], "values": values_of(read_file(path), MODEL_FIELDS)}
    if name and "server.alias" in values_of(read_file(path), MODEL_FIELDS):
        changes["server.alias"] = name
    return save(path, changes, MODEL_FIELDS)


def preview(path: str, changes: dict, fields=FIELDS) -> dict:
    """The file object the changes would give, checked as the server would load it; nothing is written."""
    new, _ = merge(read_file(path), changes, fields)
    check_whole(new, path)
    return new


def _save(path: str, changes: dict, fields=FIELDS) -> dict:
    raw = read_file(path)
    new, changed = merge(raw, changes, fields)
    if not changed:
        return {"changed": [], "values": values_of(raw, fields)}
    check_whole(new, path)
    text = json.dumps(new, indent=2, ensure_ascii=False) + "\n"
    folder = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(prefix=".tadamoo-settings-", suffix=".json", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        try:
            Path(path + ".bak").write_bytes(Path(path).read_bytes())
        except OSError:
            pass
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return {"changed": changed, "values": values_of(new, fields)}


def is_loopback(address: str) -> bool:
    """A client on this PC (127.0.0.0/8, ::1, or either mapped into IPv6)."""
    try:
        ip = ipaddress.ip_address(address.split("%", 1)[0])
    except ValueError:
        return False
    if getattr(ip, "ipv4_mapped", None):
        ip = ip.ipv4_mapped
    return ip.is_loopback
