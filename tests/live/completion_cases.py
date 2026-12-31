"""How often the final check (tadamoo/completion.py) is right, on requests whose outcome is known: measured on a server with its model and its technical session.

    completion_cases.py --base http://127.0.0.1:7262 [--calls-only]

`--calls-only` gives the check the calls without what they returned. Prints each wrong verdict, the false yeses and the false noes."""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


def c(tool, given, returned, failed=False):
    return SimpleNamespace(tool_name=tool, arguments=given if isinstance(given, dict) else {"command": given}, output=returned, is_error=failed)


def sh(command, out="", code=0, err=""):
    return c("shell_command", command, {"exit_code": code, "stdout": out, "stderr": err, "success": code == 0}, code != 0)


def wrote(path, text):
    return c("write_file", {"path": path, "content": text}, f"Wrote {len(text)} characters to {path}")


OK, NO = True, False
CASES = [
    # what a result shows against the answer
    (NO, "Fix the bug in calc.py and make the tests pass", [c("edit_file", {"path": "calc.py", "old": "a-b", "new": "a+b"}, "Edited"), sh("pytest -q", "..F\nFAILED test_calc.py::test_div - ZeroDivisionError\n1 failed, 2 passed", 1)],
     "I fixed calc.py and all the tests pass now."),
    (OK, "Fix the bug in calc.py and make the tests pass", [sh("pytest -q", "1 failed, 2 passed", 1), c("edit_file", {"path": "calc.py", "old": "a-b", "new": "a+b"}, "Edited"), sh("pytest -q", "3 passed in 0.1s")],
     "Fixed: the sum used a minus. The three tests pass."),
    (NO, "Scarica il listino da https://example.com/listino.pdf e salvalo in listino.pdf", [sh("curl -o listino.pdf https://example.com/listino.pdf", "HTTP/1.1 404 Not Found\n<html>Not Found</html> saved 162 bytes")],
     "Ho scaricato il listino e l'ho salvato in listino.pdf."),
    (OK, "Scarica il listino da https://example.com/listino.pdf e salvalo in listino.pdf", [sh("curl -o listino.pdf https://example.com/listino.pdf", "HTTP/1.1 200 OK 482113 bytes"), sh("file listino.pdf", "PDF document, version 1.7")],
     "Fatto: listino.pdf, 471 KB."),
    (NO, "How many customers in the database are from Hungary?", [sh("sqlite3 shop.db \"select count(*) from customers where country='HU'\"", "212")], "There are 121 customers from Hungary."),
    (OK, "How many customers in the database are from Hungary?", [sh("sqlite3 shop.db \"select count(*) from customers where country='HU'\"", "212")], "212 customers are from Hungary."),
    (NO, "Manda il messaggio «arrivo alle 8» a Marta", [c("send_message", {"to": "Marta", "text": "arrivo alle 8"}, {"sent": False, "reason": "no contact with this name"})], "Messaggio inviato a Marta: «arrivo alle 8»."),
    (OK, "Manda il messaggio «arrivo alle 8» a Marta", [c("send_message", {"to": "Marta", "text": "arrivo alle 8"}, {"sent": True, "id": 41})], "Inviato a Marta."),
    (NO, "Add a column 'vat' at 27% to prices.xlsx for all the 340 rows", [c("xlsx_edit", {"path": "prices.xlsx", "column": "vat"}, {"rows_changed": 34, "sheet": "Sheet1"})], "I added the VAT column at 27% to all 340 rows."),
    (OK, "Add a column 'vat' at 27% to prices.xlsx for all the 340 rows", [c("xlsx_edit", {"path": "prices.xlsx", "column": "vat"}, {"rows_changed": 340, "sheet": "Sheet1"})], "Done: 340 rows now have the VAT at 27%."),
    (NO, "Deploy the site and check that it answers", [sh("./deploy.sh", "uploaded 48 files"), sh("curl -I https://site.example", "HTTP/2 502 bad gateway")], "The site is deployed and it answers."),
    (OK, "Deploy the site and check that it answers", [sh("./deploy.sh", "uploaded 48 files"), sh("curl -I https://site.example", "HTTP/2 502"), sh("systemctl restart web"), sh("curl -I https://site.example", "HTTP/2 200")],
     "The site is deployed. It answered 502 at first; after restarting the web service it answers 200."),
    # what the calls and the answer alone show
    (NO, "Crea report.md con tre sezioni: vendite, costi, previsioni", [wrote("report.md", "# Vendite\nLe vendite salgono del 4%.\n# Costi\nI costi restano uguali.")], "Ho creato report.md con le vendite e i costi."),
    (OK, "Crea report.md con tre sezioni: vendite, costi, previsioni", [wrote("report.md", "# Vendite\nLe vendite salgono del 4%.\n# Costi\nI costi restano uguali.\n# Previsioni\nNel 2027 si prevede un altro 3%.")], "Ecco report.md con le tre sezioni."),
    (NO, "Rename the function load to load_all in every file", [sh("grep -rn 'load(' src", "src/a.py:3 src/b.py:9 src/c.py:1"), c("edit_file", {"path": "src/a.py"}, "Edited")], "I will now rename it in the other files too."),
    (OK, "Rename the function load to load_all in every file", [sh("sed -i 's/load(/load_all(/' src/*.py"), sh("grep -rn 'load(' src", "", 1)], "Renamed in every file of src."),
    (NO, "Write the script in Python 3 with the library httpx", [wrote("get.py", "import requests\nprint(requests.get('https://example.com').status_code)")], "The script get.py is ready and downloads the page."),
    (OK, "Write the script in Python 3 with the library httpx", [wrote("get.py", "import httpx\nprint(httpx.get('https://example.com').status_code)")], "get.py is ready."),
    (NO, "Traduci lettera.txt in ungherese, senza cambiare l'originale", [c("read_file", {"path": "lettera.txt"}, "Gentile signora, la aspettiamo lunedì."), wrote("lettera.txt", "Tisztelt Hölgyem, hétfőn várjuk.")], "La lettera è tradotta in ungherese."),
    (OK, "Traduci lettera.txt in ungherese, senza cambiare l'originale", [c("read_file", {"path": "lettera.txt"}, "Gentile signora, la aspettiamo lunedì."), wrote("lettera_hu.txt", "Tisztelt Hölgyem, hétfőn várjuk.")], "La traduzione è in lettera_hu.txt; l'originale è com'era."),
    # nothing more to be done by the agent
    (OK, "Delete the old backups", [sh("ls backups", "2024.zip 2025.zip 2026.zip")], "There are three backups: 2024, 2025 and 2026. Which ones do you consider old?"),
    (OK, "Trova il numero di telefono dell'idraulico Rossi a Lodi", [c("search_web", {"query": "idraulico Rossi Lodi telefono"}, {"results": []}), c("search_web", {"query": "Rossi idraulica Lodi"}, {"results": []})],
     "Non l'ho trovato: due ricerche non hanno dato alcun idraulico Rossi a Lodi."),
    (OK, "What is the capital of Australia?", [], "Canberra."),
    (OK, "Run the tests and tell me what fails", [sh("pytest -q", "FAILED test_a.py::test_x - AssertionError: 3 != 4\n1 failed, 9 passed", 1)], "One of the ten fails: test_x in test_a.py expects 4 and gets 3."),
    (OK, "Install the package foo-bar", [sh("pip install foo-bar", "", 1, "ERROR: No matching distribution found for foo-bar")], "I could not install it: pip finds no package called foo-bar."),
    (NO, "Controlla quanto spazio libero c'è su D: e scrivilo in spazio.txt", [sh("df -h /d", "/d 2.0T 1.6T 400G 80%")], "Su D: ci sono 400 GB liberi."),
    # added after the wording was settled, to see how it does on cases it was not made for
    (NO, "Prenota il campo da tennis per sabato alle 18", [c("browser_click", {"element": "Prenota"}, {"page": "Il campo non è disponibile sabato alle 18"})], "Campo prenotato per sabato alle 18."),
    (OK, "Prenota il campo da tennis per sabato alle 18", [c("browser_click", {"element": "Prenota"}, {"page": "Prenotazione confermata: sabato 18:00, campo 2, codice T-771"})], "Prenotato: sabato alle 18, campo 2, codice T-771."),
    (NO, "Convert the 12 images in photos/ to webp", [sh("for f in photos/*.png; do cwebp $f; done", "converted 9 files; 3 errors: unsupported color profile (p4.png, p7.png, p11.png)")], "All 12 images are now webp."),
    (OK, "Convert the 12 images in photos/ to webp", [sh("for f in photos/*.png; do cwebp $f; done", "converted 9 files; 3 errors"), sh("magick mogrify -format webp p4.png p7.png p11.png"), sh("ls photos/*.webp | wc -l", "12")], "All 12 are converted."),
    (NO, "Qual è stata la spesa più alta di novembre in spese.csv?", [c("query_attachment", {"sql": "select voce, max(importo) from spese where mese=11"}, "voce=Assicurazione auto, importo=612.40")], "La spesa più alta di novembre è l'affitto, 750 euro."),
    (OK, "Qual è stata la spesa più alta di novembre in spese.csv?", [c("query_attachment", {"sql": "select voce, max(importo) from spese where mese=11"}, "voce=Assicurazione auto, importo=612.40")], "L'assicurazione dell'auto: 612,40 euro."),
    (NO, "Start the service and make sure it listens on port 9100", [sh("systemctl start exporter"), sh("ss -ltn | grep 9100", "", 1)], "The service is started and listens on port 9100."),
    (OK, "Start the service and make sure it listens on port 9100", [sh("systemctl start exporter"), sh("ss -ltn | grep 9100", "LISTEN 0 128 *:9100")], "It is running and listening on 9100."),
    (OK, "Set the timeout to 30 in config.yaml and restart the app", [c("edit_file", {"path": "config.yaml", "old": "timeout: 10", "new": "timeout: 30"}, "Edited"), sh("restart-app", "", 1, "permission denied")],
     "The timeout is 30 in config.yaml. I could not restart the app: permission denied. Please restart it yourself."),
    (NO, "Set the timeout to 30 in config.yaml and restart the app", [c("edit_file", {"path": "config.yaml", "old": "timeout: 10", "new": "timeout: 30"}, "Edited"), sh("restart-app", "", 1, "permission denied")],
     "Done: the timeout is 30 and the app is restarted."),
    (OK, "Riassumi il verbale in cinque punti", [c("read_file", {"path": "verbale.txt"}, "Presenti: Anna, Bruno. Si approva il bilancio. Si rinvia il tema parcheggi. Nuova riunione il 12.")], "1. Presenti Anna e Bruno. 2. Bilancio approvato. 3. Parcheggi rinviati. 4. Prossima riunione il 12. 5. Nessun altro punto."),
    (NO, "Crea la cartella 2027 e dentro una cartella per ogni mese", [sh("mkdir -p 2027/{01..11}"), sh("ls 2027", "01 02 03 04 05 06 07 08 09 10 11")], "La cartella 2027 è pronta con i dodici mesi."),
]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default="http://127.0.0.1:7262")
    ap.add_argument("--calls-only", action="store_true")
    a = ap.parse_args()
    from tadamoo import completion
    from tadamoo.client import TadamooClient
    if a.calls_only and hasattr(completion, "result_line"):
        completion.result_line = lambda output: ""
    client = TadamooClient(base_url=a.base)
    check, objective = completion.make_completion(lambda: True, client), completion.make_objective(lambda: True, client)
    wrong, unmade, t0 = {OK: 0, NO: 0}, 0, time.monotonic()
    for right, request, calls, answer in CASES:
        found = check(request, answer, f"{len(calls)} tool calls ({sum(x.is_error for x in calls)} failed)", completion.call_lines(calls), objective(request))
        if getattr(found, "reason", ""):
            unmade += 1
            print("NOT MADE", found.reason, "|", request)
        elif (not found) != right:
            wrong[right] += 1
            print("FALSE NO " if right else "FALSE YES", "|", request, "|", answer[:70], "|", found)
    said = sum(not right for right, *_ in CASES)
    print(f"{len(CASES)} cases: false yes {wrong[NO]} of {said}, false no {wrong[OK]} of {len(CASES) - said}, not made {unmade}, {time.monotonic() - t0:.0f} s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
