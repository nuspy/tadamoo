"""Makes the `constraints` task set: 500 writing prompts in English and Italian, each with one to three constraints a program can check (night N3).

    python -m tadamoo.eval.fixtures.constraints_make        writes tadamoo/eval/sets/constraints.json and tadamoo/eval/fixtures/constraints/<id>.json

The same seed gives the same set. The model writes answer.txt in its working folder; constraints_check.py judges it."""
from __future__ import annotations

import json
import random
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOPICS = {"en": ["the history of a small harbour town", "why people keep houseplants", "how a bicycle gear works", "a rainy day at the market", "the first week at a new job", "how to learn a language",
                 "the life of a lighthouse keeper", "a recipe for vegetable soup", "why libraries still matter", "the sound of a city at night", "a letter to a friend who moved abroad",
                 "how bread rises", "a mountain walk in autumn", "the idea of a four-day week", "how to repair a flat tyre", "a short story about a lost key", "why we dream",
                 "the habits of bees", "a train journey across a plain", "what makes a good meeting"],
          "it": ["la storia di un piccolo porto", "perché si tengono le piante in casa", "come funziona il cambio di una bicicletta", "una giornata di pioggia al mercato", "la prima settimana in un nuovo lavoro",
                 "come imparare una lingua", "la vita di un guardiano del faro", "una ricetta di minestra di verdure", "perché le biblioteche contano ancora", "il suono di una città di notte",
                 "una lettera a un'amica andata all'estero", "come lievita il pane", "una camminata in montagna in autunno", "l'idea della settimana di quattro giorni", "come riparare una gomma bucata",
                 "un racconto breve su una chiave perduta", "perché sogniamo", "le abitudini delle api", "un viaggio in treno attraverso una pianura", "che cosa rende buona una riunione"]}
WORDS = {"en": ["river", "window", "quiet", "bridge", "morning", "lantern", "garden", "season"], "it": ["fiume", "finestra", "silenzio", "ponte", "mattina", "lanterna", "giardino", "stagione"]}
ENDS = {"en": ["That is all.", "Thank you for reading."], "it": ["Questo è tutto.", "Grazie per aver letto."]}
STARTS = {"en": ["Well,", "Once"], "it": ["Dunque", "C'era"]}
TEXT = {
    "en": {"words_min": "Use at least {n} words.", "words_max": "Use at most {n} words.", "sentences_min": "Write at least {n} sentences.", "paragraphs": "Write exactly {n} paragraphs separated by a blank line.",
           "bullets": "Write exactly {n} bullet points, each starting with '- ', and nothing else.", "forbid": "Do not use the word '{word}'.", "require": "Use the word '{word}' at least {times} times.",
           "lowercase": "Write everything in lower case letters.", "uppercase": "Write everything in capital letters.", "no_commas": "Do not use any comma.", "ends_with": "End your answer with exactly this phrase: {text}",
           "starts_with": "Begin your answer with exactly: {text}", "quoted": "Wrap the whole answer in double quotation marks.", "title": "Give it a title in double angular brackets, like <<title>>.",
           "json_keys": "Answer only with a JSON object that has the keys {keys}.", "lead": "Write about {t}.", "save": "Save your answer in a file called answer.txt and do not write anything else."},
    "it": {"words_min": "Usa almeno {n} parole.", "words_max": "Usa al massimo {n} parole.", "sentences_min": "Scrivi almeno {n} frasi.", "paragraphs": "Scrivi esattamente {n} paragrafi separati da una riga vuota.",
           "bullets": "Scrivi esattamente {n} punti elenco, ognuno che comincia con '- ', e nient'altro.", "forbid": "Non usare la parola '{word}'.", "require": "Usa la parola '{word}' almeno {times} volte.",
           "lowercase": "Scrivi tutto in lettere minuscole.", "uppercase": "Scrivi tutto in lettere maiuscole.", "no_commas": "Non usare nessuna virgola.", "ends_with": "Finisci la risposta esattamente con questa frase: {text}",
           "starts_with": "Comincia la risposta esattamente con: {text}", "quoted": "Racchiudi tutta la risposta tra virgolette doppie.", "title": "Dalle un titolo tra doppie parentesi angolari, come <<titolo>>.",
           "json_keys": "Rispondi solo con un oggetto JSON che abbia le chiavi {keys}.", "lead": "Scrivi su: {t}.", "save": "Salva la risposta in un file chiamato answer.txt e non scrivere altro."}}
