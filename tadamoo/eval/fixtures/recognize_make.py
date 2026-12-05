"""Makes the `recognize` task set (night N2): 300 small recognition tasks in English and Italian, with a gold answer a program can compare: entities in a sentence (as JSON), the intent of a
message (a label) and the language of a text (a code). The model writes answer.txt; recognize_check.py judges it.

    python -m tadamoo.eval.fixtures.recognize_make        writes tadamoo/eval/sets/recognize.json and tadamoo/eval/fixtures/recognize/<id>.json"""
from __future__ import annotations

import json
import random
from pathlib import Path

HERE = Path(__file__).resolve().parent
PEOPLE = ["Marta Bellini", "Luca Ferrara", "Giulia Conti", "Paolo Riva", "Sofia Greco", "Daniel Hughes", "Emma Clarke", "Oliver Grant", "Chloe Baker", "Henry Walsh"]
ORGS = ["Cantina Verdi", "Officine Rossi", "Studio Alba", "Harbour Books", "North Gate Ltd", "Bluebird Cafe", "Linea Nova", "Stonebridge Labs"]
DATES = {"en": ["March 3, 2027", "June 18, 2026", "11 November 2026", "April 9, 2027"], "it": ["3 marzo 2027", "18 giugno 2026", "11 novembre 2026", "9 aprile 2027"]}
AMOUNTS = ["120 euro", "45 euro", "2,300 euro", "89 euro", "15 euro", "760 euro"]
SENT = {"en": ["{person} from {org} signed the contract on {date} for {amount}.", "On {date}, {org} paid {amount} to {person}.", "{person} will meet {org} on {date} to discuss a budget of {amount}."],
        "it": ["{person} di {org} ha firmato il contratto il {date} per {amount}.", "Il {date} {org} ha pagato {amount} a {person}.", "{person} incontrerà {org} il {date} per parlare di un budget di {amount}."]}
INTENTS = {
    "book_table": {"en": ["Could I book a table for four tomorrow evening?", "I would like to reserve a table for two on Friday."], "it": ["Posso prenotare un tavolo per quattro domani sera?", "Vorrei riservare un tavolo per due venerdì."]},
    "cancel_order": {"en": ["Please cancel my order, I do not need it any more.", "I want to cancel the order I made yesterday."], "it": ["Per favore annullate il mio ordine, non mi serve più.", "Voglio annullare l'ordine fatto ieri."]},
    "ask_price": {"en": ["How much does the large package cost?", "What is the price of the monthly plan?"], "it": ["Quanto costa il pacco grande?", "Qual è il prezzo del piano mensile?"]},
    "complain": {"en": ["The parcel arrived broken and nobody answers my emails.", "This is the third time the service has failed, I am very unhappy."],
                 "it": ["Il pacco è arrivato rotto e nessuno risponde alle mie email.", "È la terza volta che il servizio non funziona, sono molto scontento."]},
    "thanks": {"en": ["Thank you so much, everything was perfect.", "Many thanks for your quick help."], "it": ["Grazie mille, è stato tutto perfetto.", "Molte grazie per l'aiuto rapido."]},
    "opening_hours": {"en": ["What time do you open on Sundays?", "Until when are you open tonight?"], "it": ["A che ora aprite la domenica?", "Fino a che ora siete aperti stasera?"]}}
LANGTEXT = {"en": "The weather is mild and the market opens early in the morning.", "it": "Il tempo è mite e il mercato apre presto la mattina.", "de": "Das Wetter ist mild und der Markt öffnet früh am Morgen.",
            "fr": "Le temps est doux et le marché ouvre tôt le matin.", "es": "El tiempo es suave y el mercado abre temprano por la mañana."}


def make(seed: int = 2026):
    rng = random.Random(seed)
    tasks, specs = [], {}

    def add(n, lang, kind, prompt, spec):
        tid = f"recognize_{kind}_{n:03d}_{lang}"
        specs[tid] = spec
        tasks.append({"id": tid, "category": "recognize-" + kind, "prompt": prompt, "max_turns": 3, "files": {},
                      "checks": [{"type": "command", "cmd": '{python} "{eval}/fixtures/recognize_check.py" "{eval}/fixtures/recognize/' + tid + '.json"', "timeout": 30}]})
    for n in range(120):
        lang = "en" if n % 2 == 0 else "it"
        g = {"person": rng.choice(PEOPLE), "org": rng.choice(ORGS), "date": rng.choice(DATES[lang]), "amount": rng.choice(AMOUNTS)}
        text = rng.choice(SENT[lang]).format(**g)
        add(n, lang, "entities", f"Extract the person, the organisation, the date and the amount from this sentence, exactly as written in it: \"{text}\" "
            "Save a JSON object with the keys person, org, date and amount in a file called answer.txt and write nothing else.", {"kind": "fields", "gold": g})
    for n in range(120):
        lang = "en" if n % 2 == 0 else "it"
        label = rng.choice(sorted(INTENTS))
        text = rng.choice(INTENTS[label][lang])
        add(n, lang, "intent", f"Classify the intent of this customer message as exactly one of: {', '.join(sorted(INTENTS))}. Message: \"{text}\" Save only the label in a file called answer.txt.",
            {"kind": "label", "gold": label})
    for n in range(60):
        code = sorted(LANGTEXT)[n % 5]
        add(n, "en" if n % 2 == 0 else "it", "language", f"Which language is this text written in? Answer with the two-letter code (en, it, de, fr or es) only, saved in a file called answer.txt. Text: \"{LANGTEXT[code]}\"",
            {"kind": "label", "gold": code})
    return tasks, specs


def main() -> None:
    tasks, specs = make()
    (HERE / "recognize").mkdir(exist_ok=True)
    for tid, spec in specs.items():
        (HERE / "recognize" / f"{tid}.json").write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    out = HERE.parent / "sets" / "recognize.json"
    out.write_text(json.dumps({"name": "recognize", "version": "1", "description": "Recognition tasks with a gold answer: entities in a sentence, the intent of a message, the language of a text, in English and Italian. "
                               "Generated from templates: a development set, not a public benchmark.", "tasks": tasks}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(tasks)} tasks written to {out}")


if __name__ == "__main__":
    main()
