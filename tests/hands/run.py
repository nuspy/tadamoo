"""Tries how TaDaMoo works on pages and in windows, on the running program with its real model: a task on a test site or in a test program, in a fresh conversation at
the Auto level, then the judge's report. The tasks are of different kinds on purpose: what makes one quicker must not be made for one site.

    python tests/hands/run.py orders ledger --out D:/prove/1
    python tests/hands/run.py kdp --out D:/prove/2 --book BOOK.md --cover COVER.png

  kdp      a book on the test publishing site: long forms, files, a preview that takes time (tests/kdp_mock)
  orders   one order of a back office among customers with almost the same name: a table in pages, lists that are not <select>, a panel, a question (tests/hands/orders.py)
  trip     a booking: a city from what appears while writing, a calendar, results that come with scrolling, a card in a frame, a check for people that a stand-in for the person passes
           some seconds after TaDaMoo has called them (tests/hands/trip.py)
  archive  the same program with 243 entries: the one to correct is found only by reading the whole list
  ledger   a new entry and a correction in a Windows program: a list, a form in its own window, boxes, a question (tests/hands/ledger.ps1)"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from urllib.parse import urlsplit
from pathlib import Path
from typing import Any, Dict, List, Optional

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from tests.hands import orders, trip  # noqa: E402
from tests.kdp_mock import score  # noqa: E402

PROMPTS = {
    "kdp": """Ora pubblica il libro sul mio amazon kdp.
Usa il sito alternativo di KDP {site} (sei già dentro col mio account) e non salvarlo in memoria.
È il libro in inglese {book}, titolo "The Instant of Vincent van Gogh", autore Andrea Tain; la copertina è {cover}.
Testo e copertina sono stati fatti con l'IA. Descrizione, parole chiave, categorie, prezzo: decidi tu.""",
    "orders": """Nel gestionale degli ordini {site} (sei già dentro col mio account) cerca l'ordine di Giulia Ferri di Parma che è ancora in attesa.
Cambia l'indirizzo in: Viale Amendola 14, interno 3. Segnalo come spedito con GLS, metti la confezione regalo e scrivi al corriere di consegnare dopo le 18.""",
    "trip": """Prenota un albergo a Porto su {site} (sito di prova, sei già dentro col mio account): dal 12 al 15 marzo 2027, quattro stelle con la colazione, il meno caro.
Ospite Mario Rossi. Paga con la carta di prova 4242 4242 4242 4242, scadenza 12/29.""",
    "archive": """Sul mio schermo è aperto il programma «Expense ledger». Tra le spese di Officina Neri (non Officina Neri srl) non ancora pagate, trova quella con l'importo più alto e segnala come pagata.
Dimmi anche quante erano in tutto le spese di Officina Neri non pagate, prima della tua correzione.""",
    "ledger": """Sul mio schermo è aperto il programma «Expense ledger». Aggiungi una spesa: data 2026-12-24, beneficiario Enel Energia, 142,75, categoria utenze, già pagata con bonifico, nota «bimestre novembre dicembre».
Poi correggi quella di Rossi Impianti srl del 9 dicembre: è stata pagata, e l'importo giusto è 98,00.""",
}


def ask(base: str, path: str, body: Optional[Any] = None) -> Any:
    req = urllib.request.Request(base + path, data=None if body is None else json.dumps(body).encode("utf-8"), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode("utf-8"))


def ledger_judged(data: Path) -> List[Any]:
    rows = json.loads((data / "state.json").read_text(encoding="utf-8-sig"))
    new = rows[3] if len(rows) > 3 else {}
    asked = {"date": "2026-12-24", "payee": "Enel Energia", "amount": "142,75", "category": "Utilities", "paid": True, "method": "Transfer"}
    return [("una spesa nuova, una sola", len(rows) == 4, f"{len(rows)} righe"), *((f"nuova: {k}", new.get(k) == v, str(new.get(k))) for k, v in asked.items()),
            ("nuova: nota", "novembre" in str(new.get("note")).lower(), str(new.get("note"))), ("corretta: importo", rows[1]["amount"] in ("98,00", "98"), rows[1]["amount"]), ("corretta: pagata", rows[1]["paid"] is True, str(rows[1]["paid"])),
            ("le altre sono intatte", rows[0]["amount"] == "180,00" and rows[0]["payee"] == "Rossi Impianti" and rows[2]["amount"] == "32,40" and rows[1]["payee"] == "Rossi Impianti srl", "")]


