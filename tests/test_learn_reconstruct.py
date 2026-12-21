"""Learn a Skill, from the events of a recording to the draft: the steps in words, the variables, the loops. Cross-platform (no desktop)."""
import json
import unittest
from pathlib import Path

from tadamoo.learn import reconstruct


def win(t, app, title, **kw):
    return {"kind": "window", "t": t, "app": app, "title": title, "browser": False, "elevated": False, **kw}


def field(label, cls="WindowsForms10.EDIT.app", ident="100", pw=False):
    return {"r": "Pane", "n": "", "label": label, "id": ident, "cls": cls, "pw": pw, "app": "stock.exe", "win": "Magazzino", "path": [{"r": "Window", "n": "Magazzino"}]}


def button(name, ident="200"):
    return {"r": "Pane", "n": name, "label": "", "id": ident, "cls": "WindowsForms10.BUTTON.app", "pw": False, "app": "stock.exe", "win": "Magazzino", "path": []}


def click(t, el):
    return {"kind": "click", "t": t, "button": "left", "x": 1, "y": 1, "count": 1, "element": el}


def text(t, value, el):
    return {"kind": "text", "t": t, "value": value, "field": el}


def sheet_events(codes, said_loop=False):
    """The example of the plan: sign in, open the form, then for each article type its code and press Add."""
    ev = [win(0.1, "stock.exe", "Magazzino"), click(1, field("Utente", ident="10")), text(1.5, "mario", field("Utente", ident="10")),
          click(2.5, field("Password", ident="11", pw=True)), {"kind": "text", "t": 3, "secret": True, "field": {**field("Password", ident="11", pw=True), "n": ""}},
          click(4, button("Accedi", "12")), click(6, button("Nuovo articolo", "13"))]
    t = 8.0
    for c in codes:
        ev += [click(t, field("Codice", ident="20")), text(t + 0.4, c, field("Codice", ident="20")), click(t + 2, button("Aggiungi", "21"))]
        t += 4
    if said_loop:
        ev += [{"kind": "narration", "t": 7.0, "end": 7.8, "text": "comincia un ciclo", "keywords": ["loop_start"]},
               {"kind": "narration", "t": t, "end": t + 1, "text": "fine del ciclo", "keywords": ["loop_end"]}]
    return ev


