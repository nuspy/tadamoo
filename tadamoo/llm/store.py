"""TaDaMoo's own registry of providers (llmswitch), with the keys kept apart, the consent for the cloud and the caps.

* The file is **dedicated to TaDaMoo** (in the user data folder) and can **once** take what another program's registry holds
  (`import_shared`: a copy, never a reference).
* The keys and tokens are in the credential manager, never in the JSON: the file holds only a reference.
* A function that handles personal data cannot be pointed at a provider outside this PC without the person's yes for that
  function (`consent`); a fallback may only go to a route that is as local or more.
* A provider can have a cap on tokens a day (`daily_token_cap`); a request over it is refused with the reason.
"""
from __future__ import annotations

import contextlib
import copy
import json
import os
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from tadamoo.llmswitch import providers as _providers
from tadamoo.llmswitch.providers import TYPES, Registry
from tadamoo.llm import functions
from tadamoo.llm.credentials import CredentialStore, default_store

# Two types TaDaMoo adds to llmswitch's own: the model loaded in this server, and Jev, which judges but does not chat.
TYPES.setdefault("basalt", {
    "label": "TaDaMoo (this server)", "auth": "none", "api": "openai", "local": True, "this_server": True, "base_url": "",
    "note": "The model loaded in this TaDaMoo. A prompt loads the Machine Default when it is not loaded and this is the Primary model; it can unload by itself when idle.",
})
TYPES.setdefault("jev", {
    "label": "Jev (TypeSafe AI)", "auth": "api_key", "api": "judge", "local": False, "base_url": "https://api.typesafe.ai/v1",
    "key_env": "TYPESAFE_API_KEY", "console": "https://console.typesafe.ai/home",
    "note": "Answers typed questions (a choice, a score). It does not chat. Only short excerpts go to it, never whole documents.",
})
# The cloud services that speak and listen, for the voice and the phone (voice/callbridge/cloud_speech.py): one provider each for what it does, with the model
# name in the provider's own `model` field. They do not chat, so no function can be assigned to them.
SPEECH_APIS = ("tts", "stt", "realtime")
TYPES.setdefault("qwen_tts", {
    "label": "Qwen Cloud: text to speech", "auth": "api_key", "api": "tts", "local": False, "speech": True,
    "base_url": "https://WORKSPACE.ap-southeast-1.maas.aliyuncs.com", "model": "qwen-audio-3.0-tts-plus", "key_env": "DASHSCOPE_API_KEY",
    "console": "https://modelstudio.console.alibabacloud.com/",
    "note": "The voice of the assistant, made by Alibaba Cloud Model Studio. Replace WORKSPACE with your workspace id. A Token Plan key lists this model but its terms limit it to interactive use in "
            "coding and agent tools, and the service may refuse a call made by an application; a Model Studio key for applications has no such limit. The words the assistant speaks go to the provider.",
})
TYPES.setdefault("qwen_stt", {
    "label": "Qwen Cloud: speech recognition", "auth": "api_key", "api": "stt", "local": False, "speech": True,
    "base_url": "https://WORKSPACE.ap-southeast-1.maas.aliyuncs.com", "model": "qwen-audio-3.0-asr-flash", "key_env": "DASHSCOPE_API_KEY",
    "console": "https://modelstudio.console.alibabacloud.com/",
    "note": "Listens to the other side of a call, made by Alibaba Cloud Model Studio. Replace WORKSPACE with your workspace id. A Token Plan key lists this model but its terms limit it to "
            "interactive use in coding and agent tools, and the service may refuse a call made by an application. What is said goes to the provider.",
})
TYPES.setdefault("qwen_realtime", {
    "label": "Qwen Cloud: real-time conversation", "auth": "api_key", "api": "realtime", "local": False, "speech": True,
    "base_url": "wss://WORKSPACE.ap-southeast-1.maas.aliyuncs.com", "model": "qwen-audio-3.0-realtime-plus", "key_env": "DASHSCOPE_API_KEY",
    "console": "https://modelstudio.console.alibabacloud.com/",
    "note": "A speech-to-speech model that listens and answers in voice, by Alibaba Cloud Model Studio, with no local equivalent. Listed for the voice; it is not used by a call yet.",
})
TYPES.setdefault("openai_tts", {
    "label": "OpenAI-compatible: text to speech", "auth": "api_key", "api": "tts", "local": False, "speech": True,
    "base_url": "https://api.openai.com/v1", "model": "gpt-4o-mini-tts", "key_env": "OPENAI_API_KEY",
    "note": "Any service with the /audio/speech route (OpenAI or a compatible one). The words the assistant speaks go to the provider.",
})
TYPES.setdefault("openai_stt", {
    "label": "OpenAI-compatible: speech recognition", "auth": "api_key", "api": "stt", "local": False, "speech": True,
    "base_url": "https://api.openai.com/v1", "model": "gpt-4o-mini-transcribe", "key_env": "OPENAI_API_KEY",
    "note": "Any service with the /audio/transcriptions route (OpenAI or a compatible one). What is said goes to the provider.",
})
PRIMARY = "@primary"                               # an assignment that follows the Primary model, whatever it is at the moment of the call
LOCAL_EXPLICIT = "@local"                          # "From Local Engine" chosen by hand while new functions default to the Primary model
SECRET_FIELDS = ("api_key",)
OAUTH_FIELDS = ("access_token", "refresh_token", "id_token")
CHAT_APIS = {"openai", "lmstudio", "vllm", "gemini", "anthropic"}
IDLE_KINDS = ("basalt", "lmstudio", "vllm", "llamacpp")      # the providers that run on this PC and can be unloaded when nobody uses them
IDLE_DEFAULT_MINUTES = 10
PROGRAM_ENV = "TADAMOO_PROGRAM"                     # "1" in the agent of a conversation that answers a program outside TaDaMoo


