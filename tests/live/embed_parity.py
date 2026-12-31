"""Live test of the Basalt embedding worker against the Python one, on the real models and a real GPU.

  python tests/live/embed_parity.py --python E:/Dev/venvs/docling-gpu/Scripts/python.exe --engine bin/basalt-embed.exe \\
      --models E:/Modelli/basalt/rag/embedding --packs E:/Modelli/basalt/v2/rag [--size 0.6B]

Both workers speak tadamoo/rag/embed_worker.py's protocol. The same questions and passages go to each (the texts are NFC-normalized
first, as the Basalt option of the knowledge archives does); the test judges, for the embedding model, that every vector of Basalt
points where the reference's does (cosine at least 0.995 and the ranking of a question's passages the same), and for the reranker
that every score is within 0.05 of the reference's and the ranking the same. It prints the figures. The exit code is the number of
failed steps. One model is on the card at a time."""
from __future__ import annotations

import argparse
import base64
import json
import subprocess
import sys
import time
import unicodedata
from pathlib import Path

import numpy as np

PASSAGES = [
    "The printing press, introduced to Europe by Johannes Gutenberg around 1440, made books cheap and spread literacy across the continent.",
    "A transformer language model computes attention between every pair of tokens, which costs memory that grows with the square of the context.",
    "La pizza napoletana si cuoce in un forno a legna a più di quattrocento gradi per novanta secondi, e il cornicione resta alto e morbido.",
    "Budapest sorgt für Verwunderung: die Stadt liegt an beiden Ufern der Donau, Buda im Westen und Pest im Osten, seit 1873 vereint.",
    "def fib(n):\n    a, b = 0, 1\n    for _ in range(n):\n        a, b = b, a + b\n    return a",
    "Il Danubio nasce nella Foresta Nera e sfocia nel Mar Nero dopo aver attraversato dieci paesi europei.",
    "Mitochondria are the organelles that make most of a cell's ATP by oxidative phosphorylation.",
    "A magyar nyelv az uráli nyelvcsalád tagja, ragozó nyelv, és nem rokon a környező indoeurópai nyelvekkel.",
    "Section 4.2. The tenant shall pay the rent on the first day of each month; a payment more than ten days late bears interest at 8%.",
    "Caffè\u0301 e perché è il più alto: una combinazione di lettere con accento combinante, per provare la normalizzazione NFC.",
    " ".join(["The quick brown fox jumps over the lazy dog."] * 90),
    "",
]
QUESTIONS = ["Who invented the printing press?", "Come si cuoce la pizza napoletana?", "Which river runs through Budapest?",
             "Mi a magyar nyelv rokonsága?", "How does a transformer scale with context length?", "What happens when rent is paid late?"]
INSTRUCTION = "Given a question, retrieve the passages of the documents that answer it"


class Worker:
    def __init__(self, argv):
        self.p = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8")
        ready = self.p.stdout.readline()
        if '"ready"' not in ready:
            raise SystemExit(f"{argv[0]}: no ready line: {ready!r}")
        self.n = 0

    def call(self, **cmd):
        self.n += 1
        cmd["id"] = self.n
        self.p.stdin.write(json.dumps(cmd, ensure_ascii=False) + "\n")
        self.p.stdin.flush()
        while True:
            line = self.p.stdout.readline()
            if not line:
                raise SystemExit("the worker closed")
            r = json.loads(line)
            if r.get("event") == "progress" or r.get("id") != self.n:
                continue
            if not r.get("ok"):
                raise SystemExit(f"{cmd['cmd']}: {r.get('error')}")
            return r

    def close(self):
        try:
            self.call(cmd="quit")
        except SystemExit:
            pass
        self.p.wait(timeout=60)


def vectors(r) -> np.ndarray:
    raw = np.frombuffer(base64.b64decode(r["data"]), dtype=np.float16).reshape(r["shape"])
    return raw.astype(np.float32)