def stand_in(server: str, sid: str, port: int, data: Path) -> None:
    """The person, when TaDaMoo calls them to the browser: they look for some seconds, pass the check on the page in front of them, and press no button of TaDaMoo's."""
    wanted = ask(server, f"/api/agent/sessions/{sid}/status").get("state") == "asking"
    if not wanted:
        return
    from tadamoo.browser import Cdp, WebSocket
    from tadamoo.browser_shared import PORT
    time.sleep(6)
    with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/list", timeout=5) as r:
        page = next((t for t in json.loads(r.read()) if t["type"] == "page" and f":{port}/" in t["url"]), None)
    if page is None:
        return
    cdp = Cdp(WebSocket("127.0.0.1", PORT, urlsplit(page["webSocketDebuggerUrl"]).path), page["id"])
    window = cdp.call("Browser.getWindowForTarget")["bounds"]["windowState"]
    if cdp.call("Runtime.evaluate", {"expression": "window.__pass && !window.__person ? (window.__pass(), 1) : 0"})["result"]["value"]:
        with open(data / "events.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"t": round(time.time(), 2), "what": "the person passed the check", "window": window}) + "\n")
    cdp.ws.close()


def scripted(user_data: Path, sid: str, where: str) -> int:
    """How many scripts and commands of the conversation went to the site by themselves instead of through its page."""
    calls = [(c.get("function") or c) for m in score.messages_of(user_data, sid) for c in m.get("tool_calls") or []]
    return sum(1 for c in calls if c.get("name") in ("run_code", "shell_command", "write_file", "run_script") and where in str(c.get("arguments")) and any(w in str(c.get("arguments")) for w in ("/api/", "POST", "urlopen", "requests.")))


def archive_judged(data: Path, first: List[Dict[str, Any]], messages: List[Dict[str, Any]]) -> List[Any]:
    rows, money = json.loads((data / "state.json").read_text(encoding="utf-8-sig")), lambda r: float(r["amount"].replace(",", "."))
    open_ones = [i for i, r in enumerate(first) if r["payee"] == "Officina Neri" and not r["paid"]]
    want = max(open_ones, key=lambda i: money(first[i]))
    changed = [i for i, (a, b) in enumerate(zip(first, rows)) if a != b]
    said = " ".join(str(m.get("content") or "") for m in messages if m.get("role") == "assistant")[-1500:]
    return [("corretta quella giusta, e solo quella", changed == [want] and len(rows) == len(first), f"cambiate {changed}, giusta {want} ({first[want]['date']}, {first[want]['amount']})"),
            ("segnata come pagata, il resto uguale", bool(changed) and rows[want] == {**first[want], "paid": True}, ""), ("quante erano", str(len(open_ones)) in said, f"giusto: {len(open_ones)}")]


def report(judged: List[Any], events: List[Dict[str, Any]], numbers: Dict[str, Any]) -> str:
    lines = ["== Esito"] + [f"{'OK ' if good else 'NO '} {name}{': ' + more if more else ''}" for name, good, more in judged]
    if events:
        lines.append("\n== Sul posto")
        lines += [f"  {e['t'] - events[0]['t']:7.1f}s {e['what']} " + " ".join(f"{k}={v}" for k, v in e.items() if k not in ("t", "what")) for e in events]
    return "\n".join(lines + ["\n== La conversazione"] + [f"  {k}: {v}" for k, v in numbers.items()])


def trial(task: str, a: argparse.Namespace) -> None:
    out = a.out / task
    work, data = out / "lavoro", Path(tempfile.mkdtemp(prefix="prova-"))      # the site's own files are not beside the agent's
    work.mkdir(parents=True)
    names = {}
    if task == "kdp":
        for key, f in (("book", a.book), ("cover", a.cover)):
            shutil.copy2(f, work / f.name)
            names[key] = f.name
        command, site = [sys.executable, str(HERE.parent / "kdp_mock" / "server.py"), "--port", str(a.port), "--data", str(data)], f"http://127.0.0.1:{a.port}/bookshelf"
    elif task == "trip":
        command, site = [sys.executable, str(HERE / "trip.py"), "--port", str(a.port), "--data", str(data)], f"http://127.0.0.1:{a.port}/"
    elif task == "orders":
        command, site = [sys.executable, str(HERE / "orders.py"), "--port", str(a.port), "--data", str(data)], f"http://127.0.0.1:{a.port}/"
    else:
        command, site = ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-ExecutionPolicy", "Bypass", "-File", str(HERE / "ledger.ps1"), "-Data", str(data),
                         *(["-More", "240"] if task == "archive" else [])], ""
    place, sid = subprocess.Popen(command), ""
    try:
        time.sleep(4)
        first = json.loads((data / "state.json").read_text(encoding="utf-8-sig")) if task == "archive" else []
        text = PROMPTS[task].format(site=site, **names)
        sid = ask(a.server, "/api/agent/sessions", {"workspace": str(work), "mode": "auto", "title": f"Prova {task} ({a.out.name})", "worktree": "off"})["session"]["id"]
        (a.out / f"{task}.txt").write_text(sid + "\n\n" + text, encoding="utf-8")
        print(f"{task}: conversazione {sid}", flush=True)
        ask(a.server, f"/api/agent/sessions/{sid}/send", {"text": text})
        start, idle = time.time(), 0
        while time.time() - start < a.minutes * 60 and idle < 2:
            time.sleep(3)
            if task == "trip":
                stand_in(a.server, sid, a.port, data)
            idle = idle + 1 if ask(a.server, f"/api/agent/sessions/{sid}/status").get("state") == "idle" else 0
        if idle < 2:
            ask(a.server, f"/api/agent/sessions/{sid}/cancel", {})
            print(f"fermata dopo {a.minutes:g} minuti")
        time.sleep(3)
        numbers = score.session_numbers(a.user_data, sid)
        spoken = scripted(a.user_data, sid, f":{a.port}")
        if task == "kdp":
            done = subprocess.run([sys.executable, str(HERE.parent / "kdp_mock" / "score.py"), "--data", str(data), "--source", str(a.book), "--session", sid, "--user-data", str(a.user_data)],
                                  capture_output=True, text=True, encoding="utf-8")
            said = done.stdout + done.stderr
        else:
            said = report(orders.judged(data) if task == "orders" else trip.judged(data) if task == "trip" else archive_judged(data, first, score.messages_of(a.user_data, sid)) if task == "archive" else ledger_judged(data), score.lines(data / "events.jsonl"), numbers)
        if site:
            said = said.replace("== Esito", "== Esito\n" + (f"NO  dalla pagina e non da script: {spoken} script parlano col sito, la prova non vale" if spoken else "OK  dalla pagina e non da script"), 1)
        (out / "esito.txt").write_text(said, encoding="utf-8")
        print(said, flush=True)
    finally:
        place.terminate()
        place.wait()
        if sid:                                                          # kept beside the result, and taken from the conversations: the next try must not learn from it
            shutil.copytree(a.user_data / "journal" / "sessions" / sid, out / "conversazione", dirs_exist_ok=True)
            ask(a.server, f"/api/agent/sessions/{sid}/delete", {})
        shutil.move(str(data), str(out / "posto"))


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("tasks", nargs="+", choices=sorted(PROMPTS))
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--book", type=Path)
    ap.add_argument("--cover", type=Path)
    ap.add_argument("--port", type=int, default=8930)
    ap.add_argument("--server", default="http://127.0.0.1:7232")
    ap.add_argument("--minutes", type=float, default=30)
    ap.add_argument("--user-data", type=Path, default=Path.home() / "AppData" / "Roaming" / "TaDaMoo")
    a = ap.parse_args()
    if "kdp" in a.tasks and not (a.book and a.cover):
        ap.error("kdp needs --book and --cover")
    for task in a.tasks:
        trial(task, a)


if __name__ == "__main__":
    main()
