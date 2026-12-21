"""Learn a Skill, the player: a plan made from a recording is run against a stand-in for the harness's tools (the same words the real desktop and browser tools answer with), and what it
does is checked call by call. Cross-platform."""
import ast
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tadamoo" / "personal_skills" / "runtime"))

import tadamoo_learn as player  # noqa: E402
from tadamoo.learn import draft, publish, reconstruct  # noqa: E402
from tests.test_learn_reconstruct import sheet_events  # noqa: E402

WINDOWS = "[1] 'Magazzino' - stock.exe - 800x600 at 0,0 - in front\n[2] 'Note' - notepad.exe - 400x300 at 10,10"
TREE = """Elements of 'Magazzino' (stock.exe); click one by its number with computer_click(element=N). The numbers end when something is clicked, typed or scrolled.
[1] Text 'Utente' (50x20 at 10,10)
[2] Pane '' (100x20 at 70,10)
[3] Text 'Password' (50x20 at 10,40)
[4] Pane '' (100x20 at 70,40)
[5] Button 'Accedi' (80x30 at 10,70)
[6] Button 'Nuovo articolo' (80x30 at 10,110)
[7] Text 'Codice' (50x20 at 10,150)
[8] Pane '' (100x20 at 70,150)
[9] Button 'Aggiungi' (80x30 at 10,190)"""


class Fake:
    def __init__(self, tree=TREE, windows=WINDOWS, answers=None, ai=None, docs=None):
        self.tree, self.windows, self.answers, self.ai_answer, self.docs = tree, windows, list(answers or []), ai, docs or {}
        self.calls, self.asked, self.said, self.ai_calls = [], [], [], []

    def tool(self, name, **args):
        self.calls.append((name, args))
        if name == "computer_list_windows":
            return self.windows
        if name == "computer_ui_tree":
            return self.tree
        if name == "read_document":
            return self.docs[args["path"]]
        if name == "computer_clipboard_get":
            return "from the clipboard"
        if name in ("browser_open", "browser_read", "browser_click", "browser_type", "browser_press"):
            return self.page(name, args)
        return "ok"

    def page(self, name, args):
        return getattr(self, "pages", {}).get(name, "URL: https://x.test/\nTitle: x\nElements:")

    def ask(self, question, options):
        self.asked.append((question, list(options)))
        return self.answers.pop(0) if self.answers else (options[0] if options else "")

    def say(self, text):
        self.said.append(text)

    def ai(self, prompt, **inputs):
        self.ai_calls.append((prompt, inputs))
        return self.ai_answer(prompt, inputs) if callable(self.ai_answer) else (self.ai_answer or "")


def decided(source="ask", codes=("ABC123", "X9", "K77"), events=None):
    d = reconstruct.build(events or sheet_events(list(codes)), {"lang": "it"})
    d = draft.edit(d, {"op": "set_meta", "name": "Fogli", "description": "Carica i fogli"})
    d = draft.edit(d, {"op": "set_var", "name": "codice", "source": source})
    d = draft.edit(d, {"op": "set_secret", "id": "s3", "vault": "Magazzino.password"})
    return d


def plan_of(d):
    _, script = publish.build(d)
    tree = ast.parse(script)
    literal = next(n.value.args[0] for n in tree.body if isinstance(n, ast.Assign) and n.targets[0].id == "PLAN")
    return json.loads(ast.literal_eval(literal))


def of(calls, name):
    return [a for n, a in calls if n == name]


