"""Reruns only the needle test, with room for a model that reasons first; merges into results2/<tag>.json."""
import json, sys, time
sys.path.insert(0, r"E:\Projects\basalt"); sys.path.insert(0, r"D:\TMP\modelcmp")
import pass2 as p2, modelcmp as mc
from serve import benchrun
for tag in sys.argv[1:]:
    pack = next(c[1] for c in mc.CANDIDATES if c[0] == tag)
    path = p2.OUT / f"{tag}.json"
    res = json.loads(path.read_text(encoding="utf-8"))
    settings = benchrun.standard_settings({"vision": "off", **({"kv": "fp8"} if tag.startswith("deepseek") else {})}); settings.pop("spec", None)
    s = benchrun.Session(pack, settings, p2.HERE, lambda: False)
    mc.say(f"{tag}: needle again, loading")
    try:
        if s.start():
            time.sleep(3)
            res["niah"] = p2.niah(s, [8000, 32000, 100000]); res["niah_note"] = "v2: 1500 tokens of room"
            path.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
            mc.say(f"{tag}: needle {res['niah']['passed']}/{res['niah']['n']}")
    finally:
        s.stop()
