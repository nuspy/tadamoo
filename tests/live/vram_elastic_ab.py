"""Live test of the elastic VRAM (the VRAM arbiter), run on a real engine binary and judged by itself.

  python tests/live/vram_elastic_ab.py --engine BIN [--engine BIN ...] --model FILE.basalt [--out DIR]

Each binary is started the way the server starts it (--serve, TaDaMoo's settings) and driven over its own protocol:
  start      the elastic KV is on beside --vram-elastic (INFO elastic_kv_ceiling) and VRAM can be lent
  lend       `VRAM 8192`: the reply names what was lent and what could be, and the card keeps 8 GiB free
  kv_in_lend a long prompt during the lend: it runs, and the KV it grows never takes the lent VRAM
  borrower   another process takes 7 GiB of the lent VRAM, and a request still runs
  give_back  `VRAM`: the reserve is the start's again and the expert cache is back to its size
  sleep      SLEEP gives the cache's VRAM back, WAKE brings it, and a request runs
  regrow     a start while another process holds 6 GiB leaves the cache's tail unmapped; once that VRAM frees, the
             idle engine maps it back by itself
With more than one --engine the table compares them: a later binary must pass every step an earlier one passes.
The results go to <out>/vram_elastic_ab.json. The GPU must be free (no other model loaded)."""
from __future__ import annotations

import argparse
import ctypes  # noqa: F401  (the borrower process uses it)
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CUDART = next((p for p in sorted(Path(os.environ.get("CUDA_PATH", r"C:\Program Files\NVIDIA GPU Computing Toolkit\CUDA\v13.4"))
                                  .joinpath("bin").rglob("cudart64_*.dll")) if "arm64" not in p.parts), None)
SETTINGS = ["--max-context", "131072", "--kv", "q4_0", "--prefill", "auto", "--spec", "7", "--expert-cache", "auto",
            "--resident-experts", "--vram-elastic", "--vram-reserve-mib", "1024", "--ple-io", "direct", "--pool-workers", "15"]
LEND_MIB = 8192
TOKENIZE = None           # the model file's own tokenizer (set in main): the pre-merge engine does not tokenize this pack
MARGIN_MIB = 384          # nvidia-smi's figure against the engine's own, and the driver's own small allocations