class PlayerTest(unittest.TestCase):
    def test_parsing_what_the_tools_say(self):
        self.assertEqual(player.parse_windows(WINDOWS)[0], {"id": 1, "title": "Magazzino", "app": "stock.exe", "front": True})
        tree = player.parse_tree(TREE)
        self.assertEqual((tree[0]["n"], tree[0]["role"], tree[0]["name"]), (1, "text", "Utente"))
        self.assertEqual(player.parse_tree("[4] Edit \"it's\" (1x1 at 0,0) value='x'")[0]["name"], "it's")
        items = player.parse_items('URL: u\nTitle: t\nElements:\n[3] input "Codice articolo" value=ab\n[4] button "Aggiungi"')
        self.assertEqual([(i["ref"], i["kind"], i["name"]) for i in items], [(3, "input", "Codice articolo"), (4, "button", "Aggiungi")])

    def test_a_field_is_found_by_the_text_before_it_and_a_button_by_its_name(self):
        nodes = player.parse_tree(TREE)
        self.assertEqual(player.find_node(nodes, {"role": "pane", "name": "Codice", "label": "Codice"})["n"], 8)
        self.assertEqual(player.find_node(nodes, {"role": "pane", "name": "Aggiungi"})["n"], 9)
        self.assertIsNone(player.find_node(nodes, {"role": "button", "name": "Elimina"}))
        two = player.parse_tree("[1] Button 'Ok' (1x1 at 0,0)\n[2] Button 'Ok' (1x1 at 5,5)")
        with self.assertRaises(ValueError):
            player.find_node(two, {"role": "button", "name": "Ok"})

    def test_a_form_whose_labels_and_fields_are_all_panes_is_read_by_position(self):
        real = """Elements of 'Prova Learn' (powershell.exe); click one by its number.
[1] Window 'Prova Learn' (420x260 at 300,200)
  [2] Pane 'Codice' (39x17 at 328,261)
  [3] Pane '' (220x20 at 428,261)
  [4] Pane 'Password' (54x17 at 328,301)
  [5] Pane '' (220x20 at 428,301)
  [6] Pane 'Aggiungi' (120x23 at 428,351)"""
        nodes = player.parse_tree(real)
        self.assertEqual(nodes[1]["rect"], (39, 17, 328, 261))
        self.assertEqual(player.find_node(nodes, {"role": "pane", "name": "Password", "label": "Password"})["n"], 5)
        self.assertEqual(player.find_node(nodes, {"role": "pane", "name": "Codice", "label": "Codice"})["n"], 3)
        self.assertEqual(player.find_node(nodes, {"role": "pane", "name": "Aggiungi"})["n"], 6)

    def test_the_whole_example_runs_with_the_same_tools_and_a_count_at_the_end(self):
        fake = Fake()
        out = player.play(plan_of(decided()), {"rows_l1": "ABC123\nX9\nK77", "assisted": False}, fake, sleep=lambda s: None)
        self.assertEqual(of(fake.calls, "computer_focus_window"), [{"window": 1}])
        typed = [(a.get("element"), a["text"]) for a in of(fake.calls, "computer_type_text")]
        self.assertEqual(typed, [(2, "mario"), (4, "{{vault:Magazzino.password}}"), (8, "ABC123"), (8, "X9"), (8, "K77")])
        self.assertEqual([a["element"] for a in of(fake.calls, "computer_click")], [5, 6, 9, 9, 9])
        self.assertTrue(any("righe inserite 3" in s for s in fake.said), fake.said)
        self.assertTrue(out.startswith("Fatto."))
        self.assertEqual(fake.asked, [])

    def test_an_assisted_run_shows_each_value_and_takes_the_correction(self):
        fake = Fake(answers=["Sì, scrivilo", "No, correggi", "X10", "Sì, scrivilo"])
        out = player.play(plan_of(decided(codes=("ABC123", "X9", "K77"))), {"rows_l1": "ABC123\nX9\nK77", "assisted": True}, fake, sleep=lambda s: None)
        self.assertEqual([a["text"] for a in of(fake.calls, "computer_type_text") if a["text"][0] not in "m{"], ["ABC123", "X10", "K77"])
        self.assertIn("Correzioni fatte da te: Codice: X9 -> X10", out)
        self.assertEqual(len(fake.asked), 4)

    def test_a_button_marked_for_the_person_is_never_pressed_by_the_player(self):
        d = decided()
        d = draft.edit(d, {"op": "set_step", "id": "s5", "confirm": True})                 # «Nuovo articolo»
        fake = Fake(answers=["Fatto"])
        player.play(plan_of(d), {"rows_l1": "A1", "assisted": False}, fake, sleep=lambda s: None)
        self.assertNotIn(6, [a["element"] for a in of(fake.calls, "computer_click")])
        self.assertTrue(any("Premi tu «Nuovo articolo»" in s for s in fake.said), fake.said)

    def test_a_missing_element_stops_and_asks_instead_of_guessing(self):
        tree = TREE.replace("[6] Button 'Nuovo articolo' (80x30 at 10,110)\n", "")
        fake = Fake(tree=tree, answers=["Salta il passo"])
        player.play(plan_of(decided()), {"rows_l1": "A1", "assisted": False}, fake, sleep=lambda s: None)
        self.assertEqual(len(fake.asked), 1)
        self.assertIn("Non trovo «Nuovo articolo»", fake.asked[0][0])
        fake = Fake(tree=tree, answers=["Ferma"])
        self.assertEqual(player.play(plan_of(decided()), {"rows_l1": "A1", "assisted": False}, fake, sleep=lambda s: None), "Fermata dalla persona.")
        self.assertEqual(of(fake.calls, "computer_type_text")[-1]["text"], "{{vault:Magazzino.password}}")      # nothing was done after the stop

    def test_the_rows_of_a_photo_come_from_the_reader_and_the_model_once(self):
        rows = json.dumps([{"Codice": "P1"}, {"Codice": "P2"}])
        fake = Fake(ai=rows, docs={"C:/foglio.png": "P1\nP2"})
        player.play(plan_of(decided("photo")), {"rows_l1": "C:/foglio.png", "assisted": False}, fake, sleep=lambda s: None)
        self.assertEqual(of(fake.calls, "read_document"), [{"path": "C:/foglio.png", "format": "text"}])
        self.assertEqual(len(fake.ai_calls), 1)
        self.assertEqual([a["text"] for a in of(fake.calls, "computer_type_text")][2:], ["P1", "P2"])

    def test_a_spreadsheet_is_read_like_a_photo_and_a_csv_by_its_columns(self):
        fake = Fake(ai=json.dumps([{"Codice": "S1"}]), docs={"C:/elenco.xlsx": "| Codice |\n| S1 |"})
        player.play(plan_of(decided("file")), {"rows_l1": "C:/elenco.xlsx", "assisted": False}, fake, sleep=lambda s: None)
        self.assertEqual([a["text"] for a in of(fake.calls, "computer_type_text")][2:], ["S1"])
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "elenco.csv").write_text("Codice;Altro\nC1;x\nC2;y\n", encoding="utf-8")
            fake = Fake()
            player.play(plan_of(decided("file")), {"rows_l1": str(Path(d) / "elenco.csv"), "assisted": False}, fake, sleep=lambda s: None)
            self.assertEqual([a["text"] for a in of(fake.calls, "computer_type_text")][2:], ["C1", "C2"])
            self.assertEqual(of(fake.calls, "read_document"), [])

    def test_a_wait_is_said_and_an_empty_value_that_may_be_left_is_left(self):
        plan = {"lang": "it", "variables": {"q": {"label": "Quantità", "source": "ask", "example": "5", "skip_if_empty": True}}, "inputs": [{"name": "q", "type": "text", "param": "q", "source": "ask"}],
                "checks": [], "steps": [{"id": "s1", "kind": "wait", "seconds": 2, "what": "compaia l'elenco"},
                                        {"id": "s2", "kind": "type", "var": "q", "value": "5", "focus": "keyboard", "target": {"label": "Quantità", "name": "Quantità", "role": "pane"}}]}
        slept, fake = [], Fake()
        player.play(plan, {"q": "", "assisted": False}, fake, sleep=slept.append)
        self.assertEqual(slept, [2.0])
        self.assertTrue(any("Aspetto 2 secondi: compaia l'elenco" in s for s in fake.said), fake.said)
        self.assertEqual(of(fake.calls, "computer_type_text"), [])
        fake = Fake(tree=TREE + chr(10) + "[10] Text 'Quantità' (50x20 at 10,230)" + chr(10) + "[11] Pane '' (100x20 at 70,230)")
        plan["steps"][1]["target"]["app"] = "stock.exe"
        player.play(plan, {"q": "7", "assisted": False}, fake, sleep=lambda s: None)
        self.assertEqual([a["text"] for a in of(fake.calls, "computer_type_text")], ["7"])

    def test_a_sheet_with_no_rows_is_said(self):
        fake = Fake(ai="[]", docs={"C:/foglio.png": "nothing"})
        with self.assertRaises(RuntimeError) as e:
            player.play(plan_of(decided("photo")), {"rows_l1": "C:/foglio.png", "assisted": False}, fake, sleep=lambda s: None)
        self.assertIn("Non ho trovato righe", str(e.exception))

    def test_a_page_is_driven_with_the_browser_tools(self):
        web = {"role": "textbox", "name": "Codice articolo", "dom_id": "codice"}
        field = {"r": "Edit", "n": "Codice articolo", "label": "Codice articolo", "id": "codice", "app": "chrome.exe", "win": "Home", "web": web, "path": []}
        add = {"r": "Button", "n": "Aggiungi", "id": "add", "app": "chrome.exe", "win": "Home", "web": {"role": "button", "name": "Aggiungi", "dom_id": "add"}, "path": []}
        ev = [{"kind": "window", "t": 0.1, "app": "chrome.exe", "title": "Home - Google Chrome", "browser": True, "elevated": False},
              {"kind": "page", "t": 0.3, "url": "https://x.test/", "title": "Home"}]
        t = 1.0
        for c in ("A1", "B2"):
            ev += [{"kind": "click", "t": t, "button": "left", "element": field}, {"kind": "text", "t": t + 0.4, "value": c, "field": field}, {"kind": "click", "t": t + 2, "button": "left", "element": add}]
            t += 4
        d = reconstruct.build(ev, {"lang": "it"})
        d = draft.edit(d, {"op": "set_meta", "name": "Pagina", "description": "x"})
        d = draft.edit(d, {"op": "set_var", "name": "codice_articolo", "source": "ask"})
        fake = Fake()
        fake.pages = {"browser_open": 'URL: https://x.test/\nTitle: Home\nElements:\n[1] input "Codice articolo"\n[2] button "Aggiungi"',
                      "browser_read": '[1] input "Codice articolo"\n[2] button "Aggiungi"'}
        player.play(plan_of(d), {"rows_l1": "A1\nB2", "assisted": False}, fake, sleep=lambda s: None)
        self.assertEqual(of(fake.calls, "browser_open"), [{"url": "https://x.test/"}])
        self.assertEqual([(a["ref"], a["text"]) for a in of(fake.calls, "browser_type")], [(1, "A1"), (1, "B2")])
        self.assertEqual([a["ref"] for a in of(fake.calls, "browser_click")], [2, 2])
        self.assertEqual(of(fake.calls, "computer_click"), [])                              # nothing was done on the desktop

    def test_a_date_rule_gives_today_in_the_form_it_was_typed(self):
        from datetime import date
        v = {"example": "21/12/2026", "rule": "oggi"}
        p = player.Player({"lang": "it", "variables": {}, "inputs": [], "steps": []}, {}, Fake())
        self.assertEqual(p.apply_rule(v), date.today().strftime("%d/%m/%Y"))
        fake = Fake(ai="ABCDEF")
        p = player.Player({"lang": "it", "variables": {}, "inputs": [], "steps": []}, {}, fake)
        self.assertEqual(p.apply_rule({"example": "ABCDEF123", "rule": "le prime sei lettere"}), "ABCDEF")
        self.assertEqual(fake.ai_calls[0][1]["rule"], "le prime sei lettere")


