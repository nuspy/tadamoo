"""A name with a # in front is a contact the person has: their phones and emails go to the model with the message."""
from serve import contact_refs
from tadamoo.contacts import _fold


class Book:
    def __init__(self, *items):
        self.items = items

    def find(self, query, limit=5):
        q = _fold(query)
        return [c for c in self.items if q in _fold(c["name"]).split() or q == _fold(c["name"]) or _fold(c["name"]).startswith(q)][:limit]


def c(name, phones=("+36201112222",), emails=("m@example.com",), org=""):
    return {"name": name, "organization": org, "role": "", "phones": [{"number": n, "label": ""} for n in phones], "emails": [{"address": e, "label": ""} for e in emails]}


def test_a_contact_named_with_a_hash_comes_with_its_phones_and_emails():
    note = contact_refs.note_for("scrivi una email a #Martina per domani", Book(c("Martina Rossi", org="Studio Rossi")))
    assert "#Martina: Martina Rossi (Studio Rossi). Phones: +36201112222. Emails: m@example.com." in note
    assert note.startswith("\n\n[Contacts the person named with #")


def test_a_name_of_two_words_is_found_whole():
    note = contact_refs.note_for("telefona a #Martina Rossi, grazie", Book(c("Martina Rossi"), c("Martina Bianchi", ("+36203334444",))))
    assert "#Martina Rossi: Martina Rossi" in note and "Bianchi" not in note


def test_more_than_one_match_asks_which():
    note = contact_refs.note_for("chiama #Martina", Book(c("Martina Rossi"), c("Martina Bianchi")))
    assert "more than one contact matches (Martina Rossi; Martina Bianchi)" in note


def test_a_hash_that_names_no_contact_is_left_alone():
    book = Book(c("Martina Rossi"))
    for text in ("#include <stdio.h>", "# Titolo", "issue #42 e #1", "nessun cancelletto", "a#b", "#Nobody"):
        assert contact_refs.note_for(text, book) == "", text
    assert contact_refs.note_for("#Martina", None) == ""


def test_the_same_contact_twice_is_told_once():
    note = contact_refs.note_for("#Martina e ancora #martina", Book(c("Martina Rossi")))
    assert note.count("Martina Rossi") == 1
