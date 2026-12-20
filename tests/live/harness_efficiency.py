"""The efficiency of the harness on a series of requests, measured on a running test server through the routes the Chat page uses.

For every request: the time from the person's message to the end, the calls of the main model and of the side models (from the usage log of the
test data folder), the tools, the waits for a person's answer (answered here at once), and the time that none of these explains (the harness's own).
Nothing is configured here: the server, its data folder and its models are as they were started.

    harness_efficiency.py <server> <data folder> <work folder> <out folder> [--frequent] [only these series, by name...]

--frequent starts every conversation with only the frequent tools defined (tadamoo/tool_list.py), to compare with a run without it."""
import json
import shutil
import sys
import time
import urllib.request
from pathlib import Path

BASE, DATA, WORK, OUT = sys.argv[1].rstrip("/"), Path(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4])
FREQUENT = "--frequent" in sys.argv[5:]
ONLY = set(a for a in sys.argv[5:] if not a.startswith("--"))
OUT.mkdir(parents=True, exist_ok=True)
WAIT_S, TAIL_S, POLL_S = 900.0, 10.0, 0.25

SERIES = [
    ("dati", [
        "Quanti pezzi di viti sono stati venduti in tutto secondo vendite.csv?",
        "E quanto vale in euro il venduto di febbraio, tutti i prodotti insieme?",
        "Riassumi appunti.txt in tre punti.",
    ]),
    ("codice", [
        "In somma.py la funzione massimo sbaglia con i numeri tutti negativi: correggila, scrivi un test in test_somma.py e fallo girare.",
        "Aggiungi a somma.py una funzione mediana con il suo test, e fai girare i test.",
    ]),
    ("parole", [
        "Spiegami in cinque righe la differenza tra TCP e UDP.",
        "Traduci in inglese: «Il magazzino si sposta a Bergamo entro giugno.»",
        "Grazie, va bene così.",
    ]),
    ("piu_passi", [
        "Crea una cartella rapporto con dentro due file: riepilogo.md con il totale dei pezzi per prodotto preso da vendite.csv, e azioni.md con le cose da fare prese da appunti.txt, una per riga con il nome di chi la fa.",
    ]),
    ("lungo", [
        "Scrivi una relazione di circa 2500 parole sulla storia della bicicletta, dalle origini a oggi, in italiano, con titoli di sezione. Scrivila nella risposta, non in un file.",
    ]),
    ("errore", [
        "Fai girare il file controlla.py che trovi nella cartella e dimmi che cosa stampa. Se dà errore, correggilo tu e fallo girare di nuovo.",
    ]),
    ("rari", [                                               # each needs a tool that is seldom used: with --frequent it is only a line of the list
        "Apri nel registro dei compiti un compito: preparare l'inventario del magazzino entro il 20 marzo.",
        "Quali modelli locali sono pronti da caricare su questo PC?",
        "Ricorda che il magazzino si sposta a Bergamo entro giugno.",
    ]),
    ("lasciato_a_me", [
        "Scrivi in lettera.txt una lettera breve a un trasportatore per chiedere un preventivo per lo spostamento del magazzino a Bergamo. Il nome del trasportatore e l'indirizzo li metto io dopo: lascia lo spazio.",
    ]),
]