if __name__ == "__main__":
    unittest.main()


class PublishedSkillRunsTest(unittest.TestCase):
    """The skill as it is saved and run by the harness: its script in a process of its own, its tool calls answered by the stand-in."""

    def test_the_saved_skill_runs_through_the_runner(self):
        import tempfile
        from tadamoo.personal_skills import runner
        from tadamoo.personal_skills.store import PersonalSkills
        spec, script = publish.build(decided())
        with tempfile.TemporaryDirectory() as d:
            store = PersonalSkills(d)
            saved = store.save(spec, script)
            fake = Fake()

            def tool(name, arguments):
                try:
                    return True, str(fake.tool(name, **arguments))
                except Exception as e:                                  # noqa: BLE001
                    return False, str(e)
            handlers = runner.Handlers(tool=tool, ai=lambda prompt, inputs, cache: fake.ai(prompt, **inputs), ask=fake.ask, say=fake.say)
            result = runner.run(Path(d) / saved["slug"] / "skill.py", {"rows_l1": {"type": "text", "value": "A1\nB2"}, "assisted": {"type": "bool", "value": False}}, handlers, timeout=60)
            self.assertTrue(result.ok, result.error)
            self.assertTrue(result.output.startswith("Fatto."), result.output)
            self.assertEqual([a["text"] for a in of(fake.calls, "computer_type_text")], ["mario", "{{vault:Magazzino.password}}", "A1", "B2"])
            self.assertIn("computer_type_text", [c["name"] for c in result.calls])