def free_mib() -> int:
    out = subprocess.run(["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
                         capture_output=True, text=True, timeout=30).stdout.strip().splitlines()[0]
    return int(out)


class Borrower:
    """Another program holding `mib` of VRAM until close()."""
    CODE = ("import ctypes,sys\n"
            "c=ctypes.CDLL(sys.argv[1]);p=ctypes.c_void_p();n=int(sys.argv[2])<<20\n"
            "r=c.cudaMalloc(ctypes.byref(p),ctypes.c_size_t(n))\n"
            "r=r or c.cudaMemset(p,0,ctypes.c_size_t(n)) or c.cudaDeviceSynchronize()\n"
            "print('held' if r==0 else 'failed %d'%r,flush=True)\nsys.stdin.read()\n")

    def __init__(self, mib: int):
        self.p = subprocess.Popen([sys.executable, "-c", self.CODE, str(CUDART), str(mib)], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, text=True)
        self.ok = (self.p.stdout.readline().strip() == "held")

    def close(self):
        try:
            self.p.stdin.close()
        except OSError:
            pass
        self.p.wait(timeout=60)


class Engine:
    def __init__(self, binary: str, model: str, log: Path):
        self.log = open(log, "w", encoding="utf-8", errors="replace")
        self.err_lines: list[str] = []
        self.p = subprocess.Popen([binary, "--serve", "--model", model, *SETTINGS], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
                                  errors="replace", cwd=str(ROOT))
        threading.Thread(target=self._stderr, daemon=True).start()
        self.info: dict[str, str] = {}
        while True:
            line = self.p.stdout.readline()
            if not line:
                raise RuntimeError("the engine ended before READY: " + " | ".join(self.err_lines[-5:]))
            self.log.write("OUT " + line)
            if line.startswith("INFO "):
                self.info.update(kv(line))
            if line.startswith("READY"):
                break

    def _stderr(self):
        for line in self.p.stderr:
            self.err_lines.append(line.rstrip())
            self.log.write("ERR " + line)
            self.log.flush()

    def send(self, text: str):
        self.p.stdin.write(text)
        self.p.stdin.flush()

    def reply(self, *starts: str, timeout: float = 900.0) -> str:
        t0 = time.time()
        while time.time() - t0 < timeout:
            line = self.p.stdout.readline()
            if not line:
                raise RuntimeError("the engine ended: " + " | ".join(self.err_lines[-5:]))
            self.log.write("OUT " + line)
            if line.startswith("INFO "):
                self.info.update(kv(line))
            if line.startswith(starts) or line.startswith("ERR"):
                return line.strip()
        raise TimeoutError(starts)

    def gent(self, text: str, max_new: int = 16) -> str:
        self.send(f"GEN {max_new} {','.join(str(i) for i in TOKENIZE(text))}\n")
        return self.reply("DONE")

    def command(self, line: str) -> str:
        self.send(line + "\n")
        return self.reply("VRAM")   # VRAM, SLEEP and WAKE all answer with a VRAM line

    def close(self):
        try:
            self.send("QUIT\n")
            self.p.wait(timeout=60)
        except Exception:                                   # a dead or stuck engine is ended either way
            self.p.kill()
        self.log.close()


def kv(line: str) -> dict[str, str]:
    return dict(m.groups() for m in re.finditer(r"(\w+)=(\S+)", line))


def long_text(chars: int) -> str:
    out, n = [], 0
    for f in sorted((ROOT / "docs").rglob("*.md")):
        t = f.read_text(encoding="utf-8", errors="replace")
        out.append(t)
        n += len(t)
        if n >= chars:
            break
    return "".join(out)[:chars] + "\n\nSummarise the text above in one line."


def run_binary(binary: str, model: str, out: Path) -> dict:
    name = Path(binary).parent.name + "/" + Path(binary).name
    res: dict[str, dict] = {}

    def step(key, ok, **facts):
        res[key] = {"pass": bool(ok), **facts}
        print(f"  {key:11s} {'PASS' if ok else 'FAIL'}  {json.dumps(facts, ensure_ascii=False)[:300]}", flush=True)

    print(f"== {name}", flush=True)
    e = Engine(binary, model, out / (Path(binary).parent.name + "_engine.log"))
    try:
        slots0 = int(e.info.get("expert_slots", 0) or 0)
        elastic_kv = next((l for l in e.err_lines if "elastic KV:" in l and "cells backed" in l), None)
        step("start", e.info.get("vram_elastic") == "1" and elastic_kv is not None,
             vram_elastic=e.info.get("vram_elastic"), elastic_kv=(elastic_kv or "")[:160], expert_slots=slots0)
        r = e.gent("Say hello in one word.")
        step("short", r.startswith("DONE"), reply=r[:120])
        r = e.command(f"VRAM {LEND_MIB}")
        f = kv(r)
        free = free_mib()
        step("lend", r.startswith("VRAM ") and int(f.get("reserve_mib", 0)) == LEND_MIB and "lent_mib" in f and
             "reserve_max_mib" in f and "capped" in f and free >= LEND_MIB - MARGIN_MIB,
             reply=r[:400], free_mib=free)
        r = e.gent(long_text(170_000), max_new=8)
        free = free_mib()
        step("kv_in_lend", r.startswith("DONE") and free >= LEND_MIB - MARGIN_MIB, reply=r[:160], free_mib=free)
        b = Borrower(LEND_MIB - 1024)
        r = e.gent("Name a colour.") if b.ok else "borrower failed"
        step("borrower", b.ok and r.startswith("DONE"), reply=r[:120], free_mib=free_mib())
        b.close()
        r = e.command("VRAM")
        f = kv(r)
        slots = int(f.get("expert_slots", 0) or 0)
        step("give_back", r.startswith("VRAM ") and int(f.get("reserve_mib", -1)) == 1024 and f.get("lent_mib", "0") == "0" and
             slots >= int(slots0 * 0.95), reply=r[:400], expert_slots=slots, expert_slots_start=slots0)
        r1 = e.command("SLEEP")
        free_sleep = free_mib()
        time.sleep(60)                                     # asleep and idle past the regrow's 45 s: the VRAM stays given away
        free_later = free_mib()
        step("stays_asleep", free_later >= free_sleep - MARGIN_MIB, free_mib_asleep=free_sleep, free_mib_60s_later=free_later)
        r2 = e.command("WAKE")
        r3 = e.gent("Say yes.")
        step("sleep", r1.startswith("VRAM") and r2.startswith("VRAM") and r3.startswith("DONE") and free_sleep > 20000,
             sleep=r1[:200], wake=r2[:200], free_mib_asleep=free_sleep, after=r3[:100])
    finally:
        e.close()
    # the regrow: a start short of VRAM, then the VRAM frees while the engine is idle
    b = Borrower(6144)
    e = None
    try:
        e = Engine(binary, model, out / (Path(binary).parent.name + "_regrow.log"))
        slots_short = int(e.info.get("expert_slots", 0) or 0)
        b.close()
        grew = None
        t0 = time.time()
        while time.time() - t0 < 150 and grew is None:
            time.sleep(5)
            grew = next((l for l in e.err_lines if "grew by" in l), None)
        step("regrow", grew is not None, expert_slots_at_start=slots_short, line=(grew or "")[:200],
             seconds=round(time.time() - t0))
    except Exception as exc:                               # a start that refuses the short VRAM is a fail, said
        step("regrow", False, error=str(exc)[:300])
    finally:
        b.close() if b.p.poll() is None else None
        if e is not None:
            e.close()
    return {"binary": binary, "steps": res}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--engine", action="append", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--out", default=str(Path(os.environ.get("LIVE_OUT", "D:/tmp/live_vram"))))
    ap.add_argument("--engine-args", default="", help="more engine flags for every binary, as one string "
                    "(the server's, e.g. \"--max-running 2 --side-context 32000\")")
    a = ap.parse_args()
    SETTINGS.extend(a.engine_args.split())
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    if CUDART is None:
        sys.exit("no cudart64_*.dll under CUDA_PATH: the borrower needs it")
    if free_mib() < 28000:
        sys.exit(f"the GPU is not free ({free_mib()} MiB free): unload the other model first")
    global TOKENIZE
    sys.path.insert(0, str(ROOT / "tools"))
    sys.path.insert(0, str(ROOT))
    import ppl_gate
    cache: dict[str, list[int]] = {}

    def tokenize(text: str) -> list[int]:
        if text not in cache:
            cache[text] = ppl_gate.tokenize_text(a.model, text)[0]
        return cache[text]
    TOKENIZE = tokenize
    results = [run_binary(b, a.model, out) for b in a.engine]
    (out / "vram_elastic_ab.json").write_text(json.dumps(results, indent=1), encoding="utf-8")
    bad = 0
    if len(results) > 1:
        print("\nstep        " + "  ".join(Path(r["binary"]).parent.name[:14].ljust(14) for r in results))
        for key in results[0]["steps"]:
            row = [r["steps"].get(key, {}).get("pass") for r in results]
            print(f"{key:11s} " + "  ".join(("PASS" if p else "FAIL").ljust(14) for p in row))
            if row[0] and not all(row[1:]):
                bad += 1
    else:
        bad = sum(not s["pass"] for s in results[0]["steps"].values())
    print(f"\n{'OK' if bad == 0 else str(bad) + ' step(s) worse'}: {out / 'vram_elastic_ab.json'}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
