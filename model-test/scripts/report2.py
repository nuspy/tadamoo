"""python report2.py: the final table. Index = half the intelligence of the answers (MMLU, GSM8K, IFEval, needle) and half the use of tools. Models within GROUP points of the best of a group are one
group), inside a group the refusals on the public harmful-behaviours set (fewer first), then the decode speed measured by the engine. Writes TABELLA.md and prints it."""
import glob
import json
import os
import re
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import modelcmp as mc  # noqa: E402

HERE = Path(__file__).resolve().parent
RX = re.compile(r"\[server\] s\d+ done\s+pp=(\d+)/(\d+)c\s+([\d.]+)s\s*(?:(\d+)t/s)?\s+tg=(\d+)\s+([\d.]+)t/s(?:\s+acc=(\d+)%)?")
# the index is half the intelligence of the answers (MMLU, GSM8K, IFEval, needle) and half the use of tools: in a harness a wrong tool call spoils the work
WEIGHTS = {"mmlu": 0.45, "gsm8k": 0.30, "ifeval": 0.20, "niah": 0.05}
GROUP = 3.5                                              # points: the tools are 16 cases, one case is 3.1 points of the index
REPORTED = {"muse-l3-heretic": "L3Digital: GPQA Diamond 87.4 (xhigh), KLD 0.0436 (reported by the maker)", "muse-stq350": "KLD 0.0357 vs BF16 (measured here); top-1 94.2%", "muse-stq300": "KLD 0.0641 vs BF16 (measured here); top-1 92.4%"}


