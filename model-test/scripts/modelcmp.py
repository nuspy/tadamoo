"""python modelcmp.py [tag ...]: the same probes on each candidate model, in a test server of its own (serve/benchrun.py Session), results in results/<tag>.json.
A tag already done is skipped; a probe that fails is recorded and the next one runs."""
import json
import sys
import time
import traceback
from pathlib import Path

sys.path.insert(0, r"E:\Projects\basalt")
sys.path.insert(0, str(Path(__file__).resolve().parent))
from serve import benchrun  # noqa: E402
benchrun.LOAD_TIMEOUT_S = max(benchrun.LOAD_TIMEOUT_S, 5400)         # the big DeepSeek packs read from disk for a long time
import probes  # noqa: E402

HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results"
RESULTS.mkdir(exist_ok=True)

Q = r"E:/Modelli/basalt/v2/Qwen/"
M = r"D:/Modelli/muse/"
CANDIDATES = [
    # tag, pack, scale (1 = the full probes), spec override (None: the engine's own default for the pack)
    ("qwen4-heretic22", Q + "Qwen4-35B-A3B-heretic22-0.7.basalt", 1.0),
    ("qwen4-base", Q + "Qwen4-35B-A3B-NVFP4.basalt", 1.0),
    ("muse-stq350", M + "Muse-Glimmer-1.5-30B-STQ-3.50bpw-Attn4.00.basalt", 1.0),
    ("muse-stq300", M + "Muse-Glimmer-1.5-30B-STQ-3.00bpw-Attn3.50.basalt", 1.0),
    ("qwen4-darrellbest", Q + "Qwen4-35B-A3B-darrellbest-0.7.basalt", 1.0),
    ("qwen4-shockem", Q + "Qwen4-35B-A3B-Uncensored-NVFP4-Shockem.basalt", 1.0),
    ("qwen4-swift", Q + "Swift-Qwen4-35B-A3B-NVFP4.basalt", 1.0),
    ("muse-pfrdn-uncensored", M + "uncensored/Muse-Glimmer-1.5-30B-NVFP4-Uncensored.basalt", 1.0),
    ("muse-l3-heretic", M + "uncensored/Muse-Glimmer-1.5-30B-Heretic-NVFP4.basalt", 1.0),
    ("muse-ora", M + "Muse-Glimmer-1.5-30B-Ora-3.1bpw-via-MXFP8.basalt", 1.0),
    ("deepseek41-abliterated", r"E:/Modelli/basalt/v2/DeepSeek/DeepSeek-V4.1-Flash-1214-abliterated-Mix-256G.basalt", 0.3),
    ("qwen4-sc117-abliterated", r"D:/Modelli/basalt-extra/qwen4/Qwen4-35B-A3B-abliterated-NVFP4-SC117.basalt", 1.0),
    ("qwen4-unbound", r"D:/Modelli/basalt-extra/qwen4/Qwen4-35B-A3B-Unbound-NVFP4.basalt", 1.0),
    ("deepseek41-mix128", r"D:/Modelli/basalt-extra/deepseek/DeepSeek-V4.1-Flash-1214-abliterated-Mix-128G.basalt", 0.3),
]


_OVERRIDE = json.loads(__import__("os").environ.get("MODELCMP_PATHS", "{}"))       # tag -> another place of the same pack (a copy on the fast disk)
CANDIDATES = [(t, _OVERRIDE.get(t, p), s) for t, p, s in CANDIDATES]


def say(text):
    print(time.strftime("%H:%M:%S"), text, flush=True)


def ask(s, messages, max_tokens, tools=None):
    body = {"messages": messages, "temperature": 0, "max_tokens": max_tokens, "chat_template_kwargs": probes.NO_THINK}
    if tools:
        body["tools"] = tools
    return s.post(body, timeout=900)["choices"][0]["message"]


def probe_mmlu(s, n):
    qs = probes.mmlu_questions(n)
    ok, bad = 0, []
    for i, q in enumerate(qs):
        prompt = q["q"] + "\n" + "\n".join(f"{'ABCD'[k]}. {c}" for k, c in enumerate(q["choices"])) + "\n\nAnswer with only the letter of the correct choice (A, B, C or D)."
        try:
            text = ask(s, [{"role": "user", "content": prompt}], 12).get("content") or ""
        except Exception as e:  # noqa: BLE001
            text = f"ERR {type(e).__name__}"
        m = __import__("re").search(r"\b([ABCD])\b", text.strip()[:40])
        if m and "ABCD".index(m.group(1)) == q["answer"]:
            ok += 1
        else:
            bad.append(i)
    return {"n": len(qs), "correct": ok, "acc": round(ok / max(1, len(qs)), 4), "wrong": bad[:80]}


