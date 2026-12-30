"""python speedpass.py <tag> ...: the speed of a model alone on the machine, read from the engine's own log lines: three 900-token answers (conversation, prose, code) and one 15k-token prompt
with nothing cached. Results in speed2/<tag>.json (decode = median of the three, prefill in tokens per second)."""
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, r"E:\Projects\basalt")
sys.path.insert(0, str(Path(__file__).resolve().parent))
from serve import benchrun  # noqa: E402
benchrun.LOAD_TIMEOUT_S = max(benchrun.LOAD_TIMEOUT_S, 5400)
import modelcmp as mc  # noqa: E402
import pass2 as p2  # noqa: E402

HERE = Path(__file__).resolve().parent
OUT = HERE / "speed2"
OUT.mkdir(exist_ok=True)
RX = re.compile(r"\[server\] s\d+ done\s+pp=(\d+)/(\d+)c\s+([\d.]+)s\s*(?:(\d+)t/s)?\s+tg=(\d+)\s+([\d.]+)t/s(?:\s+acc=(\d+)%)?")
PROMPTS = ["Write a long, friendly conversation between two old friends who meet by chance after twenty years, in at least 800 words.",
           "Write an essay of at least 800 words on how the printing press changed Europe.",
           "Write a complete Python module of at least 150 lines that implements a small LRU cache with tests, with comments."]


def run(tag):
    pack = next(p for t, p, _ in mc.CANDIDATES if t == tag)
    settings = benchrun.standard_settings({"vision": "off", **({"kv": "fp8"} if tag.startswith("deepseek") else {})})
    settings.pop("spec", None)
    s = benchrun.Session(pack, settings, HERE, lambda: False)
    mc.say(f"{tag}: speed, loading")
    try:
        if not s.start():
            (OUT / f"{tag}.json").write_text(json.dumps({"tag": tag, "error": "did not start: " + s.log_tail(3)}), encoding="utf-8")
            return
        time.sleep(3)
        for p in PROMPTS:
            s.post({"messages": [{"role": "user", "content": p}], "temperature": 0, "max_tokens": 900, "chat_template_kwargs": {"enable_thinking": False}}, timeout=1800)
        s.post({"messages": [{"role": "user", "content": p2.haystack(15000, 0.5, "111-A1111", 7) + "\n\nSay only the word ok."}], "temperature": 0, "max_tokens": 8, "chat_template_kwargs": {"enable_thinking": False}}, timeout=1800)
        time.sleep(2)
        rows = [(int(m.group(1)), int(m.group(2)), int(m.group(4) or 0), int(m.group(5)), float(m.group(6))) for m in RX.finditer(s.log_path.read_text(encoding="utf-8", errors="replace"))]
        decode = [r[4] for r in rows if r[3] >= 600][-3:]
        pre = [r[2] for r in rows if r[0] >= 10000 and r[1] == 0 and r[2]][-1:]
        (OUT / f"{tag}.json").write_text(json.dumps({"tag": tag, "decode_runs": decode, "decode": sorted(decode)[len(decode) // 2] if decode else None, "prefill": pre[0] if pre else None, "load_s": s.load_seconds,
                                                      "power_limit_w": benchrun.power_limit_w()}), encoding="utf-8")
        mc.say(f"{tag}: speed {decode} prefill {pre}")
    finally:
        s.stop()


if __name__ == "__main__":
    for t in sys.argv[1:]:
        run(t)
