"""Live test of the side slot (the technical session) on a real model, run on its own server and judged by itself.

  python tests/live/side_slot_gpu.py --engine bin/basalt.exe --model MODEL.basalt [--kv int8] [--side 16384] [--port 7252]

The server is started on its own ports with its own data folders, so a running TaDaMoo is not touched. Steps:
  S1  the load names a side slot of the size asked
  S2  a short call with cache_slot "side" is served by the side slot, three times
  S3  short side calls beside a long answer of an ordinary slot are served by the side slot and none of them waits for that answer
  S4  a call that does not fit the side slot: "side" is served by an ordinary slot, "side_only" is refused (400)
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
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def post(base: str, body: dict, timeout: float = 600.0) -> tuple[dict, float]:
    req = urllib.request.Request(base + "/v1/chat/completions", json.dumps(body).encode(),
                                 {"Content-Type": "application/json", "User-Agent": "TaDaMoo-live-test", "Origin": base})
    t = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r), time.time() - t


def call(base: str, text: str, slot: str | None, max_tokens: int = 16) -> tuple[dict, float]:
    body = {"model": "live", "messages": [{"role": "user", "content": text}], "max_tokens": max_tokens, "temperature": 0, "stream": False,
            "reasoning_effort": "none"}
    if slot:
        body.update({"cache_slot": slot, "side_use": "live_test"})
    return post(base, body)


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
    ap.add_argument("--side", type=int, default=16384)
    ap.add_argument("--context", type=int, default=131072)
    ap.add_argument("--port", type=int, default=7252)
    a = ap.parse_args()
    work = Path(tempfile.mkdtemp(prefix="side_slot_gpu_"))
    cfg = {"version": 2, "models": [{"model": a.model.replace("\\", "/"), "vision": "off", "grammar": True, "media-cache": False}],
           "engine": {"vision": "off", "grammar": True, "max-context": a.context, "kv": a.kv, "max-running": 2},
           "server": {"port": a.port, "listen-first": True, "side-slot": a.side}}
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
        time.sleep(3)   # the lines that follow the ready line
        text = (work / "server.log").read_text(encoding="utf-8", errors="replace")
        side = f"of {a.side} tokens for the short calls" in text
        step("S1", side, f"load names a technical session of {a.side} tokens" if side else "no technical session in the load lines, see " + str(work / "server.log"))
        if not side:
            return failed
        time.sleep(20)   # the first load measures the model's speed before it takes requests
        got = [call(base, "Say OK in one word.", "side") for _ in range(3)]
        step("S2", all(d.get("cache_slot") == "side" for d, _ in got), "slots " + ",".join(str(d.get("cache_slot")) for d, _ in got))
        done: dict = {}
        thread = threading.Thread(target=lambda: done.update(zip(("d", "t"), call(base, "Write a 600-word essay about the printing press.", None, 700))))
        thread.start()
        time.sleep(2.0)
        side_calls = [call(base, "Reply with the single word: yes", "side") for _ in range(4)]
        thread.join()
        main_seconds = done["t"]
        waits = [t for _, t in side_calls]
        step("S3", all(d.get("cache_slot") == "side" for d, _ in side_calls) and max(waits) < main_seconds / 2,
             f"side calls {', '.join(f'{t:.2f}s' for t in waits)} beside an ordinary answer of {main_seconds:.2f}s")
        big = "word " * (a.side + 2000)
        d, _ = call(base, big, "side", 8)
        try:
            call(base, big, "side_only", 8)
            code = 200
        except urllib.error.HTTPError as e:
            code = e.code
        step("S4", d.get("cache_slot") == "main" and code == 400, f"side: {d.get('cache_slot')}, side_only: HTTP {code}")
    finally:
        stop(proc)
        log.close()
    return failed


if __name__ == "__main__":
    sys.exit(main())
