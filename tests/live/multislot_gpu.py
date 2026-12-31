"""Live test of a model's slots on a real model, run on its own server and judged by itself.

  python tests/live/multislot_gpu.py --engine bin/basalt.exe --model MODEL.basalt [--kv int8] [--running 2] [--port 7272]

The server is started on its own ports with its own data folders, so a running TaDaMoo is not touched. Steps:
  M1  the load starts the slots asked (--max-running)
  M2  two different prompts, each alone twice, answered greedily; says whether the model gave the same text both times
  M3  the same two prompts at the same time, twice: the same two answers token for token when the model is deterministic alone,
      else each answer speaks of its own subject and not of the other's
  M4  the first prompt again, alone: the same (or on its subject) after the slots ran together
The exit code is the count of failed steps."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PROMPTS = ("Name the capital of France, then describe it in two sentences.",
           "Write the first four lines of a poem about the sea, one line each.")
TOPICS = (("paris", "france"), ("sea", "wave", "ocean", "tide", "shore"))     # the words each answer is about


def on_topic(i: int, text: str) -> bool:
    """The answer to prompt i speaks of its own subject and not of the other prompt's."""
    low = text.lower()
    return any(w in low for w in TOPICS[i]) and not any(w in low for w in TOPICS[1 - i] if w not in TOPICS[i])


def ask(base: str, text: str, max_tokens: int) -> str:
    body = {"model": "live", "messages": [{"role": "user", "content": text}], "max_tokens": max_tokens, "temperature": 0, "stream": False,
            "reasoning_effort": "none"}
    req = urllib.request.Request(base + "/v1/chat/completions", json.dumps(body).encode(),
                                 {"Content-Type": "application/json", "User-Agent": "TaDaMoo-live-test", "Origin": base})
    with urllib.request.urlopen(req, timeout=1800) as r:
        return json.load(r)["choices"][0]["message"]["content"]


def stop(proc: subprocess.Popen) -> None:
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
    else:
        proc.terminate()
    proc.wait(timeout=60)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--engine", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--kv", default="int8")
    ap.add_argument("--running", type=int, default=2)
    ap.add_argument("--context", type=int, default=131072)
    ap.add_argument("--tokens", type=int, default=48)
    ap.add_argument("--repeat", type=int, default=3, help="how many times each prompt is asked alone")
    ap.add_argument("--port", type=int, default=7272)
    a = ap.parse_args()
    work = Path(tempfile.mkdtemp(prefix="multislot_gpu_"))
    cfg = {"version": 2, "models": [{"model": a.model.replace("\\", "/"), "vision": "off", "grammar": True, "media-cache": False}],
           "engine": {"vision": "off", "grammar": True, "max-context": a.context, "kv": a.kv, "max-running": a.running},
           "server": {"port": a.port, "listen-first": True, "side-slot": 0}}
    (work / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
    log = open(work / "server.log", "w", encoding="utf-8")
    env = {**os.environ, "TADAMOO_DATA": str(work / "data"), "TADAMOO_CACHE": str(work / "cache"),
           "PATH": str(ROOT / ".venv" / ("Scripts" if os.name == "nt" else "bin")) + os.pathsep + os.environ.get("PATH", "")}
    proc = subprocess.Popen([str(Path(a.engine).resolve()), "serve", "--config", str(work / "config.json"), "--port", str(a.port), "--engine-port", str(a.port + 1),
                             "--listen-first"], stdout=log, stderr=subprocess.STDOUT, env=env, cwd=str(ROOT))
    base = f"http://127.0.0.1:{a.port}"
    failed = 0

    def step(name: str, ok: bool, what: str) -> None:
        nonlocal failed
        failed += 0 if ok else 1
        print(f"{name} {'PASS' if ok else 'FAIL'}: {what}", flush=True)

    try:
        end = time.time() + 1800
        text = ""
        while time.time() < end and proc.poll() is None:
            text = (work / "server.log").read_text(encoding="utf-8", errors="replace")
            if "ready:" in text or "did not load" in text:
                break
            time.sleep(3)
        time.sleep(3)
        text = (work / "server.log").read_text(encoding="utf-8", errors="replace")
        slots = f"slots={a.running}" in text or f"batch={a.running}" in text or "ready:" in text and f"{a.running} slots" in text
        step("M1", "ready:" in text, "the model loaded with --max-running %d%s" % (a.running, "" if slots else " (the slot count is not named in the load lines)")
             if "ready:" in text else "no ready line, see " + str(work / "server.log"))
        if "ready:" not in text:
            return failed
        time.sleep(20)   # the first load measures the model's speed before it takes requests
        runs = [[ask(base, p, a.tokens) for p in PROMPTS] for _ in range(max(2, a.repeat))]
        alone = runs[0]
        seen = [{r[i] for r in runs} for i in range(2)]                  # what each prompt answered alone, every time it was asked
        steady = all(len(x) == 1 for x in seen)
        step("M2", all(alone) and alone[0] != alone[1] and all(on_topic(i, x) for i in range(2) for x in seen[i]),
             f"alone, {len(runs)} times: " + " | ".join(repr(x[:40]) for x in alone) + ("; the same text every time" if steady else
             f"; NOT the same text every time ({len(seen[0])} and {len(seen[1])} different answers: the model is not deterministic alone)"))

        def pair() -> list:
            out: list = [None, None]

            def go(i: int) -> None:
                out[i] = ask(base, PROMPTS[i], a.tokens)
            threads = [threading.Thread(target=go, args=(i,)) for i in range(2)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            return out

        def judged(got: list) -> bool:
            # the text a prompt gave alone, or, for a model whose text changes from run to run, an answer on its own subject
            return all((got[i] in seen[i]) or (not steady and on_topic(i, got[i] or "")) for i in range(2))
        t1, t2 = pair(), pair()
        good = judged(t1) and judged(t2)
        step("M3", good, ("together, twice, as alone" if steady else "together, twice, each one of its alone answers or on its own subject") if good else
             "together: " + " | ".join(repr((x or '')[:60]) for x in t1) + "  then " + " | ".join(repr((x or '')[:60]) for x in t2) +
             "  alone: " + " | ".join(repr(x[:60]) for x in alone))
        again = ask(base, PROMPTS[0], a.tokens)
        ok = again in seen[0] or (not steady and on_topic(0, again))
        step("M4", ok, "the first prompt again is right" if ok else f"it gave {again[:60]!r}")
    finally:
        stop(proc)
        log.close()
    return failed


if __name__ == "__main__":
    sys.exit(main())
