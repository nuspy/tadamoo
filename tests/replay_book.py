"""Replay of a long book without the engine: the shape of the «Libro Demonolatria» run (a stated 200,000 words in Italian, 34 chapters,
a model that writes, part after part, the share of what was asked that the real run's parts wrote (OBSERVED, from its audit), a checker
that finds about one fix every 410 words). `--ratio` replaces the observed shares with one fixed share.

It drives serve/longflow.py `LongFlow` as tadamoo/session.py `_long_job` does and counts what the run cost: calls by kind, prompt tokens
(estimated from the characters sent), the largest prompt, parts, words, replans, parts whose task repeats another's, headings written twice.

    python -m tests.replay_book --out metrics.json        # one run, the numbers as JSON
"""
from __future__ import annotations

import argparse
import json
import random
import re
import sys
from collections import Counter
from typing import Any, Dict, List

from serve import longflow as lfw
from tadamoo import longform as lf

CHARS_PER_TOKEN = 3.4
WINDOW = 891_808                     # the context window of the route of the real run
CHAPTERS = 34
WORDS = 200_000
WORDS_PER_FIX = 410
RUNAWAY_PARTS = 300                  # a run past this many parts, or with a part request past RUNAWAY_CHARS, is stopped and reported as runaway
RUNAWAY_CHARS = 1_000_000
# words written / words asked of each part of the real run (audit long_part, 29-30 Nov 2026), in order
OBSERVED = (1.159, 1.177, 1.046, 0.756, 0.902, 0.896, 0.887, 0.903, 0.797, 0.847, 0.938, 0.942, 0.726, 0.983, 0.788, 0.907, 0.834, 0.796, 0.85,
            0.972, 0.878, 0.995, 1.089, 0.895, 0.941, 0.772, 0.93, 0.802, 0.924, 0.971, 0.971, 1.101, 0.838, 1.255, 1.152, 1.086, 1.064, 0.936, 0.941,
            0.986, 0.894, 0.916, 1.06, 1.005, 1.064, 1.0, 0.956, 1.033, 0.866, 0.932, 0.899, 0.885, 1.025, 1.015, 0.955, 1.065, 1.054, 1.111, 0.955,
            0.864, 1.071, 1.165, 1.035, 1.062, 1.114, 1.22, 1.071, 1.082, 1.014, 1.115, 1.089, 0.834, 0.994, 1.07, 1.085, 1.094, 1.064, 1.266, 1.146,
            1.153, 0.971, 1.059, 0.953, 0.941, 0.923, 0.93, 1.264, 1.014, 1.2, 0.937, 0.961, 1.074, 1.156, 0.936)
REQUEST = ("scrivi un libro di circa 180000-200000 parole riguardo alla demonolatria in Europa dal 476 a oggi, un capitolo per paese. "
           "Prima fammi delle domande, poi fai una ricerca e un piano editoriale, e parti solo al mio via. Il libro va in inglese e in italiano, "
           "in due file separati.")
VOCAB = ("il demone era invocato nelle campagne secondo le fonti dei processi e dei trattati della chiesa che ne descrivono i riti con "
         "dettagli precisi sulle offerte sui luoghi e sulle persone coinvolte nei secoli successivi mentre gli inquisitori annotavano le "
         "confessioni degli imputati raccolte nelle valli alpine dove il culto sopravviveva tra pastori contadini e piccoli artigiani che "
         "custodivano formule antiche trascritte su quaderni nascosti nelle case durante gli inverni lunghi quando la neve isolava i villaggi "
         "e le storie passavano di bocca in bocca fino ai cronisti moderni che le hanno studiate negli archivi diocesani e nelle biblioteche "
         "universitarie confrontando versioni diverse dello stesso racconto per capire come il mito si trasformava").split()


class Runaway(Exception):
    pass


def tokens_of(messages: List[Dict[str, Any]]) -> int:
    return int(sum(len(str(m.get("content") or "")) for m in messages) / CHARS_PER_TOKEN) + 1


