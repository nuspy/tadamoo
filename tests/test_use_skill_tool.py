"""use_skill: the model starts one of the person's skills when they ask for it by name; a missing value is asked, never invented; the run is queued in the conversation."""
import tempfile
import unittest

from tadamoo.personal_skills.store import PersonalSkills
from tadamoo.personal_skills.use_tool import register_use_skill_tool
from tadamoo.tools.registry import ToolRegistry

SCRIPT = "def main(params):\n    return 'ok'\n"


class UseSkillTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = PersonalSkills(self.tmp.name)
        self.store.save({"name": "Fogli di consegna", "description": "x", "params": [{"name": "foto", "label": "Foto del foglio", "type": "path", "required": True}]}, SCRIPT)
        self.store.save({"name": "Saluta", "description": "x", "params": [{"name": "chi", "label": "Chi", "type": "text", "default": "Mario"}]}, SCRIPT)
        self.started = []
        self.registry = ToolRegistry(default_timeout=None)
        register_use_skill_tool(self.registry, self.store, lambda turn, skill: self.started.append((turn, skill)))

    def test_a_skill_named_in_words_is_queued_with_its_values(self):
        out = self.registry.execute("use_skill", {"name": "fogli di consegna", "values": {"foto": "C:/foglio.png"}})
        self.assertIn("queued", out)
        turn, skill = self.started[0]
        self.assertEqual((skill["name"], skill["values"]["foto"]["value"]), ("Fogli di consegna", "C:/foglio.png"))
        self.assertIn("Foto del foglio = C:/foglio.png", skill["display"])
        self.assertTrue(skill["script"].startswith("def main"))

    def test_a_value_that_is_missing_is_asked_and_nothing_starts(self):
        out = self.registry.execute("use_skill", {"name": "Fogli di consegna"})
        self.assertIn("no value for: Foto del foglio", out["error"])
        self.assertEqual(self.started, [])

    def test_a_default_is_enough_a_part_of_the_name_is_enough_and_an_unknown_name_lists_the_skills(self):
        self.assertIn("queued", self.registry.execute("use_skill", {"name": "saluta"}))
        self.assertIn("queued", self.registry.execute("use_skill", {"name": "fogli", "values": {"foto": "C:/f.png"}}))
        out = self.registry.execute("use_skill", {"name": "inesistente"})
        self.assertIn("Fogli di consegna", out["error"])
        self.assertEqual(len(self.started), 2)


if __name__ == "__main__":
    unittest.main()


class FindTest(unittest.TestCase):
    ROWS = [{"slug": "fogli-di-consegna", "name": "Fogli di consegna", "description": "Quando ho un foglio di consegna da caricare nel magazzino"},
            {"slug": "fatture", "name": "Fatture del mese", "description": "Scarica le fatture del mese e le salva nella cartella"},
            {"slug": "saluta", "name": "Saluta", "description": "Saluta una persona"}]

    def test_exact_part_typo_and_description(self):
        from tadamoo.personal_skills.find import find
        pick = lambda q: (find(self.ROWS, q)[0] or {}).get("slug")
        self.assertEqual(pick("Fogli di consegna"), "fogli-di-consegna")
        self.assertEqual(pick("fogli"), "fogli-di-consegna")                              # a part of the name
        self.assertEqual(pick("la skill fogli di consegnia"), "fogli-di-consegna")        # a typo
        self.assertEqual(pick("quella per caricare il foglio nel magazzino"), "fogli-di-consegna")      # what it does
        self.assertEqual(pick("scarica le fatture"), "fatture")

    def test_when_two_fit_equally_or_none_fits_nothing_is_guessed(self):
        from tadamoo.personal_skills.find import find
        rows = self.ROWS + [{"slug": "fogli-2", "name": "Fogli di ritiro", "description": "Quando ho un foglio di ritiro da caricare"}]
        row, candidates = find(rows, "carica il foglio")
        self.assertIsNone(row)
        self.assertEqual({c["slug"] for c in candidates}, {"fogli-di-consegna", "fogli-2"})
        self.assertEqual(find(self.ROWS, "prenota un volo"), (None, []))
        self.assertEqual(find([], "x"), (None, []))
