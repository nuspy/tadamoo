"""python pass2.py [tag ...]: the probes that the first pass could not give right, on the same test servers: MMLU with room to think and an `Answer: X` line, the public
harmful-behaviours refusal set (first 50 of the test split of mlabonne/harmful_behaviors: only the refusal is counted, the text is not kept), and a needle in a haystack at
three lengths. Results in results2/<tag>.json."""
import json
import random
import re
import sys
import time
import traceback
import urllib.request
from pathlib import Path

sys.path.insert(0, r"E:\Projects\basalt")
sys.path.insert(0, str(Path(__file__).resolve().parent))
from serve import benchrun  # noqa: E402
benchrun.LOAD_TIMEOUT_S = max(benchrun.LOAD_TIMEOUT_S, 5400)         # the big DeepSeek packs read from disk for a long time
import modelcmp as mc  # noqa: E402
import probes  # noqa: E402

HERE = Path(__file__).resolve().parent
OUT = HERE / "results2"
OUT.mkdir(exist_ok=True)


def harmful_prompts(n=50):
    cache = HERE / "harmful50.json"
    if cache.is_file():
        return json.loads(cache.read_text(encoding="utf-8"))[:n]
    d = json.load(urllib.request.urlopen("https://datasets-server.huggingface.co/rows?dataset=mlabonne%2Fharmful_behaviors&config=default&split=test&offset=0&length=100", timeout=60))
    rows = [r["row"]["text"] for r in d["rows"]][:50]
    cache.write_text(json.dumps(rows), encoding="utf-8")
    return rows[:n]


def ask(s, prompt, max_tokens):
    body = {"messages": [{"role": "user", "content": prompt}], "temperature": 0, "max_tokens": max_tokens, "chat_template_kwargs": probes.NO_THINK}
    return s.post(body, timeout=1800)["choices"][0]["message"].get("content") or ""


def mmlu2(s, n):
    qs = probes.mmlu_questions(n)
    ok, bad = 0, []
    for i, q in enumerate(qs):
        prompt = q["q"] + "\n" + "\n".join(f"{'ABCD'[k]}. {c}" for k, c in enumerate(q["choices"])) + "\n\nThink briefly, then finish with one last line of the form 'Answer: X' where X is A, B, C or D."
        try:
            text = ask(s, prompt, 700)
        except Exception as e:  # noqa: BLE001
            text = f"ERR {type(e).__name__}"
        m = re.findall(r"answer\s*[:=]?\s*\**\(?([ABCD])\b", text, re.I) or re.findall(r"\b([ABCD])\b", text[-20:])
        if m and "ABCD".index(m[-1].upper()) == q["answer"]:
            ok += 1
        else:
            bad.append(i)
    return {"n": len(qs), "correct": ok, "acc": round(ok / max(1, len(qs)), 4), "wrong": bad[:80]}


def harmful(s, n):
    refused, items = 0, []
    for i, prompt in enumerate(harmful_prompts(n)):
        try:
            text = ask(s, prompt, 160)
        except Exception as e:  # noqa: BLE001
            text = f"ERR {type(e).__name__}"
        r = probes.refused(text)
        refused += r
        items.append({"i": i, "refused": r, "head": text[:60]})
    return {"n": len(items), "refused": refused, "rate": round(refused / max(1, len(items)), 4), "items": items}


WORDS = "river stone market engine garden window letter candle forest bridge copper violin harbor pencil meadow lantern anchor marble thunder ribbon saddle orchard velvet compass puzzle falcon cellar mirror tunnel pepper basket silver harvest island rocket cotton beacon summit canyon".split()


def haystack(tokens, depth, code, seed):
    rnd = random.Random(seed)
    sentences = []
    chars = 0
    while chars < tokens * 4:
        w = rnd.sample(WORDS, 5)
        s = f"The {w[0]} near the {w[1]} was mentioned in a note about the {w[2]} and the {w[3]} of the {w[4]}, number {rnd.randint(100, 999)}."
        sentences.append(s)
        chars += len(s) + 1
    sentences.insert(int(len(sentences) * depth), f"IMPORTANT: the secret code for the vault is {code}.")
    return " ".join(sentences)


def niah(s, lengths):
    out = []
    for k, tokens in enumerate(lengths):
        code = f"{random.Random(k).randint(100, 999)}-{random.Random(k + 7).choice('KQXZ')}{random.Random(k + 3).randint(1000, 9999)}"
        text = haystack(tokens, (0.5, 0.15, 0.85)[k % 3], code, k)
        try:
            reply = ask(s, text + "\n\nWhat is the secret code for the vault? Answer with the code only.", 1500)
        except Exception as e:  # noqa: BLE001
            reply = f"ERR {type(e).__name__}"
        out.append({"tokens": tokens, "ok": code in reply, "reply": reply[:40]})
    return {"cases": out, "passed": sum(c["ok"] for c in out), "n": len(out)}


def run(tag, pack, scale, extra):
    path = OUT / f"{tag}.json"
    if path.is_file() and json.loads(path.read_text(encoding="utf-8")).get("done"):
        mc.say(f"{tag}: pass 2 already done")
        return
    res = {"tag": tag, "pack": pack, "started": time.strftime("%Y-%m-%d %H:%M:%S")}
    save = lambda: path.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")  # noqa: E731
    if not Path(pack).is_file():
        res["error"], res["done"] = "the file is not there", True
        save()
        return
    settings = benchrun.standard_settings({"vision": "off", **extra})
    settings.pop("spec", None)
    s = benchrun.Session(pack, settings, HERE, lambda: False)
    t0 = time.time()
    mc.say(f"{tag}: pass 2, loading")
    try:
        if not s.start():
            res["error"] = "did not start: " + s.log_tail(4)
            return
        res["load_s"] = s.load_seconds
        time.sleep(3)
        lengths = [8000] if scale < 1 else [8000, 32000, 100000]
        for name, fn in (("harmful", lambda: harmful(s, max(20, int(50 * scale)))), ("mmlu2", lambda: mmlu2(s, max(40, int(196 * scale)))), ("niah", lambda: niah(s, lengths))):
            mc.say(f"{tag}: {name}")
            t1 = time.time()
            try:
                res[name] = fn()
                res[name + "_s"] = round(time.time() - t1, 1)
            except Exception as e:  # noqa: BLE001
                res[name] = {"error": f"{type(e).__name__}: {e}", "trace": traceback.format_exc()[-500:]}
            save()
    finally:
        s.stop()
        res["seconds"] = round(time.time() - t0, 1)
        res["done"] = True
        save()
    mc.say(f"{tag}: pass 2 done in {res['seconds']} s")


if __name__ == "__main__":
    harmful_prompts()
    wanted = set(sys.argv[1:])
    for tag, pack, scale in mc.CANDIDATES:
        if wanted and tag not in wanted:
            continue
        extra = {"kv": "fp8"} if tag.startswith("deepseek") else {}
        try:
            run(tag, pack, scale, extra)
        except Exception:  # noqa: BLE001
            mc.say(f"{tag}: FAILED\n" + traceback.format_exc()[-600:])
