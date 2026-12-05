"""Live check that a request starts from a clean state, judged by itself.

  python tests/live/carryover_gpu.py --model FILE.basalt [--engine-bin bin/basalt.exe] [--out DIR] [--text FILE | --base B]

The engine writes its own base from `text` (tools/ppl_gate.py --write-base), then scores the same chunks twice in a
row (--repeat 2) under several expert-cache sizes (the auto one, a fixed one smaller than auto, a small one) and with
TaDaMoo's engine settings. The two passes are the same requests, so their per-token NLL must agree; the gate prints
the largest gap as "state carryover". A case passes at 0.01 nats or less (a few thousandths is the CPU tier's
rounding; a leaking state gives nats). --base takes a base already written (an engine without --ppl-write-base).
Results: <out>/carryover.json."""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LIMIT = 0.01
# TaDaMoo's engine settings (a conversation and the side slot, long context, elastic VRAM): the slots' path
TADAMOO = ["--max-context", "131072", "--kv", "q4_0", "--vram-reserve-mib", "1024", "--ple-io", "direct", "--pool-workers",
           "15", "--max-running", "2", "--side-context", "32000", "--vram-elastic"]
CASES = [("auto", []), ("cache 9000", ["--expert-cache", "9000"]), ("cache 512", ["--expert-cache", "512"]),
         ("TaDaMoo", TADAMOO)]


def gate(args: list[str], log: Path) -> str:
    cmd = [sys.executable, str(ROOT / "tools" / "ppl_gate.py"), *args]
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=str(ROOT),
                       timeout=3600, env={**os.environ, "PYTHONUTF8": "1"})
    log.write_text(p.stdout + "\n" + p.stderr, encoding="utf-8")
    if p.returncode != 0:
        raise RuntimeError(f"ppl_gate exit {p.returncode}: {(p.stderr or p.stdout)[-400:]}")
    return p.stdout


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--model", required=True)
    ap.add_argument("--engine-bin", default=str(ROOT / "bin" / ("basalt.exe" if sys.platform == "win32" else "basalt")))
    ap.add_argument("--architecture", default="qwen4exp")
    ap.add_argument("--text", default=str(ROOT / "README.md"))
    ap.add_argument("--base", help="a base already written: skip the write")
    ap.add_argument("--out", default="D:/tmp/live_carryover")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    common = ["--model", a.model, "--architecture", a.architecture, "--engine-bin", a.engine_bin]
    base = Path(a.base) if a.base else out / "base.kld"
    if not a.base:
        gate([*common, "--write-base", "--text", a.text, "--base", str(base), "--out", str(out / "write"), "--chunks", "3"],
             out / "write.log")
    results, failed = [], False
    for name, extra in CASES:
        d = out / name.replace(" ", "_")
        text = gate([*common, "--base", str(base), "--out", str(d), "--chunks", "2", "--repeat", "2", *extra],
                    out / f"{d.name}.log")
        m = re.search(r"state carryover across \d+ passes: max \|d nll\| ([\d.]+)", text)
        gap = float(m.group(1)) if m else None
        ok = gap is not None and gap <= LIMIT
        failed = failed or not ok
        results.append({"case": name, "carryover_nats": gap, "pass": ok})
        print(f"{'PASS' if ok else 'FAIL'}  {name:<11} carryover {gap if gap is not None else 'not reported'}")
    (out / "carryover.json").write_text(json.dumps({"engine": a.engine_bin, "model": a.model, "limit": LIMIT,
                                                    "cases": results}, indent=2), encoding="utf-8")
    print(f"{'FAIL' if failed else 'OK'}: {out / 'carryover.json'}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