class ReconstructTest(unittest.TestCase):
    def kinds(self, steps):
        return [s["kind"] for s in steps]

    def test_the_example_becomes_login_form_and_a_loop_over_the_articles(self):
        d = reconstruct.build(sheet_events(["ABC123", "X9", "K77"]), {"lang": "it", "name": "Fogli"})
        self.assertEqual(self.kinds(d["steps"]), ["window", "type", "secret", "click", "click", "loop"])
        user, secret = d["steps"][1], d["steps"][2]
        self.assertEqual((user["value"], user["focus"], user["target"]["name"]), ("mario", "click", "Utente"))           # the click that put the cursor there is part of the typing
        self.assertNotIn("var", user)                                                                                      # a user name typed once is not a variable
        self.assertEqual(secret["secret"], {"vault": None})
        loop = d["steps"][5]
        self.assertEqual((loop["seen"], self.kinds(loop["body"])), (3, ["type", "click"]))
        var = d["variables"][0]
        self.assertEqual((var["name"], var["label"], var["examples"], var["source"], var["loop"]), ("codice", "Codice", ["ABC123", "X9", "K77"], "unset", "L1"))
        self.assertEqual(d["inputs"], [{"name": "L1", "type": "list", "columns": ["codice"], "loop": "L1"}])
        self.assertEqual(d["checks"], [{"kind": "count", "loop": "L1"}])
        self.assertIn("secrets:1", d["notes"])

    def test_the_words_of_the_steps(self):
        d = reconstruct.build(sheet_events(["ABC123", "X9"]), {"lang": "it"})
        self.assertEqual([s["text"] for s in d["steps"][:5]], ["Passa al programma «Magazzino» (stock.exe)", "Scrivi «mario» nel campo «Utente»", "Scrivi la password nel campo «Password»",
                                                               "Clicca «Accedi»", "Clicca «Nuovo articolo»"])
        self.assertEqual(d["steps"][5]["body"][0]["text"], "Scrivi il valore «Codice» (esempio: ABC123) nel campo «Codice»")
        en = reconstruct.build(sheet_events(["ABC123", "X9"]), {"lang": "en"})
        self.assertEqual(en["steps"][3]["text"], "Click “Accedi”")

    def test_a_loop_the_person_said_holds_one_turn_and_marks_its_value(self):
        d = reconstruct.build(sheet_events(["ABC123"], said_loop=True), {"lang": "it"})
        self.assertEqual(self.kinds(d["steps"]), ["window", "type", "secret", "click", "click", "loop"])
        self.assertEqual((d["steps"][5]["seen"], self.kinds(d["steps"][5]["body"])), (1, ["type", "click"]))
        self.assertEqual(d["variables"][0]["loop"], "L1")

    def test_a_value_the_person_marks_or_says_changes_outside_a_loop(self):
        ev = [win(0.1, "stock.exe", "Magazzino"), click(1, field("Cliente", ident="30")), text(1.5, "Rossi", field("Cliente", ident="30")), {"kind": "mark", "t": 2.0, "name": "variable"},
              click(3, field("Nota", ident="31")), text(3.5, "urgente", field("Nota", ident="31")),
              {"kind": "narration", "t": 4.0, "end": 5.0, "text": "questo cambia", "keywords": ["variable"]}]
        d = reconstruct.build(ev, {"lang": "it"})
        self.assertEqual([v["name"] for v in d["variables"]], ["cliente", "nota"])
        self.assertEqual([i["name"] for i in d["inputs"]], ["cliente", "nota"])
        self.assertEqual(d["variables"][1]["reason"], "said")

    def test_a_source_said_aloud_is_taken(self):
        ev = [win(0.1, "stock.exe", "Magazzino"), click(1, field("Codice", ident="20")), text(1.5, "A1", field("Codice", ident="20")),
              {"kind": "narration", "t": 2.0, "end": 3.5, "text": "questo cambia, lo prendo dalla foto", "keywords": ["variable", "photo"]}]
        d = reconstruct.build(ev, {"lang": "it"})
        v = d["variables"][0]
        self.assertEqual((v["name"], v["source"]), ("codice", "photo"))
        self.assertEqual(d["steps"][1]["said"], ["questo cambia, lo prendo dalla foto"])

    def test_a_page_opened_by_a_click_is_an_expectation_and_one_typed_is_a_step(self):
        web = {"role": "link", "name": "Ordini", "dom_id": ""}
        link = {"r": "Hyperlink", "n": "Ordini", "app": "chrome.exe", "win": "Home", "web": web, "path": []}
        ev = [win(0.1, "chrome.exe", "Home - Google Chrome", browser=True), {"kind": "page", "t": 0.3, "url": "https://x.test/", "title": "Home"}, click(2, link),
              {"kind": "page", "t": 2.8, "url": "https://x.test/ordini", "title": "Ordini"}, {"kind": "page", "t": 9.0, "url": "https://y.test/", "title": "Y"}]
        d = reconstruct.build(ev, {"lang": "it"})
        self.assertEqual(self.kinds(d["steps"]), ["window", "goto", "click", "goto"])
        self.assertEqual(d["steps"][2]["expect"], {"page": "https://x.test/ordini"})
        self.assertEqual(d["steps"][2]["target"], {"app": "chrome.exe", "win": "Home", "role": "link", "name": "Ordini", "web": True})
        self.assertEqual(d["steps"][3]["url"], "https://y.test/")

    def test_repeated_keys_alone_are_not_a_loop_and_an_unnamed_click_is_said(self):
        anon = {"r": "Pane", "n": "", "label": "", "id": "", "cls": "x", "app": "a.exe", "win": "W", "path": []}
        ev = [win(0.1, "a.exe", "W"), {"kind": "key", "t": 1, "key": "tab"}, {"kind": "key", "t": 2, "key": "enter"}, {"kind": "key", "t": 3, "key": "tab"}, {"kind": "key", "t": 4, "key": "enter"},
              click(5, anon)]
        d = reconstruct.build(ev, {"lang": "it"})
        self.assertEqual(self.kinds(d["steps"]), ["window", "key", "key", "key", "key", "click"])
        self.assertEqual(d["steps"][5]["warn"], "unnamed")

    def test_a_wait_and_an_empty_value_said_aloud_become_a_step_and_a_rule(self):
        ev = [win(0.1, "stock.exe", "Magazzino"), click(1, button("Cerca", "12")), click(3, field("Quantita", ident="40")), text(3.5, "5", field("Quantita", ident="40")),
              {"kind": "narration", "t": 1.5, "end": 2.8, "text": "Aspetta che compaia l'elenco.", "keywords": ["wait"]},
              {"kind": "narration", "t": 4.0, "end": 5.5, "text": "se è vuoto lascia stare", "keywords": ["if_empty"]}]
        d = reconstruct.build(ev, {"lang": "it"})
        self.assertEqual(self.kinds(d["steps"]), ["window", "click", "wait", "type"])
        self.assertEqual((d["steps"][2]["what"], d["steps"][2]["text"]), ("compaia l'elenco", "Aspetta che compaia l'elenco"))
        v = d["variables"][0]
        self.assertEqual((v["name"], v["skip_if_empty"]), ("quantita", True))

    def test_a_recording_made_for_real_builds_a_draft(self):
        keep = Path("D:/TMP/learn_keep/rec/events.jsonl")
        if not keep.exists():
            self.skipTest("no kept recording")
        from tadamoo.learn import events
        d = reconstruct.build(events.read(keep), {"lang": "en"})
        self.assertTrue(d["steps"])
        json.dumps(d)


if __name__ == "__main__":
    unittest.main()
