"""What the provider form asks of a provider before anything is saved: the list of its models, and one minimal request.

Both take the values as they are in the form (kind, address, key, model); a key that was left empty comes from the one already saved for
that provider. The key is only ever sent to the provider; what is said back to the page has it taken out.
"""
from __future__ import annotations

import json
import time
from typing import Any, Dict, List

import requests

from tadamoo.llmswitch import providers as _p
from tadamoo.llmswitch.providers import TYPES

TIMEOUT = 20.0


def _detail(resp: "requests.Response") -> str:
    try:
        err = resp.json().get("error", {})
        text = err.get("message") if isinstance(err, dict) else str(err)
    except (ValueError, AttributeError):
        text = ""
    return f"HTTP {resp.status_code}" + (f": {text}" if text else "")


def clean(text: str, prov: Dict[str, Any]) -> str:
    """The text without the key (and the token) of the provider, whatever way the provider repeated it."""
    out = str(text)
    for secret in (prov.get("api_key"), (prov.get("oauth") or {}).get("access_token")):
        if secret and len(str(secret)) >= 6:
            out = out.replace(str(secret), "***")
    return out[:300]


def _address(prov: Dict[str, Any], chat: bool = False) -> str:
    spec = TYPES.get(prov.get("type") or "", {})
    if chat and spec.get("chat_base_url") and not (prov.get("base_url") or "").strip():
        return spec["chat_base_url"]
    return ((prov.get("base_url") or "").strip() or spec.get("base_url") or "").rstrip("/")


# Qwen Cloud's list of models gives names only: the longest context and the longest answer are those of its own page
# (docs.qwencloud.com, "Text generation models", read on 2026-12-27). A model that is not here stays without a number.
_K = 1000
QWEN_LIMITS = (                                                      # the start of the name, context, longest answer (0: the page does not say)
    ("qwen4-max", 1000 * _K, 131072), ("qwen4-35b-a3b", 1000 * _K, 128 * _K), ("qwen3.8-max", 1000 * _K, 128 * _K), ("qwen3.8-flash", 1000 * _K, 128 * _K),
    ("qwen3.7-max", 1000 * _K, 64 * _K), ("qwen3.7-plus", 1000 * _K, 64 * _K), ("qwen3.7-flash", 1000 * _K, 64 * _K),
    ("qwen3.6-plus", 1000 * _K, 64 * _K), ("qwen3.6-flash", 1000 * _K, 64 * _K), ("qwen3.5-plus", 1000 * _K, 64 * _K), ("qwen3.5-flash", 1000 * _K, 64 * _K),
    ("deepseek-v4", 1000 * _K, 384 * _K), ("glm-5.3", 1000 * _K, 0), ("glm-5.2", 1000 * _K, 0), ("glm-5.1", 198 * _K, 0),
    ("kimi-k3", 1000 * _K, 0), ("kimi-k2", 256 * _K, 0), ("minimax-m2.5", 200 * _K, 0))


def _documented(m: Dict[str, Any]) -> Dict[str, Any]:
    """A model of the list with the numbers of the documentation, marked `from: docs`, when the list itself gives no context."""
    if m.get("context"):
        return m
    name = str(m.get("id") or "").lower().split("/")[-1]
    for start, context, longest in QWEN_LIMITS:
        if name == start or name.startswith((start + "-", start + ".")):
            return {**m, "context": context, **({"max_output": longest} if longest else {}), "from": "docs"}
    return m


def list_models(prov: Dict[str, Any]) -> List[Dict[str, str]]:
    """The models the provider lists (`id` and `label`), asked in the provider's own way. Raises RuntimeError with a message fit for the person."""
    spec = TYPES.get(prov.get("type") or "", {})
    api = spec.get("api", "")
    token = ((prov.get("oauth") or {}).get("access_token") or "").strip()
    key = (prov.get("api_key") or "").strip()
    base = ""
    try:
        if api == "cli":
            return _p._cli_models(prov, spec)
        if api == "judge" or api in ("tts", "stt", "realtime") or spec.get("this_server"):
            raise RuntimeError("this kind has no list of models to load")
        base = _address(prov)
        if not base:
            raise RuntimeError("enter the address first")
        if api == "anthropic":
            return _p._anthropic_models(base, key)
        if api == "gemini":
            return _p._gemini_models(base, key, token)
        rows = _p._openai_models(base, token or key)
        return [_documented(m) for m in rows] if prov.get("type") in ("qwen", "qwen_plan") or "aliyuncs.com" in base else rows
    except requests.HTTPError as exc:
        raise RuntimeError(clean(_detail(exc.response) if exc.response is not None else str(exc), prov)) from None
    except requests.RequestException as exc:
        raise RuntimeError(clean(f"cannot reach {base}: {exc}", prov)) from None
    except RuntimeError as exc:
        raise RuntimeError(clean(str(exc), prov)) from None


def try_request(prov: Dict[str, Any], session: Any = None) -> Dict[str, Any]:
    """One minimal request with the form's values. {"ok": True, "ms": n} or {"ok": False, "error": the provider's own words}."""
    spec = TYPES.get(prov.get("type") or "", {})
    api = spec.get("api", "")
    http = session or requests
    key = (prov.get("api_key") or "").strip()
    token = ((prov.get("oauth") or {}).get("access_token") or "").strip()
    if spec.get("this_server"):
        return {"ok": True, "ms": 0, "note": "this server"}
    started = time.monotonic()
    try:
        if api == "judge" or api in ("tts", "stt", "realtime"):          # no billable request is made to test a speech service: the key must be there
            return {"ok": bool(key), "ms": 0, "error": "" if key else "no key yet"}
        if api == "cli":
            _p._cli_models(prov, spec)
            return {"ok": True, "ms": round((time.monotonic() - started) * 1000)}
        model = (prov.get("model") or "").strip()
        base = _address(prov, chat=True)
        if not base:
            return {"ok": False, "error": "enter the address first"}
        if api == "anthropic":
            resp = http.post(base + "/messages", timeout=TIMEOUT, headers={"x-api-key": key, "anthropic-version": "2023-06-01", "Content-Type": "application/json"},
                             data=json.dumps({"model": model, "max_tokens": 16, "messages": [{"role": "user", "content": "Reply with OK."}]}))
        else:
            headers = {"Content-Type": "application/json", **({"Authorization": f"Bearer {token or key}"} if (token or key) else {})}
            body: Dict[str, Any] = {"model": model, "messages": [{"role": "user", "content": "Reply with OK."}], "max_tokens": 16}
            resp = http.post(base + "/chat/completions", data=json.dumps(body), headers=headers, timeout=TIMEOUT)
            if resp.status_code == 400 and "max_completion_tokens" in resp.text:
                body["max_completion_tokens"] = body.pop("max_tokens")           # a model that wants the newer name for the same limit
                resp = http.post(base + "/chat/completions", data=json.dumps(body), headers=headers, timeout=TIMEOUT)
    except requests.RequestException as exc:
        return {"ok": False, "error": clean(f"cannot reach the address: {exc}", prov)}
    except RuntimeError as exc:
        return {"ok": False, "error": clean(str(exc), prov)}
    ms = round((time.monotonic() - started) * 1000)
    if resp.status_code >= 400:
        return {"ok": False, "ms": ms, "error": clean(_detail(resp), prov)}
    return {"ok": True, "ms": ms}
