"""Live test of the LoRA fusion on the real packs, run on real engine binaries and judged by itself.

  python tests/live/lora_gpu.py --engine BIN [--before BIN] --model IQ4_XS.basalt --iq3s-pack GSQ-RCO-IQ3_S.basalt [--out DIR]

The adapters are generated from the packs' own tensor shapes (tools/convert/gen_test_adapters.py), never by hand. Every
run is greedy with the user's real engine flags; the identity checks use --spec 2 (--spec 7 is not deterministic run to
run). Steps:
  P1   (with --before) the binary before against this one, no adapter: the same tokens, or the numerics changed (said)
  P2b  a null adapter on the one Q8_0 tensor of the IQ3_S pack: the same tokens as no adapter, and "+0.0 MiB"
  P3b  an adapter at +1 and -1 together: the same tokens as the null adapter on the same 300 tensors
  P4   a real adapter twice: the same tokens both times, and other tokens than the null adapter's
  P6   the load line "lora: N tensors fused, +X MiB" with the 300 tensors
  P7   adapters that cover only attn_q/attn_v or only attn_qkv, a long prompt, --spec 7: the engine answers in full
  P8a  an adapter that touches a router tensor, --no-lora-partial: refused before the model opens
  P8b  the same adapter without it: a warning, and the engine answers
  P9   the null adapter on all 300 tensors, the four bench prompts: reported (a non-Q8_0 pack rounds differently)
The results go to <out>/lora_gpu.json; the exit code is the count of failed steps."""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FLAGS = ["--kv", "q4_0", "--expert-cache", "auto", "--prefill", "auto", "--resident-experts", "--greedy"]
PROMPTS = {k: ROOT / "data" / "bench" / f"{k}.ids" for k in ("conv", "prefill", "prose", "struct")}