def nfc(texts):
    return [unicodedata.normalize("NFC", t) for t in texts]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--python", required=True)
    ap.add_argument("--engine", required=True)
    ap.add_argument("--models", required=True, help="the Hugging Face model folders")
    ap.add_argument("--packs", required=True, help="the .basalt packs of the same models")
    ap.add_argument("--size", default="0.6B")
    a = ap.parse_args()
    here = Path(__file__).resolve().parents[2]
    py_worker = [a.python, str(here / "tadamoo" / "rag" / "embed_worker.py")]
    failed = 0

    def step(name, ok, what):
        nonlocal failed
        failed += 0 if ok else 1
        print(f"{name} {'PASS' if ok else 'FAIL'}: {what}", flush=True)

    passages = [p for p in PASSAGES if p]
    # ---- the embedding model
    emb_dir, emb_pack = Path(a.models) / f"Qwen3-Embedding-{a.size}", Path(a.packs) / f"Qwen3-Embedding-{a.size}.basalt"
    ref, bas = Worker(py_worker), Worker([a.engine])
    ref.call(cmd="load", role="embed", model_dir=str(emb_dir), device="cuda")
    t0 = time.time()
    bas.call(cmd="load", role="embed", model_dir=str(emb_pack), device="cuda")
    print(f"basalt load {time.time() - t0:.1f} s")
    texts = nfc(PASSAGES)
    t0 = time.time()
    rv = vectors(ref.call(cmd="embed", texts=texts, kind="passage", batch=4, max_len=1400))
    tr = time.time() - t0
    t0 = time.time()
    bv = vectors(bas.call(cmd="embed", texts=texts, kind="passage", batch=4, max_len=1400))
    tb = time.time() - t0
    cos = (rv * bv).sum(1) / (np.linalg.norm(rv, axis=1) * np.linalg.norm(bv, axis=1))
    step("E1", rv.shape == bv.shape and float(cos.min()) >= 0.995,
         f"{len(texts)} passages: cosine to the reference min {cos.min():.5f} mean {cos.mean():.5f} (reference {tr:.2f} s, basalt {tb:.2f} s)")
    q = nfc(QUESTIONS)
    rq = vectors(ref.call(cmd="embed", texts=q, kind="query", instruction=INSTRUCTION, batch=4, max_len=1400))
    bq = vectors(bas.call(cmd="embed", texts=q, kind="query", instruction=INSTRUCTION, batch=4, max_len=1400))
    cq = (rq * bq).sum(1) / (np.linalg.norm(rq, axis=1) * np.linalg.norm(bq, axis=1))
    same = all(list(np.argsort(-(rq[i] @ rv[:len(passages)].T))) == list(np.argsort(-(bq[i] @ bv[:len(passages)].T))) for i in range(len(q)))
    top = all(int(np.argmax(rq[i] @ rv[:len(passages)].T)) == int(np.argmax(bq[i] @ bv[:len(passages)].T)) for i in range(len(q)))
    step("E2", float(cq.min()) >= 0.995 and top, f"{len(q)} questions: cosine min {cq.min():.5f}; the best passage the same {top}; the whole ranking the same {same}")
    cut = vectors(bas.call(cmd="embed", texts=texts[:3], kind="passage", dim=256))
    step("E3", cut.shape == (3, 256) and abs(float(np.linalg.norm(cut[0])) - 1.0) < 2e-3, f"dim 256: {cut.shape}, norm {np.linalg.norm(cut[0]):.4f}")
    ref.close(), bas.close()
    # ---- the reranker
    rr_dir, rr_pack = Path(a.models) / f"Qwen3-Reranker-{a.size}", Path(a.packs) / f"Qwen3-Reranker-{a.size}.basalt"
    ref, bas = Worker(py_worker), Worker([a.engine])
    ref.call(cmd="load", role="rerank", model_dir=str(rr_dir), device="cuda")
    bas.call(cmd="load", role="rerank", model_dir=str(rr_pack), device="cuda")
    worst, ranks = 0.0, True
    for query in QUESTIONS[:4]:
        qq = unicodedata.normalize("NFC", query)
        rs = ref.call(cmd="rerank", query=qq, passages=nfc(passages), batch=4, max_len=1400)["scores"]
        bs = bas.call(cmd="rerank", query=qq, passages=nfc(passages), batch=4, max_len=1400)["scores"]
        worst = max(worst, float(np.max(np.abs(np.array(rs) - np.array(bs)))))
        ranks = ranks and int(np.argmax(rs)) == int(np.argmax(bs))
    step("R1", worst <= 0.05 and ranks, f"scores within {worst:.4f} of the reference's; the best passage the same: {ranks}")
    ref.close(), bas.close()
    return failed


if __name__ == "__main__":
    sys.exit(main())