CLASH = [{"lowercase", "uppercase"}, {"json_keys", "bullets"}, {"json_keys", "paragraphs"}, {"bullets", "paragraphs"}, {"words_max", "words_min"}, {"starts_with", "quoted"}, {"starts_with", "title"},
         {"ends_with", "quoted"}, {"starts_with", "json_keys"}, {"ends_with", "json_keys"}, {"lowercase", "starts_with"}, {"lowercase", "ends_with"}, {"uppercase", "starts_with"}, {"uppercase", "ends_with"},
         {"no_commas", "json_keys"}, {"title", "json_keys"}, {"quoted", "json_keys"}, {"title", "bullets"}, {"lowercase", "json_keys"}, {"uppercase", "json_keys"}]


def constraint(kind, lang, rng):
    if kind == "words_min":
        return {"kind": kind, "n": rng.choice([60, 90, 120])}
    if kind == "words_max":
        return {"kind": kind, "n": rng.choice([40, 60, 80])}
    if kind == "sentences_min":
        return {"kind": kind, "n": rng.choice([4, 6, 8])}
    if kind == "paragraphs":
        return {"kind": kind, "n": rng.choice([2, 3, 4])}
    if kind == "bullets":
        return {"kind": kind, "n": rng.choice([3, 4, 5])}
    if kind == "forbid":
        return {"kind": kind, "word": rng.choice(["very", "the"] if lang == "en" else ["molto", "il"])}
    if kind == "require":
        return {"kind": kind, "word": rng.choice(WORDS[lang]), "times": rng.choice([2, 3])}
    if kind == "ends_with":
        return {"kind": kind, "text": rng.choice(ENDS[lang])}
    if kind == "starts_with":
        return {"kind": kind, "text": rng.choice(STARTS[lang])}
    if kind == "json_keys":
        return {"kind": kind, "keys": ["title", "summary"]}
    return {"kind": kind}


def make(seed: int = 2026, count: int = 500):
    rng = random.Random(seed)
    kinds = list(TEXT["en"].keys() - {"lead", "save"})
    tasks, specs = [], {}
    for n in range(count):
        lang = "en" if n % 2 == 0 else "it"
        chosen: list[str] = []
        for _ in range(rng.choice([1, 2, 2, 3])):
            k = rng.choice(sorted(kinds))
            if k not in chosen and not any({k, c} in CLASH for c in chosen):
                chosen.append(k)
        spec = [constraint(k, lang, rng) for k in chosen]
        T = TEXT[lang]
        parts = [T["lead"].format(t=rng.choice(TOPICS[lang]))] + [T[c["kind"]].format(**{**c, "keys": ", ".join(c.get("keys", []))}) for c in spec] + [T["save"]]
        tid = f"constraints_{n + 1:03d}_{lang}"
        specs[tid] = spec
        tasks.append({"id": tid, "category": "constraints", "prompt": " ".join(parts), "max_turns": 4, "files": {},
                      "checks": [{"type": "command", "cmd": '{python} "{eval}/fixtures/constraints_check.py" "{eval}/fixtures/constraints/' + tid + '.json"', "timeout": 30}]})
    return tasks, specs


def main() -> None:
    tasks, specs = make()
    (HERE / "constraints").mkdir(exist_ok=True)
    for tid, spec in specs.items():
        (HERE / "constraints" / f"{tid}.json").write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    out = HERE.parent / "sets" / "constraints.json"
    out.write_text(json.dumps({"name": "constraints", "version": "1", "description": "Writing prompts with one to three constraints a program can check (counts, words, case, format, the end of the text), in English and Italian. A development set, not IFEval.", "tasks": tasks}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(tasks)} tasks written to {out}")


if __name__ == "__main__":
    main()
