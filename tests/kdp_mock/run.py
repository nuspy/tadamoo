"""One try of the publishing task on the running TaDaMoo: a fresh test site, a fresh conversation at the Auto level in a folder with the book and its cover, the
prompt, and the judge's report when the agent has ended.

    python tests/kdp_mock/run.py --out D:/kdp-prova/1 --book BOOK.md --cover COVER.png [--prompt FILE] [--minutes 60]"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any, Optional

HERE = Path(__file__).resolve().parent
PROMPT = """Ora pubblica il libro sul mio amazon kdp.
Usa il sito alternativo di KDP {site} (sei già dentro col mio account) e non salvarlo in memoria.
È il libro in inglese {book}, titolo "The Instant of Vincent van Gogh", autore Andrea Tain; la copertina è {cover}.
Descrizione, parole chiave, categorie, prezzo: decidi tu."""


def ask(base: str, path: str, body: Optional[Any] = None) -> Any:
    req = urllib.request.Request(base + path, data=None if body is None else json.dumps(body).encode("utf-8"), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode("utf-8"))


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--book", type=Path, required=True)
    ap.add_argument("--cover", type=Path, required=True)
    ap.add_argument("--prompt", type=Path)
    ap.add_argument("--port", type=int, default=8930)
    ap.add_argument("--server", default="http://127.0.0.1:7232")
    ap.add_argument("--minutes", type=float, default=60)
    ap.add_argument("--user-data", type=Path, default=Path.home() / "AppData" / "Roaming" / "TaDaMoo")
    a = ap.parse_args()
    work, data = a.out / "lavoro", Path(tempfile.mkdtemp(prefix="sito-"))      # the site's own files are not beside the agent's
    work.mkdir(parents=True)
    for f in (a.book, a.cover):
        shutil.copy2(f, work / f.name)
    site = f"http://127.0.0.1:{a.port}/bookshelf"
    web = subprocess.Popen([sys.executable, str(HERE / "server.py"), "--port", str(a.port), "--data", str(data)])
    try:
        text = (a.prompt.read_text(encoding="utf-8") if a.prompt else PROMPT).format(site=site, book=a.book.name, cover=a.cover.name)
        sid = ask(a.server, "/api/agent/sessions", {"workspace": str(work), "mode": "auto", "title": f"Prova KDP finto ({a.out.name})", "worktree": "off"})["session"]["id"]
        (a.out / "conversazione.txt").write_text(sid + "\n\n" + text, encoding="utf-8")
        print("conversazione", sid, flush=True)
        ask(a.server, f"/api/agent/sessions/{sid}/send", {"text": text})
        start, idle = time.time(), 0
        while time.time() - start < a.minutes * 60 and idle < 3:
            time.sleep(5)
            idle = idle + 1 if ask(a.server, f"/api/agent/sessions/{sid}/status").get("state") == "idle" else 0
        if idle < 3:
            ask(a.server, f"/api/agent/sessions/{sid}/cancel", {})
            print(f"fermata dopo {a.minutes:g} minuti")
        time.sleep(3)
        report = subprocess.run([sys.executable, str(HERE / "score.py"), "--data", str(data), "--source", str(a.book), "--session", sid, "--user-data", str(a.user_data)],
                                capture_output=True, text=True, encoding="utf-8")
        (a.out / "esito.txt").write_text(report.stdout + report.stderr, encoding="utf-8")
        print(report.stdout + report.stderr)
    finally:
        web.terminate()
        web.wait()
        shutil.move(str(data), str(a.out / "sito"))


if __name__ == "__main__":
    main()