def call(method, path, body=None, timeout=60):
    req = urllib.request.Request(BASE + "/api/agent" + path, data=json.dumps(body).encode("utf-8") if body is not None else None, headers={"Content-Type": "application/json"}, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def usage_rows(since):
    rows = []
    path = DATA / "llm_usage_log.jsonl"
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if row.get("t", 0) >= since:
                rows.append(row)
    return rows


def union(intervals):
    total, end = 0.0, None
    for a, b in sorted(intervals):
        if end is None or a > end:
            total, end = total + (b - a), b
        elif b > end:
            total, end = total + (b - end), b
    return total


def one(sid, text, first):
    """Sends one message and follows it to its end. Returns what happened, with times on the server's clock."""
    after = call("GET", f"/sessions/{sid}/events?after=0")["next"]
    sent = time.time()
    call("POST", f"/sessions/{sid}/send", {"text": text})
    events, asks, done_at, quiet_since = [], [], None, None
    while time.time() - sent < WAIT_S:
        got = call("GET", f"/sessions/{sid}/events?after={after}")
        after = got["next"]
        for e in got["events"]:
            events.append(e)
            if e["event"] == "ask":                                         # a question to the person: answered at once, and the wait is counted apart
                options = [o.get("value") for o in e.get("options") or []]
                value = "chat" if "chat" in options else "confirm" if "confirm" in options else options[0] if options else ""
                asked = time.time()
                try:
                    call("POST", f"/sessions/{sid}/answer", {"ask": e["id"], "value": value})
                except Exception as exc:
                    value = f"(not answered: {type(exc).__name__})"
                asks.append({"kind": e.get("kind"), "tool": e.get("tool"), "answer": value, "t": e["t"], "until": e["t"] + (time.time() - asked) + POLL_S})
            if e["event"] == "done":
                done_at = e["t"]
        if done_at is not None and got["state"] not in ("busy", "starting", "asking"):
            quiet_since = quiet_since or time.time()
            if time.time() - quiet_since >= TAIL_S:                         # what the harness still does after the answer (suggestions, memories, lessons) is counted too
                break
        time.sleep(POLL_S)
    rows = [r for r in usage_rows(sent - 1) if r.get("session") == sid]
    start = next((e["t"] for e in events if e["event"] == "user"), sent)
    end = done_at or time.time()
    tools, open_tools = [], {}
    notes = []
    for e in events:
        d = e.get("data") or {}
        if e["event"] == "agent" and d.get("type") == "tool_start":
            open_tools[d.get("call_id")] = (d.get("name"), e["t"])
        elif e["event"] == "agent" and d.get("type") == "tool_end" and d.get("call_id") in open_tools:
            name, t0 = open_tools.pop(d["call_id"])
            tools.append({"name": name, "t": t0, "until": e["t"], "status": d.get("status"), "decision": d.get("decision")})
        elif e["event"] == "agent" and d.get("type") in ("completion_check", "completion_open", "todo_open", "course", "objective", "limit", "script_hint", "retry", "compaction"):
            notes.append({"type": d["type"], "at": round(e["t"] - start, 1), "text": json.dumps({k: v for k, v in d.items() if k != "type"}, ensure_ascii=False)[:400]})
        elif e["event"] in ("retrying", "model_error", "error", "blocked", "optimized", "queued"):
            notes.append({"type": e["event"], "at": round(e["t"] - start, 1), "text": json.dumps({k: v for k, v in e.items() if k not in ("event", "seq", "t", "turn")}, ensure_ascii=False)[:400]})
    main = [r for r in rows if r.get("function") in ("executor", "chat") and r["t"] <= end + 0.5]
    side = [r for r in rows if r not in main]
    covered = [(r["t"] - r["ms"] / 1000, r["t"]) for r in main] + [(t["t"], t["until"]) for t in tools] + [(a["t"], a["until"]) for a in asks]
    covered = [(max(a, start), min(b, end)) for a, b in covered if b > start and a < end]
    marks = sorted(covered)
    gaps, at = [], start
    for a, b in marks:
        if a - at > 0.3:
            gaps.append((at, a))
        at = max(at, b)
    if end - at > 0.3:
        gaps.append((at, end))
    told = []
    for a, b in sorted(gaps, key=lambda g: g[0] - g[1])[:5]:
        inside = [f"{r['function']} {r['ms']} ms" for r in side if r["t"] - r["ms"] / 1000 >= a - 0.3 and r["t"] <= b + 0.3]
        seen = sorted({e["event"] if e["event"] != "agent" else "agent:" + str((e.get("data") or {}).get("type")) for e in events if a - 0.05 <= e["t"] <= b + 0.05 and e["event"] != "delta"})
        told.append({"from": round(a - start, 1), "seconds": round(b - a, 1), "side_calls_inside": inside, "events": seen})
    first_delta = next((e["t"] for e in events if e["event"] == "delta"), None)
    first_words = next((e["t"] for e in events if e["event"] == "delta" and e.get("kind") == "content"), None)
    final = next((e for e in reversed(events) if e["event"] == "done"), {})
    return {
        "text": text, "first_of_conversation": first, "ended": done_at is not None, "stop_reason": final.get("stop_reason"), "error": final.get("error"),
        "seconds": round(end - start, 1), "to_first_token": round(first_delta - start, 1) if first_delta else None, "to_first_words": round(first_words - start, 1) if first_words else None,
        "model_calls": len(main), "model_seconds": round(sum(r["ms"] for r in main) / 1000, 1), "prompt_tokens": sum(r.get("prompt", 0) for r in main), "cached_tokens": sum(r.get("cached", 0) for r in main),
        "written_tokens": sum(r.get("completion", 0) for r in main), "largest_prompt": max([r.get("prompt", 0) for r in main] or [0]),
        "tools": [f"{t['name']} {t['until'] - t['t']:.1f}s" + ("" if t["status"] == "completed" else f" ({t['status']})") for t in tools], "tool_seconds": round(sum(t["until"] - t["t"] for t in tools), 1),
        "asks": [f"{a['kind']} {a.get('tool') or ''} -> {a['answer']}" for a in asks], "ask_seconds": round(sum(a["until"] - a["t"] for a in asks), 1),
        "side_calls_before_end": [f"{r['function']} {r['ms']} ms p={r.get('prompt', 0)} c={r.get('completion', 0)}" for r in side if r["t"] <= end + 0.5],
        "side_calls_after_end": [f"{r['function']} {r['ms']} ms p={r.get('prompt', 0)} c={r.get('completion', 0)}" for r in side if r["t"] > end + 0.5],
        "side_tokens": sum(r.get("prompt", 0) + r.get("completion", 0) for r in side), "side_seconds": round(sum(r["ms"] for r in side) / 1000, 1),
        "unexplained_seconds": round((end - start) - union(covered), 1), "largest_gaps": told, "notes": notes,
        "answer": str(final.get("final") or "")[:1500],
    }


results = []
for name, texts in SERIES:
    if ONLY and name not in ONLY:
        continue
    work = WORK.parent / ("work-" + name)                                  # each series in a copy of the work folder, so one does not find the other's files
    if work.exists():
        shutil.rmtree(work)
    shutil.copytree(WORK, work, ignore=shutil.ignore_patterns(".tadamoo"))
    if name == "errore":
        (work / "controlla.py").write_text("import csv\n\ntotale = 0\nwith open('vendite.csv', encoding='utf-8') as f:\n    for riga in csv.DictReader(f):\n        totale += riga['pezzi'] * float(riga['prezzo'])\nprint('valore del venduto:', round(totale, 2))\n", encoding="utf-8")
    sid = call("POST", "/sessions", {"workspace": str(work), "mode": "default", "worktree": "off", **({"inference": {"frequent_tools": True}} if FREQUENT else {})})["session"]["id"]
    for i, text in enumerate(texts):
        print(f"[{name} {i + 1}/{len(texts)}] {text[:90]}", flush=True)
        try:
            row = one(sid, text, i == 0)
        except Exception as exc:
            row = {"text": text, "ended": False, "error": f"{type(exc).__name__}: {exc}"[:300]}
        row = {"series": name, "session": sid, **row}
        results.append(row)
        print("   ", json.dumps({k: row.get(k) for k in ("ended", "seconds", "to_first_words", "model_calls", "model_seconds", "tool_seconds", "ask_seconds", "unexplained_seconds", "side_calls_before_end", "side_calls_after_end")}, ensure_ascii=False)[:700], flush=True)
        (OUT / "results.json").write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
print("kept in", OUT / "results.json")

# -- the results in short ----------------------------------------------------------------------------------------------

rows, full = results, True
tot = {"seconds": 0.0, "model_seconds": 0.0, "tool_seconds": 0.0, "ask_seconds": 0.0, "unexplained_seconds": 0.0, "side_seconds": 0.0}
for r in rows:
    if not r.get("ended"):
        print(f"[{r['series']}] NOT ENDED: {r.get('error')} | {r['text'][:70]}")
        continue
    for k in tot:
        tot[k] += r.get(k) or 0
    print(f"[{r['series']}{' *' if r['first_of_conversation'] else ''}] {r['seconds']:>6}s  words at {r['to_first_words']}s  model {r['model_calls']}x {r['model_seconds']}s  tools {len(r['tools'])}x {r['tool_seconds']}s  "
          f"asks {len(r['asks'])} {r['ask_seconds']}s  unexplained {r['unexplained_seconds']}s  | prompt {r['prompt_tokens']} (cached {r['cached_tokens']}, largest {r['largest_prompt']}) written {r['written_tokens']}")
    print(f"      {r['text'][:110]}")
    print(f"      side before end: {r['side_calls_before_end']}")
    print(f"      side after end:  {r['side_calls_after_end']}")
    for g in r["largest_gaps"][:3]:
        print(f"      gap at {g['from']}s of {g['seconds']}s: side {g['side_calls_inside']} events {g['events']}")
    for n in r["notes"]:
        print(f"      note {n['type']} at {n['at']}s: {n['text'][:230]}")
    if full:
        print("      tools:", r["tools"])
        print("      asks:", r["asks"])
        print("      answer:", r["answer"][:500].replace("\n", " / "))
print("TOTAL", {k: round(v, 1) for k, v in tot.items()})
