"""Learn a Skill, the draft: what the person changes, what is still undecided, and the questions that ask for it (cross-platform)."""
import unittest

import json

from tadamoo.learn import draft, publish, reconstruct
from tadamoo.personal_skills import check as script_check
from tests.test_learn_reconstruct import sheet_events


def fresh(codes=("ABC123", "X9", "K77"), lang="it"):
    return reconstruct.build(sheet_events(list(codes)), {"lang": lang})


class DraftTest(unittest.TestCase):
    def codes(self, d):
        return [(b["code"], b["ref"]) for b in draft.blockers(d)]

    def test_what_is_undecided_in_a_fresh_draft(self):
        self.assertEqual(self.codes(fresh()), [("name", ""), ("description", ""), ("source", "codice"), ("secret", "s3")])

    def test_edits_change_a_copy_and_a_refused_edit_changes_nothing(self):
        d = fresh()
        e = draft.edit(d, {"op": "set_var", "name": "codice", "source": "photo"})
        self.assertEqual(draft.var(d, "codice")["source"], "unset")
        self.assertEqual(draft.var(e, "codice")["source"], "photo")
        for bad in ({"op": "set_var", "name": "codice", "source": "telepathy"}, {"op": "set_var", "name": "nope"}, {"op": "set_var", "name": "codice", "new_name": "Bad Name"},
                    {"op": "make_variable", "id": "s4"}, {"op": "set_secret", "id": "s3", "vault": "bad/"}, {"op": "delete_step", "id": "s99"}, {"op": "fly"}):
            with self.assertRaises(draft.DraftError, msg=bad):
                draft.edit(d, bad)

    def test_a_vault_entry_is_stored_as_entry_dot_field_so_the_vault_can_fill_it(self):
        d = fresh()
        stored = lambda vault: draft.step(draft.edit(d, {"op": "set_secret", "id": "s3", "vault": vault}), "s3")["secret"]["vault"]   # noqa: E731
        self.assertEqual(stored("Magazzino"), "Magazzino.password")                  # a name alone is the entry's password
        self.assertEqual(stored("Magazzino.password"), "Magazzino.password")
        self.assertEqual(stored("api-key.value"), "api-key.value")
        self.assertEqual(stored("ask"), "ask")
        for bad in ("Mio Magazzino", "my.app.password", "a/b", "", "Magazzino.Password"):   # what the vault could not find: it would be typed as text
            with self.assertRaises(draft.DraftError, msg=bad):
                draft.edit(d, {"op": "set_secret", "id": "s3", "vault": bad})

    def test_the_questions_lead_to_a_skill_with_nothing_undecided(self):
        d = fresh()
        asked = []
        for _ in range(10):
            qs = draft.questions(d)
            if not qs:
                break
            q = qs[0]
            asked.append(q["code"])
            if q["code"] in ("name", "description"):
                d = draft.answer(d, q["id"], text="Carica i fogli" if q["code"] == "name" else "Quando ho un foglio di consegna da caricare")
            elif q["code"] == "secret":
                d = draft.answer(d, q["id"], text="Magazzino.password")
            else:
                d = draft.answer(d, q["id"], choice=[a["op"]["source"] for a in q["answers"]].index("photo"))
        self.assertEqual(asked, ["name", "description", "source", "secret"])
        self.assertEqual(draft.blockers(d), [])
        self.assertEqual((d["name"], draft.var(d, "codice")["source"], draft.step(d, "s3")["secret"]), ("Carica i fogli", "photo", {"vault": "Magazzino.password"}))
        with self.assertRaises(draft.DraftError):
            draft.answer(d, "source:codice", choice=0)                                      # already answered

    def test_a_loop_that_reads_from_a_photo_takes_no_per_row_question_for_a_fixed_column(self):
        d = fresh()
        q = [x for x in draft.questions(d) if x["code"] == "source"][0]
        self.assertEqual([a["op"]["source"] for a in q["answers"]], ["ask", "photo", "file"])      # a loop gets its rows from the person, a picture or a file
        self.assertIn("«ABC123»", q["text"])

    def test_a_rule_needs_its_words_and_a_name_can_change(self):
        d = draft.edit(fresh(), {"op": "set_var", "name": "codice", "source": "rule"})
        self.assertIn(("rule", "codice"), self.codes(d))
        d = draft.edit(d, {"op": "set_var", "name": "codice", "rule": "le prime sei lettere dell'articolo", "new_name": "articolo"})
        self.assertNotIn(("rule", "articolo"), self.codes(d))
        self.assertEqual(draft.step(d, "s6")["var"] if draft.step(d, "s6")["kind"] != "loop" else draft.step(d, "s6")["var"], "articolo")

    def test_steps_can_be_reworded_confirmed_made_variable_fixed_and_deleted(self):
        d = fresh()
        d = draft.edit(d, {"op": "set_step", "id": "s5", "text": "Apri il modulo degli articoli", "confirm": True})
        self.assertEqual((draft.step(d, "s5")["text"], draft.step(d, "s5")["confirm"]), ("Apri il modulo degli articoli", True))
        d = draft.edit(d, {"op": "make_variable", "id": "s2"})                              # the user name becomes a value that changes
        self.assertEqual([v["name"] for v in d["variables"]], ["codice", "utente"])
        self.assertIn(("source", "utente"), self.codes(d))
        d = draft.edit(d, {"op": "make_fixed", "id": "s2"})
        self.assertEqual([v["name"] for v in d["variables"]], ["codice"])
        d = draft.edit(d, {"op": "delete_step", "id": "s1"})
        self.assertEqual(d["steps"][0]["kind"], "type")
        d = draft.edit(d, {"op": "set_meta", "name": "  Fogli  "})
        self.assertEqual(d["name"], "Fogli")
        self.assertEqual(d["inputs"][0]["name"], "L1")