def data_dir() -> Path:
    try:
        from serve.userdata import user_data_dir
        return user_data_dir()
    except Exception:
        return Path.home() / ".tadamoo"


LOOPBACK = ("127.0.0.1", "localhost", "::1")


def is_local(prov: Optional[Dict[str, Any]], local_hosts: tuple = LOOPBACK) -> bool:
    """Whether the provider runs on this PC (or is this server): what may be sent to it stays here."""
    if not prov:
        return True
    spec = TYPES.get(prov.get("type") or "", {})
    if spec.get("api") == "cli":
        return False                                # a command-line agent runs here, but what it is given goes to its maker
    if spec.get("this_server") or spec.get("local"):
        return True
    host = urlparse((prov.get("base_url") or spec.get("base_url") or "")).hostname or ""
    return host in local_hosts


def runs_here(prov: Optional[Dict[str, Any]], local_hosts: tuple = LOOPBACK) -> bool:
    """Whether the provider is this server or a program on this PC's own address (a second small model in LM Studio, vLLM or llama-server):
    stricter than `is_local`, which takes every local kind of provider at its word whatever address it was given."""
    if not prov:
        return True
    spec = TYPES.get(prov.get("type") or "", {})
    if spec.get("this_server"):
        return True
    if spec.get("api") == "cli":
        return False
    host = urlparse((prov.get("base_url") or spec.get("base_url") or "")).hostname or ""
    return host in local_hosts if host else bool(spec.get("local"))


class _Assignments(dict):
    """The assignments of the functions to their providers as a call reads them: a function that follows the Primary model reads as it (and, with new
    functions defaulting to the Primary model, so does one with no choice made), and while a swap is on (`SecureRegistry.begin_swap`) a function that has no
    provider, or the model loaded in this server, reads as the swap's provider. What is saved is the dict's own content, so none of this is ever written."""

    def __init__(self, data: Dict[str, Any], swap: Optional[Dict[str, Any]] = None, primary: str = "", default_primary: bool = False) -> None:
        super().__init__(data)
        self.swap, self.primary, self.default_primary = swap, primary, default_primary

    def __bool__(self) -> bool:
        return True                                  # callers write `data.get("assignments") or {}`: an empty one must not drop the swap

    def get(self, key: Any, default: Any = None) -> Any:
        value = super().get(key)
        if functions.known(key):
            if value == PRIMARY or (not value and self.default_primary and not functions.direct(key)):
                value = self.primary or None
            elif value == LOCAL_EXPLICIT:
                value = None
            if self.swap is not None and (not value or value in self.swap["replace"]) and not functions.direct(key):
                return self.swap["pid"]
        return default if value is None else value


