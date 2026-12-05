"""Makes the `decompose` task set: long requests with hidden sub-tasks, dependencies, constraints and distractors, to which the model answers with a plan in plan.json.

    python -m tadamoo.eval.fixtures.decompose_make        writes tadamoo/eval/sets/decompose.json and tadamoo/eval/fixtures/decompose/<id>.json (the expected plan of each task)

Nothing is random at run time: the same seed gives the same set. The check (decompose_check.py) looks for each hidden task by its own keyword, for the order the request imposes, for the
tasks the request says are already done by others (they must not be planned) and for a plan that is not padded."""
from __future__ import annotations

import json
import random
from pathlib import Path

HERE = Path(__file__).resolve().parent
LANGS = {
    "en": {"intro": "Please read this request carefully and plan the work. {ctx}", "task": "{verb} {obj}", "after": "{b} can only start once {a} is finished.", "before": "{a} must come before {b}.",
           "avoid": "Do not touch {x}.", "done": "{x} is already being handled by someone else, so it is not part of this plan.", "fmt": "Write the plan to plan.json as {{\"steps\": [{{\"id\": \"s1\", \"title\": \"...\", \"depends_on\": []}}]}}: one step for each real task, ids s1, s2 and so on, the titles in English, every step listing the ids it waits for. Do nothing else and do not do the work itself.",
           "verbs": ["Book", "Order", "Write", "Check", "Prepare", "Send", "Collect", "Test", "Print", "Review", "Confirm", "Move"],
           "filler": ["The background is long and not all of it matters. ", "Last year we changed supplier twice, and the second change caused delays that nobody wants again. ",
                      "The team is small, everybody has other jobs, and the schedule is tight. ", "A colleague suggested a bigger scope, but that idea was dropped after the first meeting. ",
                      "Some of this is routine; some of it has a deadline that cannot move. ", "Mind the tone with the people involved: they are tired of vague messages. "]},
    "it": {"intro": "Leggi con attenzione questa richiesta e pianifica il lavoro. {ctx}", "task": "{verb} {obj}", "after": "{b} può cominciare solo quando {a} è finito.", "before": "{a} deve venire prima di {b}.",
           "avoid": "Non toccare {x}.", "done": "{x} lo sta già gestendo qualcun altro, quindi non fa parte di questo piano.", "fmt": "Scrivi il piano in plan.json come {{\"steps\": [{{\"id\": \"s1\", \"title\": \"...\", \"depends_on\": []}}]}}: un passo per ogni compito vero, id s1, s2 e così via, titoli in italiano, ogni passo con l'elenco degli id che aspetta. Non fare altro e non eseguire il lavoro.",
           "verbs": ["Prenota", "Ordina", "Scrivi", "Controlla", "Prepara", "Invia", "Raccogli", "Prova", "Stampa", "Rivedi", "Conferma", "Sposta"],
           "filler": ["Il contesto è lungo e non tutto conta. ", "Lo scorso anno abbiamo cambiato fornitore due volte e il secondo cambio ha causato ritardi che nessuno vuole rivedere. ",
                      "La squadra è piccola, tutti hanno altri lavori e i tempi sono stretti. ", "Un collega ha proposto un progetto più ampio, ma l'idea è caduta dopo la prima riunione. ",
                      "Una parte è ordinaria; un'altra ha una scadenza che non si sposta. ", "Attenzione al tono con le persone coinvolte: sono stanche dei messaggi vaghi. "]},
}
THINGS = ["aurora", "basalto", "cobalto", "dalia", "elio", "fucsia", "granito", "ibisco", "jada", "kaolino", "lapislazzuli", "magnolia", "nettuno", "ossidiana", "pervinca", "quarzo", "rame", "salvia",
          "topazio", "ulivo", "vetiver", "zaffiro", "ametista", "bronzo", "carminio", "denim", "ebano", "fiordaliso", "glicine", "ginepro"]
NOUNS = {"en": ["the {t} room", "the {t} report", "the {t} invoice", "the {t} banner", "the {t} schedule", "the {t} contract", "the {t} samples", "the {t} badge list", "the {t} menu", "the {t} manual"],
         "it": ["la sala {t}", "il rapporto {t}", "la fattura {t}", "lo striscione {t}", "il calendario {t}", "il contratto {t}", "i campioni {t}", "l'elenco {t}", "il menu {t}", "il manuale {t}"]}


def make(seed: int = 2026, count: int = 30):
    rng = random.Random(seed)
    tasks, specs = [], {}
    for n in range(count):
        lang = "en" if n % 2 == 0 else "it"
        L = LANGS[lang]
        k = rng.randint(5, 12)
        words = rng.sample(THINGS, k + 6)
        keys = words[:k]
        subs = [{"id": f"t{i}", "key": keys[i], "text": L["task"].format(verb=rng.choice(L["verbs"]), obj=rng.choice(NOUNS[lang]).format(t=keys[i]))} for i in range(k)]
        deps = []
        for j in range(1, k):
            if rng.random() < 0.55:
                deps.append([rng.randrange(0, j), j])                       # task i must be done before task j
        done_keys, avoid_keys = words[k:k + 2], words[k + 2:k + 4]
        parts = [L["intro"].format(ctx="")]
        for s in rng.sample(subs, len(subs)):                                # the tasks come in the request in a different order from the work
            parts.append(rng.choice(L["filler"]) + s["text"] + ".")
        for a, b in deps:
            form = L["after"] if rng.random() < 0.5 else L["before"]
            parts.append(form.format(a=subs[a]["text"].lower(), b=subs[b]["text"].lower()))
        for x in done_keys:
            parts.append(L["done"].format(x=rng.choice(NOUNS[lang]).format(t=x)))
        for x in avoid_keys:
            parts.append(L["avoid"].format(x=rng.choice(NOUNS[lang]).format(t=x)))
        pad = 0
        while sum(len(p.split()) for p in parts) < rng.randint(330, 700):
            parts.insert(1 + pad % max(1, len(parts) - 1), rng.choice(L["filler"]).strip())
            pad += 1
        parts.append(L["fmt"])
        tid = f"decompose_{n + 1:02d}_{lang}"
        specs[tid] = {"keys": keys, "before": deps, "absent": done_keys + avoid_keys, "max_steps": k + 3}
        tasks.append({"id": tid, "category": "decompose", "prompt": " ".join(parts), "max_turns": 6, "files": {},
                      "checks": [{"type": "command", "cmd": '{python} "{eval}/fixtures/decompose_check.py" "{eval}/fixtures/decompose/' + tid + '.json"', "timeout": 30}]})
    return tasks, specs


def main() -> None:
    tasks, specs = make()
    (HERE / "decompose").mkdir(exist_ok=True)
    for tid, spec in specs.items():
        (HERE / "decompose" / f"{tid}.json").write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    out = HERE.parent / "sets" / "decompose.json"
    out.write_text(json.dumps({"name": "decompose", "version": "1", "description": "Long requests with hidden sub-tasks, dependencies, constraints and distractors: the model writes plan.json and the check looks for each task, the order, the tasks that must not be planned and a plan that is not padded. A development set, not a benchmark.", "tasks": tasks}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(tasks)} tasks written to {out}")


if __name__ == "__main__":
    main()
