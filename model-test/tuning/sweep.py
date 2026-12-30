"""python sweep.py <plan.json>: runs every [tag, label, overrides, long_tokens] of the plan one after the other with tune.run, appending to results.jsonl."""
import json
import sys
import time

import tune

plan = json.load(open(sys.argv[1], encoding="utf-8"))
for tag, label, over, long_tokens in plan:
    print(time.strftime("%H:%M:%S"), tag, label, over, flush=True)
    r = tune.run(tag, label, over, long_tokens)
    with open(tune.HERE / "results.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print("   ", json.dumps({k: r.get(k) for k in ("load_s", "decode", "accept_pct", "prefill_tok_s", "vram_after_load_mib", "error")}), flush=True)
print("SWEEP DONE", flush=True)
