"""Live speed comparison of engine binaries on the same pack and settings, judged by itself.

  python tests/live/speed_ab.py --engine OLD --engine NEW --model FILE.basalt [--runs 3] [--out DIR]

Each binary generates from the bench prompts with TaDaMoo's settings: the prompt read on prefill.ids (16,672 tokens)
and the decode on conv.ids (512 new tokens), at --spec 2 (deterministic) and --spec 7 (the real setting), `runs` times
each, alternating the binaries so the card's warmth is shared. The figures are the engine's own "decode" and "prefill"
lines. A later binary passes when its medians are at least 97% of the first binary's (the run-to-run spread). The GPU
power limit is written with the numbers. Results: <out>/speed_ab.json."""
from __future__ import annotations

import argparse
import json
import re
import statistics
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FLAGS = ["--max-context", "32768", "--kv", "q4_0", "--expert-cache", "auto", "--prefill", "auto", "--resident-experts", "--greedy",
         "--ple-io", "direct", "--pool-workers", "15"]


def one(binary: str, model: str, prompt: str, max_new: int, spec: int) -> dict:
    cmd = [binary, "--model", model, "--tokens-file", str(ROOT / "data" / "bench" / f"{prompt}.ids"),
           "--max-new", str(max_new), "--spec", str(spec), *FLAGS]
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=str(ROOT), timeout=3600)
    dec = re.search(r"^decode\s+(\d+) tokens in ([\d.]+) ms", p.stdout, re.M)
    pre = re.search(r"^prefill\s+(\d+) tokens in ([\d.]+) ms", p.stdout, re.M)
    if p.returncode != 0 or dec is None or pre is None:
        return {"rc": p.returncode or 1, "error": (p.stderr or p.stdout)[-400:]}
    n, dm = int(dec.group(1)), float(dec.group(2))
    pn, pm = int(pre.group(1)), float(pre.group(2))
    return {"rc": 0, "prompt_tok_s": pn / (pm / 1000.0), "decode_tok_s": n / (dm / 1000.0) if dm else 0.0, "tokens": n}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--engine", action="append", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--out", default="D:/tmp/live_speed")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    power = subprocess.run(["nvidia-smi", "--query-gpu=name,power.limit", "--format=csv,noheader"], capture_output=True,
                           text=True).stdout.strip()
    cases = [("prompt read", "prefill", 16, 2, "prompt_tok_s"), ("decode spec 2", "conv", 512, 2, "decode_tok_s"),
             ("decode spec 7", "conv", 512, 7, "decode_tok_s")]
    res: dict[str, dict[str, list[float]]] = {e: {c[0]: [] for c in cases} for e in a.engine}
    errors = []
    for _ in range(a.runs):
        for name, prompt, max_new, spec, key in cases:
            for e in a.engine:
                r = one(e, a.model, prompt, max_new, spec)
                if r["rc"] != 0:
                    errors.append({"engine": e, "case": name, **r})
                    continue
                res[e][name].append(r[key])
                print(f"  {Path(e).parent.name:12s} {name:14s} {r[key]:8.1f} tok/s", flush=True)
    med = {e: {c: (statistics.median(v) if v else 0.0) for c, v in d.items()} for e, d in res.items()}
    print(f"\nGPU: {power}")
    print("case            " + "  ".join(Path(e).parent.name[:12].ljust(12) for e in a.engine))
    bad = len(errors)
    for name, *_ in cases:
        row = [med[e][name] for e in a.engine]
        print(f"{name:15s} " + "  ".join(f"{v:8.1f}".ljust(12) for v in row))
        if row[0] > 0 and any(v < 0.97 * row[0] for v in row[1:]):
            bad += 1
    (out / "speed_ab.json").write_text(json.dumps({"gpu": power, "runs": res, "median": med, "errors": errors}, indent=1),
                                       encoding="utf-8")
    print(f"\n{'OK' if bad == 0 else str(bad) + ' case(s) slower or failed'}: {out / 'speed_ab.json'}")
    return bad


if __name__ == "__main__":
    sys.exit(main())