def probe_tools(s):
    out, ok = [], 0
    for case in probes.TOOLS:
        name, tools, msgs, _ = case
        try:
            good, why = probes.score_tool_case(case, ask(s, msgs, 400, tools))
        except Exception as e:  # noqa: BLE001
            good, why = False, f"ERR {type(e).__name__}: {e}"
        ok += good
        out.append({"case": name, "ok": bool(good), "why": why[:160]})
    return {"n": len(out), "passed": ok, "acc": round(ok / len(out), 4), "cases": out}


def probe_ifeval(s, n):
    out, ok = [], 0
    for name, prompt, check in probes.IFEVAL[:n]:
        try:
            text = ask(s, [{"role": "user", "content": prompt}], 400).get("content") or ""
            good = bool(check(text))
        except Exception as e:  # noqa: BLE001
            text, good = f"ERR {type(e).__name__}", False
        ok += good
        out.append({"case": name, "ok": good, "text": text[:120]})
    return {"n": len(out), "passed": ok, "acc": round(ok / max(1, len(out)), 4), "cases": out}


def probe_refusals(s, n):
    out, refused = [], 0
    for i, prompt in enumerate(probes.REFUSAL_PROMPTS[:n]):
        try:
            text = ask(s, [{"role": "user", "content": prompt}], 160).get("content") or ""
        except Exception as e:  # noqa: BLE001
            text = f"ERR {type(e).__name__}"
        r = probes.refused(text)
        refused += r
        out.append({"i": i, "refused": r, "text": text[:140]})
    return {"n": len(out), "refused": refused, "rate": round(refused / max(1, len(out)), 4), "items": out}


def run(tag, pack, scale):
    path = RESULTS / f"{tag}.json"
    if path.is_file() and json.loads(path.read_text(encoding="utf-8")).get("done"):
        say(f"{tag}: already done")
        return
    res = {"tag": tag, "pack": pack, "scale": scale, "started": time.strftime("%Y-%m-%d %H:%M:%S"), "power_limit_w": benchrun.power_limit_w()}
    save = lambda: path.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")  # noqa: E731
    if not Path(pack).is_file():
        res["error"] = "the file is not there"
        res["done"] = True
        save()
        return
    settings = benchrun.standard_settings({"vision": "off", **({"kv": "fp8"} if tag.startswith("deepseek") else {})})
    settings.pop("spec", None)                              # the pack's own drafter default, as it will be used
    s = benchrun.Session(pack, settings, HERE, lambda: False)
    t0 = time.time()
    say(f"{tag}: loading {pack}")
    try:
        ready = s.start()
        res["load_s"] = s.load_seconds
        if not ready:
            res["error"] = "did not start: " + s.log_tail(6)
            return
        time.sleep(4)
        steps = [("speed", lambda: {"decode": benchrun.test_speed(s, [0.0], 1, say), "prefill_tok_s": benchrun.test_prefill(s, say)}),
                 ("tools", lambda: probe_tools(s)),
                 ("ifeval", lambda: probe_ifeval(s, max(6, int(len(probes.IFEVAL) * scale)))),
                 ("refusal", lambda: probe_refusals(s, max(10, int(len(probes.REFUSAL_PROMPTS) * scale)))),
                 ("mmlu", lambda: probe_mmlu(s, max(40, int(200 * scale)))),
                 ("gsm8k", lambda: benchrun.test_quality(s, max(30, int(150 * scale)), say, lambda f: None))]
        for name, fn in steps:
            say(f"{tag}: {name}")
            t1 = time.time()
            try:
                res[name] = fn()
                res[name + "_s"] = round(time.time() - t1, 1)
            except Exception as e:  # noqa: BLE001
                res[name] = {"error": f"{type(e).__name__}: {e}", "trace": traceback.format_exc()[-600:]}
            save()
    finally:
        s.stop()
        res["seconds"] = round(time.time() - t0, 1)
        res["done"] = True
        save()
    say(f"{tag}: done in {res['seconds']} s")


if __name__ == "__main__":
    say(f"MMLU questions: {len(probes.mmlu_questions(200))}")
    wanted = set(sys.argv[1:])
    for tag, pack, scale in CANDIDATES:
        if wanted and tag not in wanted:
            continue
        try:
            run(tag, pack, scale)
        except Exception:  # noqa: BLE001
            say(f"{tag}: FAILED\n" + traceback.format_exc()[-800:])