class _Consumers(tuple):
    """The functions a provider may be assigned to: the fixed ones, and the roles of the council, which come and go as the person edits them."""

    def __contains__(self, item: object) -> bool:
        return tuple.__contains__(self, item) or functions.is_council(item)


class SecureRegistry(Registry):
    """llmswitch's registry with the keys moved to a credential store, and the extra data TaDaMoo keeps next to it."""

    def __init__(self, path: str | Path | None = None, credentials: Optional[CredentialStore] = None, **kw: Any) -> None:
        path = Path(path) if path else data_dir() / "llm_providers.json"
        kw.setdefault("consumers", functions.names())
        super().__init__(path, app_name="tadamoo", **kw)
        self.credentials = credentials or default_store(self.path.parent)
        self.consumers = _Consumers(self.consumers)
        self._io = threading.RLock()
        self._routed = threading.local()
        self.clock = time.time
        self.local_hosts = LOOPBACK                   # the addresses that are this PC (tests can say there are none)

    # -- the keys are not in the file --------------------------------------------------------------------

    def _ref(self, pid: str, field: str) -> str:
        return f"{pid}/{field}"

    def load(self) -> Dict[str, Any]:
        with self._io:
            data = super().load()
            for prov in data.get("providers", []):
                pid = prov.get("id")
                if not pid:
                    continue
                for field in SECRET_FIELDS:
                    if prov.get("key_ref") and not prov.get(field):
                        prov[field] = self.credentials.read(prov["key_ref"])
                oauth = prov.get("oauth") if isinstance(prov.get("oauth"), dict) else None
                if oauth is not None:
                    for field in OAUTH_FIELDS:
                        if oauth.get(field) == "@cred":
                            oauth[field] = self.credentials.read(self._ref(pid, "oauth." + field))
            swap = self._read_swap()
            data["assignments"] = _Assignments(data.get("assignments") or {}, None if swap is None else {"pid": swap["pid"], "replace": set(swap.get("replace") or [])},
                                               str(data.get("primary") or ""), bool(data.get("default_primary")))
            return data

    @contextlib.contextmanager
    def routed(self, function: str, pid: str):
        """For the calls of this thread inside the block, `function` is on provider `pid` (a fall-back: the function itself stays as the person set it)."""
        before = getattr(self._routed, "to", None)
        self._routed.to = (function, pid)
        try:
            yield
        finally:
            self._routed.to = before

    def provider_for(self, consumer: str) -> Optional[Dict[str, Any]]:
        forced = getattr(self._routed, "to", None)
        if forced and forced[0] == consumer:
            return self._find(self.load(), forced[1])
        return super().provider_for(consumer)

    # -- a swap: every function that runs on the loaded model uses one provider for a while ---------------------

    SWAP_HOLD_S = 600.0

    @property
    def swap_path(self) -> Path:
        return self.path.with_name("llm_swap.json")

    def _read_swap(self) -> Optional[Dict[str, Any]]:
        """The swap in force, from a file so that the agent sessions (processes of their own) read it too; one not renewed for `SWAP_HOLD_S` lapses."""
        try:
            swap = json.loads(self.swap_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(swap, dict) or not swap.get("pid") or float(swap.get("until") or 0) < self.clock():
            return None
        return swap

    def _write_swap(self, swap: Dict[str, Any]) -> None:
        tmp = self.swap_path.with_name("llm_swap.tmp")
        tmp.write_text(json.dumps(swap), encoding="utf-8")
        os.replace(tmp, self.swap_path)

    def begin_swap(self, pid: str) -> Dict[str, Any]:
        """Until `end_swap` (or `SWAP_HOLD_S` without a `touch_swap`), every function with no provider, or on a local one (the model loaded in this
        server, LM Studio, vLLM, llama.cpp), reads as `pid`. The consent for the cloud is not asked here: whoever begins the swap has the person's yes for it. Raises ValueError when the
        provider does not exist or cannot chat."""
        with self._io:
            data = Registry.load(self)
            prov = self._find(data, pid)
            if prov is None:
                raise ValueError(f"there is no provider {pid!r}")
            if TYPES.get(prov.get("type") or "", {}).get("api", "") not in CHAT_APIS:
                raise ValueError(f"{prov.get('name') or pid} cannot hold a conversation")
            here = [p["id"] for p in data.get("providers", []) if TYPES.get(p.get("type") or "", {}).get("this_server") or TYPES.get(p.get("type") or "", {}).get("local")]
            swap = {"pid": pid, "replace": here, "name": prov.get("name") or pid, "until": self.clock() + self.SWAP_HOLD_S}
            self._write_swap(swap)
            return swap

    def touch_swap(self) -> bool:
        with self._io:
            swap = self._read_swap()
            if swap is None:
                return False
            self._write_swap({**swap, "until": self.clock() + self.SWAP_HOLD_S})
            return True

    def end_swap(self) -> None:
        with self._io:
            self.swap_path.unlink(missing_ok=True)

    def swap(self) -> Optional[Dict[str, Any]]:
        return self._read_swap()

    def save(self, data: Dict[str, Any]) -> None:
        with self._io:
            clean = copy.deepcopy(data)
            for prov in clean.get("providers", []):
                pid = prov.get("id")
                if not pid:
                    continue
                for field in SECRET_FIELDS:
                    value = (prov.get(field) or "").strip()
                    if value:
                        ref = prov.get("key_ref") or self._ref(pid, field)
                        self.credentials.write(ref, value)
                        prov["key_ref"] = ref
                    prov[field] = ""
                oauth = prov.get("oauth") if isinstance(prov.get("oauth"), dict) else None
                if oauth is not None:
                    for field in OAUTH_FIELDS:
                        if oauth.get(field) and oauth[field] != "@cred":
                            self.credentials.write(self._ref(pid, "oauth." + field), oauth[field])
                            oauth[field] = "@cred"
            super().save(clean)

    def set_profile(self, pid: str, profile: str) -> Dict[str, Any]:
        """The Loader's load profile a route to this server uses when the model has to be loaded (empty: the default one)."""
        with self._lock:
            data = self.load()
            prov = self._find(data, pid)
            if prov is None:
                raise KeyError(pid)
            if profile:
                prov["profile"] = str(profile)[:60]
            else:
                prov.pop("profile", None)
            self.save(data)
            return prov

    def set_cap(self, pid: str, tokens: int) -> Dict[str, Any]:
        """The most tokens a day that this provider may be asked for (0: no cap)."""
        with self._lock:
            data = self.load()
            prov = self._find(data, pid)
            if prov is None:
                raise KeyError(pid)
            if int(tokens) > 0:
                prov["daily_token_cap"] = int(tokens)
            else:
                prov.pop("daily_token_cap", None)
            self.save(data)
            return prov

    def set_idle(self, pid: str, auto_unload: Optional[bool] = None, minutes: Optional[float] = None, start_command: Optional[str] = None) -> Dict[str, Any]:
        """Whether this provider is unloaded by itself after `minutes` without a request (IDLE_KINDS only), and the command that starts a vLLM again after it was closed."""
        with self._lock:
            data = self.load()
            prov = self._find(data, pid)
            if prov is None:
                raise KeyError(pid)
            if prov.get("type") not in IDLE_KINDS:
                raise ValueError("Only the models that run on this PC are unloaded when idle.")
            if auto_unload is not None:
                if auto_unload:
                    prov["auto_unload"] = True
                else:
                    prov.pop("auto_unload", None)
            if minutes is not None:
                if not 1 <= float(minutes) <= 1440:
                    raise ValueError("The minutes are from 1 to 1440.")
                prov["idle_minutes"] = float(minutes) if float(minutes) != int(float(minutes)) else int(minutes)
            if start_command is not None:
                if len(start_command) > 500 or "\n" in start_command:
                    raise ValueError("The start command is one line of at most 500 characters.")
                if start_command.strip():
                    prov["start_command"] = start_command.strip()
                else:
                    prov.pop("start_command", None)
            self.save(data)
            return prov

    def set_limits(self, pid: str, context_window: int = 0, max_output: int = 0, reply_length: int = 0) -> Dict[str, Any]:
        """The context window, the most output and the length of a reply of a provider's model, in tokens (0: not stated). The agent plans its
        context by the first, the client keeps a reply inside the second and a text goes in parts of what the third gives (see tadamoo/llm/profile.py)."""
        with self._lock:
            data = self.load()
            prov = self._find(data, pid)
            if prov is None:
                raise KeyError(pid)
            for key, value in (("context_window", context_window), ("max_output", max_output), ("reply_length", reply_length)):
                if int(value) > 0:
                    prov[key] = int(value)
                else:
                    prov.pop(key, None)
            self.save(data)
            return prov

    # -- what TaDaMoo keeps next to the providers ---------------------------------------------------------

    def _extra(self, key: str, default: Any) -> Any:
        return self.load().get(key, default)

    def _set_extra(self, key: str, value: Any) -> None:
        with self._io:
            data = self.load()
            data[key] = value
            self.save(data)

    def consent(self) -> Dict[str, bool]:
        """The functions the person said yes to for providers outside this PC."""
        return {k: bool(v) for k, v in (self._extra("consent", {}) or {}).items()}

    def set_consent(self, function: str, allowed: bool) -> Dict[str, bool]:
        functions.spec(function)
        value = self.consent()
        value[function] = bool(allowed)
        self._set_extra("consent", value)
        return value

    def imported(self) -> List[str]:
        return list(self._extra("imported", []) or [])

    # -- the Primary model: one provider (or the local engine) that every function pointed at it follows ----------------------

    def primary(self) -> str:
        """The provider id of the Primary model, or "" when it is the local engine (whatever is loaded there now)."""
        pid = str(self._extra("primary", "") or "")
        return pid if pid and self._find(self.load(), pid) is not None else ""

    def basalt_primary(self) -> bool:
        """Whether the Primary model is the local engine of this server (no provider chosen, or the provider "this server"): a prompt then loads it when it is not loaded."""
        pid = self.primary()
        return not pid or bool(TYPES.get((self._find(self.load(), pid) or {}).get("type") or "", {}).get("this_server"))

    def default_primary(self) -> bool:
        """Whether a function with no choice of its own follows the Primary model."""
        return bool(self._extra("default_primary", False))

    def set_primary(self, pid: Optional[str], default_for_new: Optional[bool] = None) -> None:
        """Changes the Primary model at once (the next call of every function that points at it reads it). Raises KeyError for a provider that is not there."""
        with self._io:
            data = self.load()
            if pid and self._find(data, pid) is None:
                raise KeyError(pid)
            data["primary"] = pid or ""
            if default_for_new is not None:
                data["default_primary"] = bool(default_for_new)
            self.save(data)

    def assign(self, consumer: str, pid: Optional[str]) -> Dict[str, Any]:
        """A provider, `PRIMARY` (follow the Primary model), or none: the local engine (kept as a choice of its own while new functions follow the Primary model)."""
        if pid != PRIMARY and not (not pid and self.default_primary() and not functions.direct(consumer)):
            return super().assign(consumer, pid)
        if consumer not in self.consumers:
            raise ValueError(f"consumatore sconosciuto: {consumer}")
        with self._lock:
            data = self.load()
            data.setdefault("assignments", {})[consumer] = pid or LOCAL_EXPLICIT
            self.save(data)
            return data["assignments"]

    def remove(self, pid: str) -> None:
        was_primary = self.primary() == pid
        prov = self._find(self.load(), pid)
        super().remove(pid)
        if prov:
            for ref in (prov.get("key_ref"), *(self._ref(pid, "oauth." + f) for f in OAUTH_FIELDS)):
                if ref:
                    self.credentials.delete(ref)
        if was_primary:
            self.set_primary("")                                    # the Primary model goes back to the local engine

    def reorder(self, ids: List[str]) -> None:
        """The providers in the order the person gave: it is the order they are tried when the chosen route does not answer. Exactly the saved
        providers, each once."""
        data = self.load()
        have = {p["id"]: p for p in data.get("providers", [])}
        if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids) or len(set(ids)) != len(ids) or set(ids) != set(have):
            raise ValueError("send every provider once")
        data["providers"] = [have[i] for i in ids]
        self.save(data)

    def failover_chain(self, function: str) -> List[Optional[str]]:
        """The routes a call tries, in order: the chosen one, the loaded model, then the other providers in the order of the Providers page. A
        function that must stay where it is pointed (`direct`) has no other. `fallback_chain` is what a route may be judged by; this is what is tried."""
        data = self.load()
        first = (data.get("assignments") or {}).get(function) or None
        chain: List[Optional[str]] = [first]
        if functions.direct(function) or (first is not None and is_local(self._find(data, first), self.local_hosts)):
            return chain                                            # a model on this PC pointed at by name does not give way to another one
        if first is not None:
            chain.append(None)
        chain += [p["id"] for p in data.get("providers", []) if p["id"] != first and not TYPES.get(p.get("type") or "", {}).get("this_server")]
        return chain

    def chosen(self, function: str) -> str:
        """What the person chose for the function, as saved: a provider id, `PRIMARY`, or "" for the local engine."""
        value = dict.get(self.load().get("assignments") or {}, function) or ""
        return "" if value == LOCAL_EXPLICIT else value

    def fallback_target(self, function: str, skip: tuple = ()) -> Optional[str]:
        """The provider a function that wants the local engine takes when nothing is loaded there: the Primary model if it is a provider, else the first
        configured provider. Only one the function's routing rules allow (`check`); None when there is none."""
        data = self.load()
        order = [self.primary()] + [p.get("id") for p in data.get("providers", [])]
        for pid in order:
            prov = self._find(data, pid) if pid else None
            if prov is None or pid in skip or TYPES.get(prov.get("type") or "", {}).get("this_server"):
                continue
            if self.check(function, pid)[0]:
                return pid
        return None

    def why_no_fallback(self, function: str) -> str:
        """In plain words why `fallback_target` found nothing: no provider at all, or what the rules say about the first one."""
        data = self.load()
        usable = [p for p in data.get("providers", []) if not TYPES.get(p.get("type") or "", {}).get("this_server")]
        if not usable:
            return "no provider is configured"
        return "no configured provider may be used for it: " + self.check(function, usable[0]["id"])[1]

    def resolve_route(self, function: str, local_loaded: Optional[bool] = True) -> Tuple[Optional[str], str]:
        """Where a call of the function goes right now: (provider id, or None for the local engine, and how it got there: "direct", "primary", "swap",
        "fallback", "refused" or "local"). `local_loaded` False means no model is loaded in the local engine."""
        if function == "executor" and os.environ.get(PROGRAM_ENV) == "1":
            pid, via = self.resolve_route("external", True)      # an agent that answers a program outside TaDaMoo: Models > Other programs
            if pid is not None:
                return pid, via
        data = self.load()
        assignments = data.get("assignments") or {}
        raw = dict.get(assignments, function) or ""
        pid = assignments.get(function) or None
        if pid and TYPES.get((self._find(data, pid) or {}).get("type") or "", {}).get("this_server"):
            return None, "here"                                     # the provider "this server" is the loaded model, loaded for the function when needed
        follows = raw == PRIMARY or (not raw and self.default_primary() and not functions.direct(function))
        base = (self.primary() if follows else "" if raw == LOCAL_EXPLICIT else raw) or None
        via = "local" if not pid else "swap" if pid != base else "primary" if follows else "direct"
        if pid and not self.check(function, pid)[0]:
            pid, via = None, "refused"                              # not allowed: the call goes on to the local engine, as `fallback_chain` says
        if pid is None and local_loaded is False and not functions.direct(function):
            target = self.fallback_target(function)
            if target:
                return target, "fallback"
        return pid, via

    # -- what a route may be ----------------------------------------------------------------------------

    def check(self, function: str, pid: Optional[str], consent: Optional[Dict[str, bool]] = None) -> Tuple[bool, str]:
        """Whether the function may use this provider, and if not, why. No provider is always fine: it is the loaded model. `consent` is the
        consent to judge by when it is not the saved one (a change being checked before it is saved)."""
        spec = functions.spec(function)
        if pid == PRIMARY:
            pid = self.primary()                                    # a function that follows the Primary model is judged by what it is now
        if not pid or pid == LOCAL_EXPLICIT:
            return True, ""
        swap = self._read_swap()
        if swap is not None and pid == swap["pid"]:
            return True, ""                                         # the person's yes for the swap stands in for the consent, while it lasts
        prov = self._find(self.load(), pid)
        if prov is None:
            return False, f"there is no provider {pid!r}"
        api = TYPES.get(prov.get("type") or "", {}).get("api", "")
        if spec["kind"] == "chat":
            if api not in CHAT_APIS and not (api == "cli" and not spec.get("tools")):
                return False, f"{prov.get('name') or pid} cannot hold a conversation" + (" with tools" if api == "cli" else "")
        elif api not in CHAT_APIS and api != "judge" and api != "cli":
            return False, f"{prov.get('name') or pid} cannot judge"
        if spec.get("data") == "personal" and not is_local(prov, self.local_hosts) and not (self.consent() if consent is None else consent).get(function):
            return False, (f"{spec['label']} handles your personal data and {prov.get('name') or pid} is outside this PC: "
                           "say yes for this function first")
        return True, ""

    def assign_checked(self, function: str, pid: Optional[str]) -> Dict[str, Any]:
        ok, why = self.check(function, pid)
        if not ok:
            raise ValueError(why)
        return self.assign(function, pid or None)

    def fallback_chain(self, function: str) -> List[Optional[str]]:
        """The providers to try in order: the chosen one and then only routes that are as local or more (the loaded model last)."""
        data = self.load()
        first = (data.get("assignments") or {}).get(function) or None
        chain: List[Optional[str]] = [first]
        if first and not is_local(self._find(data, first), self.local_hosts) and not functions.direct(function):
            chain.append(None)                                      # the loaded model is always at least as local
        return chain

    def import_shared(self, source: str | Path) -> Dict[str, Any]:
        """Copies the providers and the choices of another registry once. Nothing is linked: the two files go their own way."""
        source = Path(source)
        marker = str(source.resolve())
        if marker in self.imported():
            return {"imported": 0, "already": True}
        try:
            other = json.loads(source.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ValueError(f"that registry cannot be read: {exc}") from None
        data = self.load()
        have = {p["id"] for p in data["providers"]}
        added, remap = 0, {}
        for prov in other.get("providers", []):
            if not isinstance(prov, dict) or prov.get("type") not in TYPES:
                continue
            new = copy.deepcopy(prov)
            new.pop("key_ref", None)
            pid = new.get("id") or prov["type"]
            while pid in have:
                pid += "-2"
            remap[prov.get("id")] = new["id"] = pid
            have.add(pid)
            data["providers"].append(new)
            added += 1
        for consumer, old in (other.get("assignments") or {}).items():
            if consumer in functions.FUNCTIONS and old in remap and not data["assignments"].get(consumer):
                data["assignments"][consumer] = remap[old]
        data["imported"] = [*self.imported(), marker]
        self.save(data)
        return {"imported": added, "already": False}


class Ledger:
    """Tokens each provider used today, for the daily cap."""

    def __init__(self, path: str | Path | None = None, clock=time.time) -> None:
        self.path = Path(path) if path else data_dir() / "llm_usage.json"
        self.clock = clock
        self._lock = threading.Lock()

    def _today(self) -> str:
        return time.strftime("%Y-%m-%d", time.localtime(self.clock()))

    def _load(self) -> Dict[str, Any]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def used(self, pid: str) -> int:
        return int((self._load().get(self._today()) or {}).get(pid, 0))

    def record(self, pid: str, tokens: int) -> None:
        if not pid or tokens <= 0:
            return
        with self._lock:
            data = self._load()
            day = data.setdefault(self._today(), {})
            day[pid] = int(day.get(pid, 0)) + int(tokens)
            data = {k: v for k, v in data.items() if k == "@last" or k >= time.strftime("%Y-%m-%d", time.localtime(self.clock() - 14 * 86400))}
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data), encoding="utf-8")
            os.replace(tmp, self.path)

    def touch(self, pid: str) -> None:
        """The provider was asked now: the idle time of the ones that unload by themselves counts from here. It is kept next to the tokens, in the same file."""
        if not pid:
            return
        with self._lock:
            data = self._load()
            data.setdefault("@last", {})[pid] = self.clock()
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data), encoding="utf-8")
            os.replace(tmp, self.path)

    def last_used(self, pid: str) -> float:
        """When the provider was last asked (seconds since the epoch), 0 when never."""
        try:
            return float((self._load().get("@last") or {}).get(pid) or 0)
        except (TypeError, ValueError):
            return 0.0

    def over_cap(self, prov: Dict[str, Any]) -> Optional[str]:
        cap = int(prov.get("daily_token_cap") or 0)
        if cap and self.used(prov["id"]) >= cap:
            return f"{prov.get('name') or prov['id']} has used its {cap} tokens for today"
        return None