class Book:
    """The model of the replay: answers the estimate, the plan, each part, the checker and each fix by the shape of its request."""

    def __init__(self, ratios=OBSERVED) -> None:
        self.ratios = tuple(ratios)
        self.calls: List[Dict[str, Any]] = []
        self.serial = 0
        self.rng = random.Random(1)

    def words(self, n: int) -> str:
        out = []
        for _ in range(max(1, n)):
            self.serial += 1
            out.append(self.rng.choice(VOCAB) if self.serial % 11 else str(self.serial))
        return " ".join(out)

    def paragraphs(self, n: int) -> str:
        paras, left = [], n
        while left > 0:
            take = min(left, 120)
            paras.append(self.words(take).capitalize() + ".")
            left -= take
        return "\n\n".join(paras)

    def chat_completion(self, messages, max_tokens=None, extra=None, timeout=0, on_delta=None, temperature=None, response_format=None, **_):
        name = ((response_format or {}).get("json_schema") or {}).get("name")
        last = str(messages[-1]["content"])
        kind = {"answer_length": "estimate", "answer_plan": "plan", "answer_review": "review", "answer_passages": "passages"}.get(name)
        if kind is None:
            kind = "fix" if messages[0]["content"] == lfw.FIX_RULES else "part"
        text = getattr(self, "_" + kind)(last)
        prompt = tokens_of(messages)
        self.calls.append({"kind": kind, "prompt": prompt, "request": last if kind == "part" else ""})
        if on_delta:
            on_delta("content", text)
        return {"choices": [{"message": {"role": "assistant", "content": text}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": prompt, "completion_tokens": int(len(text.split()) * 1.6)}}

    def _estimate(self, last: str) -> str:
        return json.dumps({"words": WORDS, "reason": "un libro"})

    def _plan(self, last: str) -> str:
        return json.dumps({"title": "Demonolatria in Europa", "chunks": [
            {"id": i + 1, "heading": f"Capitolo {i + 1} — Paese {i + 1}", "goal": f"la demonolatria nel paese {i + 1}",
             "target_words": WORDS // CHAPTERS, "key_points": [f"fonti {i + 1}", f"processi {i + 1}", f"riti {i + 1}", f"oggi {i + 1}"],
             "instruction": f"COMPITO-{i + 1}: scrivi il capitolo {i + 1} sul paese {i + 1}, con fonti, processi, riti e il presente."}
            for i in range(CHAPTERS)]})

    def _part(self, last: str) -> str:
        k = int(re.search(r"Part (\d+) of", last).group(1))
        ask = int(re.search(r"about (\d+) words", last).group(1))
        if k > RUNAWAY_PARTS or len(last) > RUNAWAY_CHARS:
            raise Runaway(k)
        ratio = self.ratios[(k - 1) % len(self.ratios)]
        heads = re.findall(r"`(## [^`]+)`", last)
        body = self.paragraphs(int(ask * ratio))
        return "\n\n".join([*heads, body]) if heads else body

    def _review(self, last: str) -> str:
        fixes = []
        for m in re.finditer(r"=== part (\d+) ===\n(.*?)(?=\n\n=== part |\Z)", last, re.S):
            chunk, text = int(m.group(1)), m.group(2)
            sentences = [p for p in text.split("\n\n") if not p.startswith("#") and len(p.split()) > 30]
            for j in range(max(0, len(text.split()) // WORDS_PER_FIX)):
                if not sentences:
                    break
                words = sentences[j % len(sentences)].split()
                start = (j * 13) % max(1, len(words) - 10)
                fixes.append({"op": "replace", "chunk": chunk, "anchor": " ".join(words[start:start + 8]),
                              "instruction": "correggi la data del processo"})
        return json.dumps({"fixes": fixes})

    def _passages(self, last: str) -> str:
        olds = re.findall(r"Passage (\d+), to write again:\n-----\n(.*?)\n-----", last, re.S)
        rows = [{"n": int(n), "text": self.paragraphs(len(old.split()))} for n, old in olds]
        rows += [{"n": int(n), "text": self.paragraphs(60)} for n in re.findall(r"Passage (\d+), a new one", last)]
        return json.dumps({"passages": rows})

    def _fix(self, last: str) -> str:
        m = re.search(r"About (\d+) words", last)
        return self.paragraphs(int(m.group(1)) if m else 60)

    def of(self, kind: str) -> List[Dict[str, Any]]:
        return [c for c in self.calls if c["kind"] == kind]


def run(ratios=OBSERVED) -> Dict[str, Any]:
    """One replay; the numbers of what it cost."""
    model = Book(ratios)
    cap = lf.capacity(0, 0)
    spec = lf.Spec(mode="write", task=REQUEST, target_words=WORDS, language="it", retries=1, headings=None)
    spec.context_tokens = WINDOW
    spec.part_max = spec.part_max or cap.words
    spec.words_percent = spec.words_percent or cap.percent
    flow = lfw.LongFlow(model, spec, hint_words=WORDS, stated=True, cap=cap)
    replans, done, runaway, warns, retries = 0, {}, False, Counter(), 0
    try:
        for ev in flow.run():
            if ev and ev["event"] == "replan":
                replans += 1
            if ev and ev["event"] == "segment_done":
                retries += ev.get("retries") or 0
                warns.update(w.get("code") for w in ev.get("warnings") or [])
            if ev and ev["event"] == "done":
                done = ev
    except Runaway:
        runaway = True
    text = flow.text()
    headings = Counter(ln.strip() for ln in text.splitlines() if ln.startswith("## "))
    tasks = Counter()
    for c in model.of("part"):
        block = re.search(r"Your task for this part:\n(.*?)(?:\nKey points:|\nLength:)", c["request"], re.S)
        lines = block.group(1).splitlines() if block else []
        for i, line in enumerate(lines):
            if line.startswith("COMPITO-"):
                share = lines[i + 1] if i + 1 < len(lines) and lines[i + 1].startswith("(Share ") else ""
                tasks[(line, share)] += 1                       # a share of a section is not the section again
    by_kind = Counter(c["kind"] for c in model.calls)
    return {"calls": len(model.calls), "by_kind": dict(by_kind), "prompt_tokens": sum(c["prompt"] for c in model.calls),
            "prompt_tokens_parts": sum(c["prompt"] for c in model.of("part")), "max_prompt": max((c["prompt"] for c in model.calls), default=0),
            "parts": done.get("segments"), "retries": retries, "warnings": dict(warns), "words": lf.count_words(text), "replans": replans, "applied": done.get("applied"),
            "unapplied": len(done.get("unapplied") or []), "task_repeats": sum(n - 1 for n in tasks.values() if n > 1),
            "headings_twice": sum(n - 1 for n in headings.values() if n > 1), "stopped": "runaway" if runaway else done.get("stopped") or ""}


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default="")
    ap.add_argument("--ratio", type=float, default=0.0, help="one share for every part instead of the observed ones")
    args = ap.parse_args(argv)
    numbers = run((args.ratio,) if args.ratio else OBSERVED)
    text = json.dumps(numbers, indent=1)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text + "\n")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
