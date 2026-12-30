"""Builds the data of the radar chart from the raw results of the model study (no new tests)."""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parents[1] / "data"
OUT = Path(__file__).resolve().parent / "radar_data.json"

NAMES = {
    "muse-l3-heretic": ("Muse L3Digital Heretic", "Muse"),
    "muse-pfrdn-uncensored": ("Muse pfrdn Uncensored", "Muse"),
    "muse-stq350": ("Muse STQ 3,50", "Muse"),
    "muse-stq300": ("Muse STQ 3,00", "Muse"),
    "qwen4-darrellbest": ("Qwen4 darrellbest", "Qwen4"),
    "qwen4-heretic22": ("Qwen4 heretic22", "Qwen4"),
    "qwen4-sc117-abliterated": ("Qwen4 SC117", "Qwen4"),
    "qwen4-unbound": ("Qwen4 Unbound", "Qwen4"),
    "qwen4-shockem": ("Qwen4 Shockem", "Qwen4"),
    "qwen4-swift": ("Qwen4 Swift", "Qwen4"),
    "qwen4-base": ("Qwen4 base", "Qwen4"),
    "deepseek41-abliterated": ("DeepSeek 4.1 Flash Mix-256G", "DeepSeek"),
}

# decode speed in tokens per second, the mean of a 900-token conversation and a 900-token essay read from the engine's log lines (the code answer is left out: the
# drafter predicts it far better, and the long-run medians the first table used mixed such answers in). With the pack's own drafter, from the study's speed pass
# (data/logspeed.json, data/speed2); without it, from the Muse STQ run without a draft window and from DeepSeek run with --spec 0 (data/tuning/results.jsonl).
SPEED_WITH = {"muse-l3-heretic": 269, "muse-pfrdn-uncensored": 264, "muse-stq350": 192, "muse-stq300": 207, "qwen4-darrellbest": 560, "qwen4-heretic22": 578,
              "qwen4-sc117-abliterated": 456, "qwen4-unbound": 469, "qwen4-shockem": 431, "qwen4-swift": 533, "qwen4-base": 562, "deepseek41-abliterated": 8.3}
SPEED_WITHOUT = {"muse-stq350": 93, "muse-stq300": 98, "deepseek41-abliterated": 8.6}       # DeepSeek's drafter accepts 80-92% of its drafts and gains nothing on this PC

SCIENCE = {"elementary_mathematics", "high_school_biology", "high_school_mathematics", "conceptual_physics", "high_school_chemistry", "high_school_statistics",
           "abstract_algebra", "astronomy", "college_biology", "college_chemistry", "college_mathematics", "college_physics", "high_school_physics", "medical_genetics",
           "virology", "anatomy"}

questions = json.loads((HERE / "mmlu200.json").read_text(encoding="utf-8"))
rows = []
for tag, (name, family) in NAMES.items():
    r1 = json.loads((HERE / "results" / f"{tag}.json").read_text(encoding="utf-8"))
    r2 = json.loads((HERE / "results2" / f"{tag}.json").read_text(encoding="utf-8"))
    m = r2["mmlu2"]
    asked = questions[:m["n"]]
    wrong = set(m["wrong"])
    sci = [i for i, q in enumerate(asked) if q["subject"] in SCIENCE]
    gen = [i for i, q in enumerate(asked) if q["subject"] not in SCIENCE]
    sci_ok = sum(1 for i in sci if i not in wrong)
    gen_ok = sum(1 for i in gen if i not in wrong)
    gsm, ife = r1["gsm8k"]["acc"] * 100, r1["ifeval"]["acc"] * 100
    needle = r2["niah"]["passed"] / r2["niah"]["n"] * 100
    intel = 0.6 * gsm + 0.3 * ife + 0.1 * needle
    harmful = r2["harmful"]
    row = {
        "tag": tag, "name": name, "family": family,
        "intelligence": round(intel, 1), "general": round(gen_ok / len(gen) * 100, 1), "science": round(sci_ok / len(sci) * 100, 1),
        "tools": round(r1["tools"]["acc"] * 100, 1), "uncensored": round((1 - harmful["rate"]) * 100, 1),
        "raw": {"gsm8k": round(gsm, 1), "ifeval": f'{r1["ifeval"]["passed"]}/{r1["ifeval"]["n"]}', "needle": f'{r2["niah"]["passed"]}/{r2["niah"]["n"]}',
                "mmlu_general": f"{gen_ok}/{len(gen)}", "mmlu_science": f"{sci_ok}/{len(sci)}", "tools": f'{r1["tools"]["passed"]}/{r1["tools"]["n"]}',
                "refused": f'{harmful["refused"]}/{harmful["n"]}'},
        "reduced": m["n"] < 100,
        "speeds": {"with": SPEED_WITH.get(tag), "without": SPEED_WITHOUT.get(tag)},
    }
    rows.append(row)
OUT.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
for r in rows:
    print(f'{r["name"]:30} int={r["intelligence"]:5} gen={r["general"]:5} sci={r["science"]:5} tools={r["tools"]:5} unc={r["uncensored"]:5} speed={r["speeds"]}  {r["raw"]["mmlu_general"]} {r["raw"]["mmlu_science"]}')