class PublishTest(unittest.TestCase):
    def decided(self, source="photo"):
        d = fresh()
        d = draft.edit(d, {"op": "set_meta", "name": "Fogli di consegna", "description": "Quando ho un foglio di consegna da caricare"})
        d = draft.edit(d, {"op": "set_var", "name": "codice", "source": source})
        return draft.edit(d, {"op": "set_secret", "id": "s3", "vault": "Magazzino.password"})

    def test_an_undecided_draft_is_not_published(self):
        with self.assertRaises(draft.DraftError) as e:
            publish.build(fresh())
        self.assertIn("source codice", str(e.exception))

    def test_the_skill_has_its_parameters_and_a_plan_the_player_can_read(self):
        spec, script = publish.build(self.decided("photo"))
        self.assertEqual([(p["name"], p["type"]) for p in spec["params"] if p["name"] != "assisted"], [("rows_l1", "path")])
        self.assertEqual(script_check.check(script), [])
        import ast
        tree = ast.parse(script)
        literal = next(n.value.args[0] for n in tree.body if isinstance(n, ast.Assign) and n.targets[0].id == "PLAN")
        plan = json.loads(ast.literal_eval(literal))
        self.assertEqual([s["kind"] for s in plan["steps"]], ["window", "type", "secret", "click", "click", "loop"])
        self.assertEqual(plan["steps"][2]["secret"], {"vault": "Magazzino.password"})
        self.assertEqual(plan["inputs"][0]["param"], "rows_l1")
        self.assertNotIn("t", plan["steps"][1])                                    # what only the review needed is left out
        self.assertEqual(plan["variables"]["codice"]["source"], "photo")

    def test_a_list_asked_in_chat_is_text_and_a_scalar_asked_each_time_is_a_parameter(self):
        spec, _ = publish.build(self.decided("ask"))
        self.assertEqual([(p["name"], p["type"]) for p in spec["params"] if p["name"] != "assisted"], [("rows_l1", "text")])
        d = draft.edit(self.decided("ask"), {"op": "make_variable", "id": "s2"})
        d = draft.edit(d, {"op": "set_var", "name": "utente", "source": "ask"})
        self.assertEqual([p["name"] for p in publish.build(d)[0]["params"] if p["name"] != "assisted"], ["rows_l1", "utente"])


if __name__ == "__main__":
    unittest.main()


class ChatToolsTest(unittest.TestCase):
    """The review from the chat: the model lists, asks the person, records their answer, publishes."""

    def test_the_questions_are_asked_one_by_one_and_the_skill_is_made(self):
        import tempfile
        from pathlib import Path
        from tadamoo.learn import events, manager
        from tadamoo.learn.tools import register_learn_tools
        from tadamoo.personal_skills.store import PersonalSkills
        from tadamoo.tools.registry import ToolRegistry
        with tempfile.TemporaryDirectory() as d:
            base = Path(d) / "learn"
            rec = base / events.new_id("Righe")
            rec.mkdir(parents=True)
            with open(rec / "events.jsonl", "w", encoding="utf-8") as f:
                for e in sheet_events(["A1", "B2"]):
                    f.write(json.dumps(e) + "\n")
            events.write_json(rec / "meta.json", {"name": "Righe", "lang": "it", "started": "2026-12-21T10:00:00"})
            events.write_json(rec / "status.json", {"state": "stopped"})
            saved = manager.MANAGER
            manager.MANAGER = manager.LearnManager(base, skills=PersonalSkills(Path(d) / "skills"))
            self.addCleanup(lambda: setattr(manager, "MANAGER", saved))
            registry = ToolRegistry(default_timeout=None)
            register_learn_tools(registry)
            listed = registry.execute("learn_review", {})
            self.assertEqual(listed["recordings"][0]["id"], rec.name)
            view = registry.execute("learn_review", {"id": rec.name})
            self.assertEqual(view["undecided"], 3)
            self.assertEqual([q["id"] for q in view["questions"]], ["description:", "source:codice", "secret:s3"])
            q = view["questions"][1]
            self.assertEqual(q["choices"][1], "Da una foto o scansione")
            self.assertIn("error", registry.execute("learn_publish", {"id": rec.name}))                    # not while something is undecided
            registry.execute("learn_answer", {"id": rec.name, "question": "description:", "text": "Quando ho un foglio da caricare"})
            registry.execute("learn_answer", {"id": rec.name, "question": "source:codice", "choice": 1})
            last = registry.execute("learn_answer", {"id": rec.name, "question": "secret:s3", "text": "Magazzino.password"})
            self.assertEqual(last["undecided"], 0)
            done = registry.execute("learn_publish", {"id": rec.name})
            self.assertEqual(done["slug"], "righe")
            self.assertTrue((Path(d) / "skills" / "righe" / "skill.py").is_file())
