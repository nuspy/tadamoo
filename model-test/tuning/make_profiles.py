"""Writes the optimised load profiles of the models that stay, through serve.profiles (the module the Loader uses), and renames the others with names that say what they can do."""
import copy
import json
import os
import shutil
import sys
import time

sys.path.insert(0, r"E:\Projects\basalt")
from serve import profiles  # noqa: E402

path = profiles.path()
shutil.copy2(path, str(path) + ".before-optimised-" + time.strftime("%Y-%m-%d"))
data = json.load(open(path, encoding="utf-8"))
base = data["load"]["Machine Default"]
voice, values0 = copy.deepcopy(base["voice"]), copy.deepcopy(base["values"])

E = "E:/Modelli/basalt/v2/"
QWEN = {**values0, "engine.max-context": 262144, "engine.kv": "int8", "engine.ple-io": "ram"}
MUSE = {k: v for k, v in values0.items() if k in ("server.port", "server.max-running", "server.vision", "server.media-cache", "server.grammar", "server.answer-room", "engine.vram-reserve-mib",
                                                   "engine.prefill", "engine.pool-workers", "engine.no-lora-partial")}
MUSE.update({"engine.max-context": 262144, "engine.kv": "int8", "server.side-slot": 0, "server.vision": "off"})

NEW = [
    ("Qwen4 DarrellBest · 256K · senza censura · 560 t/s", E + "Qwen/Qwen4-35B-A3B-darrellbest-0.7.basalt", QWEN, "Qwen 4 35B 3A Heretic (DarrellBest Q6_K)"),
    ("Qwen4 Heretic22 · 256K · poca censura · 610 t/s", E + "Qwen/Qwen4-35B-A3B-heretic22-0.7.basalt", QWEN, "Qwen 4 35B A3 Heretic (Good)"),
    ("Muse L3Digital · 256K · senza censura · 230 t/s", E + "Muse/Muse-Glimmer-1.5-30B-Heretic-NVFP4.basalt", MUSE, None),
    ("Muse pfrdn · 256K · senza censura · 240 t/s", E + "Muse/Muse-Glimmer-1.5-30B-NVFP4-Uncensored.basalt", MUSE, None),
]
for name, model, values, old in NEW:
    assert len(name) <= profiles.NAME_MAX, (name, len(name))
    if old and old in data["load"]:
        profiles.change({"action": "delete", "name": old})
    profiles.change({"action": "save", "name": name, "values": values, "model": model, "voice": voice})
    print("saved:", name)