def run(binary: str, model: str, extra: list[str], prompt: str = "prose", spec: int = 2, max_new: int = 64,
        log: Path | None = None) -> dict:
    cmd = [binary, "--model", model, "--tokens-file", str(PROMPTS[prompt]), "--max-new", str(max_new),
           "--spec", str(spec), "--max-context", "32768", *FLAGS, *extra]
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=str(ROOT), timeout=3600)
    if log is not None:
        with open(log, "a", encoding="utf-8") as f:
            f.write("$ " + " ".join(cmd) + f"\n[rc {p.returncode}]\n" + p.stderr + "\n")
    out = re.search(r"^output\s*:\s*([\d ]*)$", p.stdout, re.M)   # the generated ids, one line
    ids = [int(x) for x in out.group(1).split()] if out else []
    fused = re.search(r"lora: (\d+) tensors fused, ([+-][\d.]+) MiB", p.stderr)
    return {"rc": p.returncode, "ids": ids, "err": p.stderr,
            "fused": (int(fused.group(1)), float(fused.group(2))) if fused else None}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--engine", required=True)
    ap.add_argument("--before", help="the engine binary to compare with, without an adapter (P1)")
    ap.add_argument("--model", required=True, help="the pack the user runs (IQ4_XS)")
    ap.add_argument("--iq3s-pack", required=True, help="the GSQ-RCO-IQ3_S pack (its one Q8_0 tensor, for P2b)")
    ap.add_argument("--out", default="D:/tmp/live_lora")
    a = ap.parse_args()
    out = Path(a.out)
    adapters = out / "adapters"
    adapters.mkdir(parents=True, exist_ok=True)
    log = out / "lora_gpu.log"
    log.write_text("", encoding="utf-8")
    if not (adapters / "ADAPTER_FULL.gguf").exists():
        g = subprocess.run([sys.executable, str(ROOT / "tools" / "convert" / "gen_test_adapters.py"), "--out-dir", str(adapters),
                            "--iq4xs-pack", a.model, "--iq3s-pack", a.iq3s_pack], capture_output=True, text=True)
        if g.returncode != 0:
            sys.exit("gen_test_adapters.py failed:\n" + g.stdout[-2000:] + g.stderr[-2000:])
    A = {p.stem: str(p) for p in adapters.glob("*.gguf")}
    res: dict[str, dict] = {}

    def step(key, ok, **facts):
        res[key] = {"pass": ok, **facts}
        mark = "PASS" if ok is True else "FAIL" if ok is False else "INFO"
        print(f"  {key:4s} {mark}  {json.dumps(facts, ensure_ascii=False)[:300]}", flush=True)

    E = a.engine
    if a.before:
        old, new = run(a.before, a.model, [], "conv", log=log), run(E, a.model, [], "conv", log=log)
        same = old["ids"] == new["ids"]
        step("P1", None if not same else True, same_tokens=same, first_difference=next(
            (i for i, (x, y) in enumerate(zip(old["ids"], new["ids"])) if x != y), None), rc=(old["rc"], new["rc"]))
    base = run(E, a.iq3s_pack, [], "conv", log=log)
    null1 = run(E, a.iq3s_pack, ["--lora", A["ADAPTER_NULL_Q8TENSOR"]], "conv", log=log)
    step("P2b", base["rc"] == 0 and null1["ids"] == base["ids"] and bool(base["ids"]) and null1["fused"] is not None
         and null1["fused"][1] == 0.0, tokens=len(base["ids"]), same=null1["ids"] == base["ids"], fused=null1["fused"])
    null = run(E, a.model, ["--lora", A["ADAPTER_NULL_FULL"]], log=log)
    pm = run(E, a.model, ["--lora-scaled", A["ADAPTER_FULL"] + ":1.0," + A["ADAPTER_FULL"] + ":-1.0"], log=log)
    step("P3b", null["rc"] == 0 and pm["ids"] == null["ids"] and bool(null["ids"]), same=pm["ids"] == null["ids"],
         fused=(null["fused"], pm["fused"]))
    f1 = run(E, a.model, ["--lora", A["ADAPTER_FULL"]], log=log)
    f2 = run(E, a.model, ["--lora", A["ADAPTER_FULL"]], log=log)
    step("P4", f1["rc"] == 0 and f1["ids"] == f2["ids"] and f1["ids"] != null["ids"],
         runs_equal=f1["ids"] == f2["ids"], differs_from_null=f1["ids"] != null["ids"])
    step("P6", null["fused"] is not None and null["fused"][0] == 300, fused=null["fused"])
    for key, adapter in (("P7qv", "ADAPTER_PARTIAL_QV"), ("P7qkv", "ADAPTER_PARTIAL_QKV")):
        r = run(E, a.model, ["--lora", A[adapter]], "prefill", spec=7, log=log)
        step(key, r["rc"] == 0 and len(r["ids"]) == 64, rc=r["rc"], tokens=len(r["ids"]))
    r = run(E, a.model, ["--lora", A["ADAPTER_MIXED"], "--no-lora-partial"], log=log)
    step("P8a", r["rc"] != 0 and "touches" in r["err"], rc=r["rc"],
         line=next((l for l in r["err"].splitlines() if "touches" in l), "")[:200])
    r = run(E, a.model, ["--lora", A["ADAPTER_MIXED"]], log=log)
    step("P8b", r["rc"] == 0 and "fusing the covered tensors only" in r["err"] and bool(r["ids"]), rc=r["rc"],
         tokens=len(r["ids"]))
    p9 = {}
    for k in PROMPTS:
        x, y = run(E, a.model, [], k, log=log), run(E, a.model, ["--lora", A["ADAPTER_NULL_FULL"]], k, log=log)
        p9[k] = x["ids"] == y["ids"]
    step("P9", None, same_tokens_by_prompt=p9)
    (out / "lora_gpu.json").write_text(json.dumps({"engine": E, "before": a.before, "steps": {
        k: {kk: vv for kk, vv in v.items()} for k, v in res.items()}}, indent=1), encoding="utf-8")
    bad = sum(1 for v in res.values() if v["pass"] is False)
    print(f"\n{'OK' if bad == 0 else str(bad) + ' step(s) failed'}: {out / 'lora_gpu.json'}")
    return bad


if __name__ == "__main__":
    sys.exit(main())
