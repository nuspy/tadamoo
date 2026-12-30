"""python tune.py <tag> <label> '<json overrides>' [long_tokens]: one load of a model with the profile's settings plus overrides, then the speed on three 900-token
answers (conversation, prose, code) and one 15k prompt, read from the engine's own log lines, and the plan lines of the start. Appends a line to results.jsonl."""
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, r"E:\Projects\basalt")
sys.path.insert(0, r"D:\TMP\modelcmp")
from serve import benchrun  # noqa: E402
benchrun.LOAD_TIMEOUT_S = 5400
import pass2 as p2  # noqa: E402
import modelcmp as mc  # noqa: E402

HERE = Path(__file__).resolve().parent


def _start(self):
    """Session.start, patient with a server that answers /health with a broken status line while it is still loading."""
    import http.client
    import os
    import subprocess
    import urllib.request
    exe = benchrun.ROOT / "bin" / "basalt.exe"
    log = open(self.log_path, "w", encoding="utf-8")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    t0 = time.time()
    self.proc = subprocess.Popen([str(exe), "serve", "--config", str(self.config_path), "--port", str(self.port)], stdout=log, stderr=subprocess.STDOUT, cwd=str(benchrun.ROOT), creationflags=flags)
    try:
        from serve.util.winjob import contain
        contain(self.proc)
    except Exception:  # noqa: BLE001
        pass
    while time.time() - t0 < benchrun.LOAD_TIMEOUT_S:
        if self.proc.poll() is not None:
            return False
        try:
            if json.load(urllib.request.urlopen(self.base + "/health", timeout=3)).get("loaded"):
                self.load_seconds = round(time.time() - t0, 1)
                return True
        except (OSError, ValueError, http.client.HTTPException):
            pass
        time.sleep(2)
    return False


benchrun.Session.start = _start
RX = re.compile(r"\[server\] s\d+ done\s+pp=(\d+)/(\d+)c\s+([\d.]+)s\s*(?:(\d+)t/s)?\s+tg=(\d+)\s+([\d.]+)t/s(?:\s+acc=(\d+)%)?")
PROMPTS = [("conv", "Write a long, friendly conversation between two old friends who meet by chance after twenty years, in at least 800 words."),
           ("prose", "Write an essay of at least 800 words on how the printing press changed Europe."),
           ("code", "Write a complete Python module of at least 150 lines that implements a small LRU cache with tests, with comments.")]
NOTHINK = {"enable_thinking": False}
PACKS = {t: p for t, p, _ in mc.CANDIDATES}
PACKS["qwen4-sc117-abliterated"] = r"D:/Modelli/basalt-extra/qwen4/Qwen4-35B-A3B-abliterated-NVFP4-SC117.basalt"

# what the saved profiles carry now (Machine Default), the starting point of every try
BASE = {"max-context": 262144, "kv": "int8", "spec": 7, "prefill": "auto", "resident-experts": True, "vram-reserve-mib": 1024, "ple-io": "direct", "pool-workers": 15,
        "max-running": 1, "side-slot": 31744, "expert-cache": "auto", "vram-elastic": True, "mmap-experts": False, "vision": "off"}


def plan_lines(text: str) -> list:
    keep = ("[server] ctx", "[server] kv", "[server] engine", "[server] plan", "[server] expert", "[server] vram", "[server] ram", "[server] side", "[server] drafter", "[server] spec",
            "[server] mem", "[server] cache", "[server] slot", "refus", "not fit", "error", "ERROR")
    return [l.strip()[:230] for l in text.splitlines() if any(l.lstrip().startswith(k) or k in l for k in keep)][:40]


def run(tag: str, label: str, overrides: dict, long_tokens: int = 0) -> dict:
    settings = {**BASE, **overrides}
    settings = {k: v for k, v in settings.items() if v is not None}
    s = benchrun.Session(PACKS[tag], settings, HERE, lambda: False)
    cfg = json.loads(s.config_path.read_text(encoding="utf-8"))
    for key in ("side-slot",):                                   # server options, not engine ones
        if key in cfg["engine"]:
            cfg["server"][key] = cfg["engine"].pop(key)
    s.config_path.write_text(json.dumps(cfg, indent=1), encoding="utf-8")
    row = {"tag": tag, "label": label, "settings": settings, "at": time.strftime("%Y-%m-%d %H:%M:%S")}
    t0 = time.time()
    try:
        if not s.start():
            row["error"] = "did not start"
            row["log"] = s.log_tail(12)
            return row
        row["load_s"] = s.load_seconds
        row["vram_after_load_mib"] = benchrun.vram_used_mib()
        time.sleep(3)
        for name, prompt in PROMPTS:
            s.post({"messages": [{"role": "user", "content": prompt}], "temperature": 0, "max_tokens": 900, "chat_template_kwargs": NOTHINK}, timeout=3600)
        s.post({"messages": [{"role": "user", "content": p2.haystack(15000, 0.5, "111-A1111", 7) + "\n\nSay only the word ok."}], "temperature": 0, "max_tokens": 8, "chat_template_kwargs": NOTHINK}, timeout=3600)
        if long_tokens:
            code = "764-Q9921"
            body = {"messages": [{"role": "user", "content": p2.haystack(long_tokens, 0.5, code, 11) + "\n\nWhat is the access code written in the text? Answer with the code only."}],
                    "temperature": 0, "max_tokens": 1500, "chat_template_kwargs": NOTHINK}
            t1 = time.time()
            got = (s.post(body, timeout=7200)["choices"][0]["message"].get("content") or "")
            row["long"] = {"tokens": long_tokens, "ok": code in got, "seconds": round(time.time() - t1, 1)}
        time.sleep(2)
        text = s.log_path.read_text(encoding="utf-8", errors="replace")
        rows = [(int(m.group(1)), int(m.group(2)), int(m.group(4) or 0), int(m.group(5)), float(m.group(6)), int(m.group(7)) if m.group(7) else None) for m in RX.finditer(text)]
        nine = [r for r in rows if r[3] >= 600][:3] if not long_tokens else [r for r in rows if r[3] >= 600][:3]
        row["decode"] = {n: r[4] for (n, _), r in zip(PROMPTS, nine)}
        row["accept_pct"] = {n: r[5] for (n, _), r in zip(PROMPTS, nine)}
        pre = [r[2] for r in rows if r[0] >= 10000 and r[1] == 0 and r[2]]
        row["prefill_tok_s"] = pre[0] if pre else None
        row["median_decode"] = sorted(row["decode"].values())[len(row["decode"]) // 2] if row["decode"] else None
        row["vram_peak_mib"] = benchrun.vram_used_mib()
        row["plan"] = plan_lines(text)
    except Exception as e:  # noqa: BLE001
        row["error"] = f"{type(e).__name__}: {e}"
        row["log"] = s.log_tail(12)
    finally:
        s.stop()
        row["seconds"] = round(time.time() - t0, 1)
    return row


if __name__ == "__main__":
    tag, label = sys.argv[1], sys.argv[2]
    over = json.loads(sys.argv[3]) if len(sys.argv) > 3 else {}
    long_tokens = int(sys.argv[4]) if len(sys.argv) > 4 else 0
    r = run(tag, label, over, long_tokens)
    with open(HERE / "results.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(json.dumps({k: v for k, v in r.items() if k not in ("plan", "settings", "log")}, ensure_ascii=False))
    for l in r.get("plan", [])[:25]:
        print("   ", l)
    if r.get("log"):
        print(r["log"])
