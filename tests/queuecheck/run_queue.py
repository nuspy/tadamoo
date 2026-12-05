"""One script that runs the queue's tests one after the other and ends with the review page, opened.

    python tests/queuecheck/run_queue.py              the CPU tests: the voice and call checks, the web UI checks, the map's existing tests (no model, no GPU)
    python tests/queuecheck/run_queue.py --gpu        also the GPU and model items (only when the GPU is free and the owner asks; see gpu_items.py for the environment)
    python tests/queuecheck/run_queue.py --no-open    do not open the review page

Each step is a pytest run of its own; the tests that need a person's eye add their entry to one review page, which has a note box per test and "Pubblica" (a .md with only the tests that
have a note). A step that fails does not stop the others: the list of steps with their results is printed at the end, and the page is opened either way."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent))

from queuecheck.harness import WORK                      # noqa: E402
from queuecheck.queue_map import MAPPED                   # noqa: E402
from queuecheck.review import Review                      # noqa: E402

PY = sys.executable


def steps(gpu: bool):
    base = ["-q", "-p", "no:cacheprovider", "--no-header"]
    out = [("telefonate (servizio finto)", ["tests/test_live_calls.py", *base]),
           ("telefonate (servizio vocale)", ["voice/tests/test_queue_calls.py", *base]),
           ("riunioni", ["voice/tests/test_queue_meetings.py", *base]),
           ("mappa dei test che c'erano già", ["tests/queuecheck/test_queue_map.py", *base]),
           ("comandi delle prove GPU ben formati", ["tests/queuecheck/test_gpu_items.py", "-k", "well_formed or unique", *base]),
           ("interfaccia web: Monitor e schermo largo", ["tests/queuecheck/test_gui_monitor.py", *base]),
           ("interfaccia web: tutte le viste a tutte le larghezze", ["tests/queuecheck/test_gui_audit.py", *base]),
           ("test già esistenti dei punti della coda", sorted({f for files in MAPPED.values() for f in files}) + base)]
    if gpu:
        out += [("prove con il modello: scenari dell'agente", ["tests/queuecheck/test_gpu_agent.py", "-m", "gpu", *base]),
                ("prove con il modello e la GPU: comandi", ["tests/queuecheck/test_gpu_items.py", "-m", "gpu", *base])]
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--gpu", action="store_true")
    ap.add_argument("--no-open", action="store_true")
    a = ap.parse_args()
    stamp = time.strftime("%Y%m%d-%H%M%S")
    folder = WORK / "review" / stamp
    folder.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "QUEUE_REVIEW_DIR": str(folder), "PYTHONIOENCODING": "utf-8"}
    if a.gpu:
        env["QUEUE_GPU"] = "1"
    results = []
    for name, args in steps(a.gpu):
        print(f"\n=== {name}", flush=True)
        code = subprocess.run([PY, "-m", "pytest", *args], cwd=str(ROOT), env=env).returncode
        results.append((name, code))
    page = Review("Prove della coda " + stamp, folder)
    for f in sorted(folder.glob("rows-*.json")):
        page.rows += json.loads(f.read_text(encoding="utf-8"))
    for name, code in results:
        page.add("step-" + name.replace(" ", "-"), name, did="Passo del giro.", ok=code == 0, detail=f"codice di uscita {code}")
    path = page.write()
    print("\n" + "\n".join(f"{'OK    ' if c == 0 else 'FALLITO'} {n}" for n, c in results) + f"\n\npagina di revisione: {path}")
    if not a.no_open:
        page.open()
    return 0 if all(c == 0 for _, c in results) else 1


if __name__ == "__main__":
    sys.exit(main())
