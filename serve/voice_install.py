"""Installs voice models and the Python environments they need without the interface, for the setup of the program: it runs this for the models the person ticked in
its window. It is the code the interface uses: the downloader (a plan, the files fixed to a commit and hashed) and serve/voice_engines_jobs.py (the environment of an
engine, made after its model). Progress goes to the output, one line at a time, for the setup's log. Exit code 0 when everything asked is there, 1 when something failed.

    python -m serve.voice_install --models cohere-transcribe-2-nano,xtts-v2 --accept-licenses
"""
from __future__ import annotations

import argparse
import os
import sys
import time

from serve import downloads, voice_catalog, voice_engines_jobs as jobs, voice_settings


def _say(text: str) -> None:
    print(text, flush=True)


def _download(model: str, dest: str, accept: bool) -> bool:
    try:
        p = downloads.plan(model, dest)
    except Exception as e:                                                          # noqa: BLE001 (told, then the run goes on with the next)
        _say(f"{model}: {e}")
        return False
    if not p["ok"]:
        _say(f"{model}: " + " ".join(x["text"] for x in p["problems"]))
        return False
    if p["remaining_bytes"] == 0:
        _say(f"{model}: already here")
        return True
    if not accept:
        _say(f"{model}: not downloaded, its license was not accepted")
        return False
    d = downloads.Downloader()
    d.start(model, dest, p["token"], True, True, noncommercial=bool(p["noncommercial"]))
    last = ""
    while d.running():
        s = d.status()
        line = f"{model}: {int(100 * s['bytes_done'] / max(s['bytes_total'], 1))}%"
        if line != last:
            _say(line)
            last = line
        time.sleep(5)
    s = d.status()
    if s["phase"] != "done":
        err = s.get("error") or {}
        _say(f"{model}: {s['phase']} {err.get('en', '')}")
        return False
    _say(f"{model}: done")
    return True


def _wait_for_environments() -> bool:
    """The environment of an engine starts by itself after its model: wait for those, and the ones queued behind."""
    seen = ""
    while True:
        s = jobs.INSTALLER.status()
        if s["phase"] != "running" and not s["waiting"]:
            break
        line = f"environment {s['engines']}: step {s['step_index']} of {s['steps_total']} {s['step'] or ''}"
        if line != seen:
            _say(line)
            seen = line
        time.sleep(3)
    s = jobs.INSTALLER.status()
    for w in s["warnings"]:
        _say("note: " + w)
    if s["phase"] == "failed":
        _say("environment failed: " + str(s["error"]))
        return False
    return True


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m serve.voice_install", description=__doc__.split("\n")[0])
    ap.add_argument("--models", default="", help="catalog ids, comma-separated")
    ap.add_argument("--engines", default="", help="environment ids to make besides the ones the models need, comma-separated")
    ap.add_argument("--accept-licenses", action="store_true", help="the person accepted the licenses of the models named")
    args = ap.parse_args(argv)
    dest = voice_settings.ensure_models_dir()
    os.makedirs(dest, exist_ok=True)
    ok = True
    used: dict[str, str] = {}                                   # service -> the first model of it that came down whole
    for model in [m.strip() for m in args.models.split(",") if m.strip()]:
        got = _download(model, dest, args.accept_licenses)
        ok = got and ok
        ok = _wait_for_environments() and ok
        entry = voice_catalog.find(model)
        if got and entry and entry["selectable"] and entry["service"] in ("stt", "tts"):
            used.setdefault(entry["service"], model)
    for service, model in used.items():                         # what was downloaded is what the voice uses, and it is on: dictation and speech work at the first start
        voice_settings.select(service, model)
        voice_settings.set_enabled(service, True)
        _say(f"{service}: {model} chosen and switched on")
    names = [e for e in args.engines.split(",") if e.strip()]
    if names:
        jobs.INSTALLER.start(names)
        ok = _wait_for_environments() and ok
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
