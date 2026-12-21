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