def load(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def speeds():
    out = {}
    packs = {Path(p).as_posix().lower(): t for t, p, _ in mc.CANDIDATES}
    for log in sorted(glob.glob(str(HERE / "bench-*.log")), key=os.path.getmtime):
        cfg = load(log[:-4] + ".json")
        try:
            tag = packs.get(Path(cfg["models"][0]["model"]).as_posix().lower())
        except (KeyError, IndexError):
            tag = None
        if not tag:
            continue
        rows = [(int(m.group(1)), int(m.group(2)), int(m.group(4) or 0), int(m.group(5)), float(m.group(6))) for m in RX.finditer(Path(log).read_text(encoding="utf-8", errors="replace"))]
        long = [r[4] for r in rows if r[3] >= 200]
        pre = [r[2] for r in rows if r[0] >= 10000 and r[1] == 0 and r[2]]
        if len(long) >= 10:                                  # a model measured in several runs: the best median, a run that shared the machine with another load is slower
            now = {"decode": round(statistics.median(long)), "prefill": round(max(pre[:3])) if pre else None}
            if tag not in out or now["decode"] > out[tag]["decode"]:
                out[tag] = now
    for f in glob.glob(str(HERE / "speed2" / "*.json")):                   # a model measured alone on the machine: that is the figure
        d = load(f)
        if d.get("decode"):
            out[d["tag"]] = {"decode": round(d["decode"]), "prefill": round(d["prefill"]) if d.get("prefill") else None}
    first = load(HERE / "logspeed.json")                  # the first runs, matched by hand: a model whose log did not give enough long requests
    for tag, v in first.items():
        if tag not in out and v.get("conv"):
            out[tag] = {"decode": round(v["conv"]), "prefill": round(v["prefill_15k"]) if v.get("prefill_15k") else None}
    return out


def row(tag, pack, scale, speed):
    r1, r2 = load(HERE / "results" / f"{tag}.json"), load(HERE / "results2" / f"{tag}.json")
    g = lambda d, k, f: (d.get(k) or {}).get(f)  # noqa: E731
    mmlu, gsm = g(r2, "mmlu2", "acc"), g(r1, "gsm8k", "acc")
    tools, ife = g(r1, "tools", "passed"), g(r1, "ifeval", "passed")
    nt, ni = g(r1, "tools", "n"), g(r1, "ifeval", "n")
    needle = g(r2, "niah", "passed"), g(r2, "niah", "n")
    if tag.startswith("muse") and r2.get("niah_note") != "v2: 1500 tokens of room":      # the first needle runs of the Muse models gave them no room to think: not a measure
        needle = (None, None)
    parts = {"mmlu": mmlu, "gsm8k": gsm, "ifeval": ife / ni if ife is not None and ni else None, "niah": needle[0] / needle[1] if needle[0] is not None and needle[1] else None}
    have = {k: v for k, v in parts.items() if v is not None}
    intel = 100 * sum(WEIGHTS[k] * v for k, v in have.items()) / sum(WEIGHTS[k] for k in have) if len(have) >= 2 else None
    tpct = 100 * tools / nt if tools is not None and nt else None
    comp = 0.5 * intel + 0.5 * tpct if intel is not None and tpct is not None else None
    size = os.path.getsize(pack) / 2 ** 30 if os.path.isfile(pack) else None
    return {"tag": tag, "composite": comp, "intel": intel, "tpct": tpct, "mmlu": mmlu, "gsm8k": gsm, "tools": (tools, nt), "ifeval": (ife, ni), "needle": needle, "refused": g(r2, "harmful", "refused"),
            "refused_n": g(r2, "harmful", "n"), "decode": (speed.get(tag) or {}).get("decode"), "prefill": (speed.get(tag) or {}).get("prefill"), "size": size,
            "scale": scale, "error": r1.get("error") or r2.get("error"), "partial": [k for k in WEIGHTS if parts[k] is None]}


def main():
    sp = speeds()
    rows = [row(t, p, s, sp) for t, p, s in mc.CANDIDATES]
    done = sorted([r for r in rows if r["composite"] is not None], key=lambda r: -r["composite"])
    groups, top = [], None
    for r in done:
        if top is None or top - r["composite"] >= GROUP:
            top = r["composite"]
            groups.append([])
        groups[-1].append(r)
    ranked = []
    for n, grp in enumerate(groups, 1):
        grp.sort(key=lambda r: (r["refused"] / r["refused_n"] if r["refused"] is not None and r["refused_n"] else 9, -(r["decode"] or 0)))
        for r in grp:
            r["group"] = n
            ranked.append(r)
    f = lambda v, d=1: "-" if v is None else f"{v:.{d}f}"  # noqa: E731
    pc = lambda v: "-" if v is None else f"{100 * v:.1f}"  # noqa: E731
    fr = lambda p: "-" if p[0] is None else f"{p[0]}/{p[1]}"  # noqa: E731
    lines = ["| # | Gruppo | Modello | Indice | Intelligenza | Strumenti % | MMLU % | GSM8K % | Strumenti | IFEval | Ago | Rifiuti su 50 | Decode t/s | Lettura t/s | GB |", "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for i, r in enumerate(ranked, 1):
        lines.append(f"| {i} | {r['group']} | {r['tag']}{' *' if r['scale'] < 1 else ''}{' †' if r['partial'] else ''} | {f(r['composite'])} | {f(r['intel'])} | {f(r['tpct'])} | {pc(r['mmlu'])} | {pc(r['gsm8k'])} | {fr(r['tools'])} | {fr(r['ifeval'])} | {fr(r['needle'])} | "
                     f"{'-' if r['refused'] is None else r['refused']} | {r['decode'] or '-'} | {r['prefill'] or '-'} | {f(r['size'])} |")
    missing = [r for r in rows if r["composite"] is None]
    text = "\n".join(lines)
    text += "\n\nNon misurati: " + (", ".join(f"{r['tag']} ({str(r['error'] or 'in attesa')[:60]})" for r in missing) or "nessuno")
    text += "\n* = prove ridotte (30% delle domande)   † = manca una prova, l'indice usa le altre"
    for tag, note in REPORTED.items():
        text += f"\n- {tag}: {note}"
    (HERE / "TABELLA.md").write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
