"""The daily tidying of the memories and the page of the diary, tried on the program really started with its real model: three conversations of "yesterday" (one of them private)
and eight invented notes; then what the model wrote is read from the program's own pages, one conversation is deleted, and it must be gone from the diary too.

    memory_diary.py --config <config.json> --out <a new folder> [--port 7262] [--keep]

The servers it starts have their own data, cache and ports; nothing of the person's data is read. `--keep` leaves the last server running (its process id is printed)."""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(Path(__file__).resolve().parent)]
from a2a_restart import Server  # noqa: E402

DAY = 86400.0
TALKS = [("garden", ["Sto progettando un impianto di irrigazione a goccia per l'orto: 40 metri di filare. Senza usare strumenti: quanti gocciolatori servono, uno ogni 50 cm? Rispondi in due righe.",
                     "Decidiamo per il tubo da 16 mm. Resta da scegliere la centralina: me ne occupo la settimana prossima. Rispondi solo «va bene»."]),
         ("invoice", ["Senza usare strumenti: quanto fa il 27% di 1.850? Rispondi in una riga."]),
         ("private", ["La parola segreta di questa prova è zafferano. Rispondi solo «capito»."])]
NOTES = [("short", "facts", "Ha comprato un trattore usato, un Fiat 640, per il suo frutteto di albicocche", 9), ("short", "facts", "Il trattore Fiat 640 comprato usato serve per il frutteto di albicocche", 8),
         ("short", "topics", "Si informa sulla potatura degli albicocchi, come ogni inverno nel suo frutteto", 9), ("short", "facts", "Oggi piove e ha rimandato il giro in bici", 10),
         ("long", "tastes", "Preferisce le risposte brevi", 12), ("long", "tastes", "Vuole che le risposte siano corte", 3),
         ("long", "people", "Sua sorella si chiama Clelia", 12), ("long", "place", "Abita in campagna", 12)]


def shift(path: Path, by: float) -> None:
    """The times of a conversation's files moved back, as if it had happened then."""
    since = time.time() - 2 * DAY

    def moved(v):
        if isinstance(v, dict):
            return {k: moved(x) for k, x in v.items()}
        if isinstance(v, list):
            return [moved(x) for x in v]
        return v - by if isinstance(v, float) and v > since else v
    path.write_text(json.dumps(moved(json.loads(path.read_text(encoding="utf-8"))), ensure_ascii=False), encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--port", type=int, default=7262)
    ap.add_argument("--keep", action="store_true")
    a = ap.parse_args()
    a.out = a.out.resolve()
    a.out.mkdir(parents=True)
    os.environ["TADAMOO_DATA"] = str(a.out / "data")
    from tadamoo.personal_memory import PersonalMemory
    server, checks, t0, api = Server(a.config, a.out, a.port), [], time.monotonic(), "/api/agent/sessions"

    def judge(name: str, good: bool, more: str = "") -> None:
        checks.append(bool(good))
        print(f"{'OK ' if good else 'NO '} [{time.monotonic() - t0:5.1f}s] {name}{': ' + more if more else ''}", flush=True)

    def ready() -> None:
        server.start()
        server.wait(lambda: server.get("/health").get("loaded"), 240, "the model is loaded")

    def idle(sid: str):
        return next((s for s in server.get(api)["sessions"] if s["id"] == sid and s["state"] == "idle" and s.get("turns")), None)

    ids = {}
    for kind, section, text, days in NOTES:
        PersonalMemory(a.out / "data" / "personal-memory", key_dir=a.out / "data" / "vault", clock=lambda d=days: time.time() - d * DAY).add(kind, section, text, origin="said", confidence=0.9)
    ready()
    try:
        for name, lines in TALKS:
            made = server.ask("POST", api, {})
            sid = ids[name] = (made.get("session") or made)["id"]
            if name == "private":
                server.ask("POST", f"{api}/{sid}/private", {"private": True})
            for n, line in enumerate(lines):
                server.ask("POST", f"{api}/{sid}/send", {"text": line})
                time.sleep(1)
                server.wait(lambda: idle(sid) if (idle(sid) or {}).get("turns", 0) > n else None, 120, f"the answer in «{name}»")
        judge("three conversations are done", len(ids) == 3)
        server.kill()
        sessions = a.out / "data" / "journal" / "sessions"
        for f in [sessions / "agent_sessions.json", *sessions.glob("*/history.json")]:
            shift(f, DAY)
        (a.out / "data" / "personal-memory" / "diary.bin").unlink(missing_ok=True)      # the first server found "yesterday" empty, and had closed it
        ready()
        page = server.wait(lambda: next(iter(server.get("/api/diary")["pages"]), None) if not server.get("/api/diary")["worker"]["writing"] else None, 150, "the page of the diary")
        (a.out / "diary.json").write_text(json.dumps(page, ensure_ascii=False, indent=1), encoding="utf-8")
        told, whole = {x["conversation"] for x in page["lines"]}, json.dumps(page, ensure_ascii=False)
        judge("the page has an opening and lines", bool(page["opening"]) and bool(page["lines"]), page["opening"])
        for x in page["lines"]:
            print("      ", x["section"], "|", x["text"])
        judge("each line names a conversation of the day", bool(told) and told <= {ids["garden"], ids["invoice"]}, str(sorted(told)))
        judge("the private conversation is nowhere in it", ids["private"] not in told and "zafferano" not in whole.lower())
        judge("what was left open is there", any(x["section"] == "open" and re.search("centralin", x["text"], re.I) for x in page["lines"]))
        done = server.wait(lambda: (lambda c: c if c["looked"] and not c["open"] and not c["waiting"] else None)(server.get("/api/memories")["worker"]["consolidation"]), 120, "the tidying")
        notes = [(i["kind"], i["section"], i["text"]) for i in PersonalMemory(a.out / "data" / "personal-memory", key_dir=a.out / "data" / "vault").items()]
        for n in notes:
            print("      ", " | ".join(n))
        text = " ".join(n[2] for n in notes).lower()
        judge("notes that say the same were joined", done["merged"] >= 1 and sum(bool(re.search("brev|cort", n[2], re.I)) for n in notes if n[0] == "long") == 1, str(done))
        judge("something lasting went to the long memory, the rainy day did not", any(n[0] == "long" and re.search("albicocc|frutteto", n[2], re.I) for n in notes)
              and not any(n[0] == "long" and "piove" in n[2] for n in notes))
        judge("nothing that was true is lost", all(w in text for w in ("clelia", "campagna", "640", "piove")))
        server.ask("POST", f"{api}/{ids['garden']}/delete")
        left = server.wait(lambda: (lambda p: p if not any(x["conversation"] == ids["garden"] for x in (p[0]["lines"] if p else [])) else None)(server.get("/api/diary")["pages"] or [{"lines": []}]),
                           30, "the deleted conversation leaves the diary")
        judge("a deleted conversation is gone from the diary", not re.search("irrigaz|gocciolat|centralin", json.dumps(left, ensure_ascii=False), re.I))
    finally:
        if a.keep and server.proc and server.proc.poll() is None:
            print("still running:", server.proc.pid)
        else:
            server.kill()
    print(f"{sum(checks)} of {len(checks)} are right")
    return 0 if all(checks) else 1


if __name__ == "__main__":
    sys.exit(main())
