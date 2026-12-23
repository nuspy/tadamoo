"""The models the setup offers to download (voice/engines/setup-choices.json) are the catalog's: the same ids, the same sizes, the same licenses, and the environment each runs
in is the one the installer makes after it. Also the headless installer the setup runs (serve/voice_install.py)."""
import json
import unittest
from pathlib import Path
from unittest import mock

from serve import voice_catalog as vc, voice_engines_env as env, voice_engines_jobs as jobs, voice_install

ROOT = Path(__file__).resolve().parents[2]
CHOICES = json.loads((ROOT / "voice" / "engines" / "setup-choices.json").read_text(encoding="utf-8"))["choices"]


class ChoicesTest(unittest.TestCase):
    def test_every_choice_is_a_model_of_the_catalog_with_its_size_and_license(self):
        for c in CHOICES:
            e = vc.find(c["id"])
            self.assertIsNotNone(e, c["id"])
            self.assertAlmostEqual(c["weights_gb"], e["size"] / 1e9, delta=0.1, msg=c["id"])
            self.assertEqual(c["noncommercial"], e["noncommercial"], c["id"])

    def test_the_environment_of_a_choice_is_the_one_the_installer_makes_after_its_model(self):
        installer = jobs.Installer()
        for c in CHOICES:
            e = vc.find(c["id"])
            self.assertEqual(c["env"], installer.env_for(e["engine"]) if e["selectable"] else None, c["id"])
            if c["env"]:
                self.assertIn(c["env"], env.manifest()["engines"])
                self.assertEqual(c["manual_step"], bool(env.manifest()["engines"][c["env"]].get("then")), c["id"])

    def test_both_languages_have_a_name(self):
        for c in CHOICES:
            self.assertTrue(c["name"]["it"] and c["name"]["en"], c["id"])

    def test_the_heavy_models_are_all_offered(self):
        heavy = {e["id"] for e in vc.CATALOG if e["kind"] == "model" and e["selectable"] is not False and jobs.Installer().env_for(e["engine"])}
        self.assertTrue(heavy <= {c["id"] for c in CHOICES} | {"cohere-transcribe-2-nano-web"}, heavy - {c["id"] for c in CHOICES})


class HeadlessTest(unittest.TestCase):
    def test_a_model_without_a_license_acceptance_is_not_downloaded(self):
        plan = {"ok": True, "problems": [], "remaining_bytes": 10, "token": "t", "noncommercial": False}
        with mock.patch.object(voice_install.downloads, "plan", return_value=plan), mock.patch.object(voice_install.downloads, "Downloader") as d:
            self.assertFalse(voice_install._download("xtts-v2", "D:/x", False))
            d.assert_not_called()

    def test_a_model_that_is_already_there_is_left_alone(self):
        plan = {"ok": True, "problems": [], "remaining_bytes": 0, "token": "t", "noncommercial": False}
        with mock.patch.object(voice_install.downloads, "plan", return_value=plan), mock.patch.object(voice_install.downloads, "Downloader") as d:
            self.assertTrue(voice_install._download("whisper-tiny", "D:/x", False))
            d.assert_not_called()

    def test_a_plan_with_problems_fails_and_says_why(self):
        plan = {"ok": False, "problems": [{"text": "no space"}], "remaining_bytes": 10, "token": "t", "noncommercial": False}
        with mock.patch.object(voice_install.downloads, "plan", return_value=plan):
            self.assertFalse(voice_install._download("xtts-v2", "D:/x", True))


    def test_what_the_setup_downloads_is_what_the_voice_uses_and_it_is_switched_on(self):
        """Dictation and speech must work at the first start: the setup selects and enables the first speech-to-text and the first voice it brought down."""
        calls = []
        with mock.patch.object(voice_install, "_download", return_value=True), mock.patch.object(voice_install, "_wait_for_environments", return_value=True),                 mock.patch.object(voice_install.voice_settings, "ensure_models_dir", return_value="D:/x"), mock.patch.object(voice_install.os, "makedirs"),                 mock.patch.object(voice_install.voice_settings, "select", side_effect=lambda s, m: calls.append(("select", s, m))),                 mock.patch.object(voice_install.voice_settings, "set_enabled", side_effect=lambda s, on: calls.append(("on", s, on))):
            self.assertEqual(voice_install.main(["--models", "cohere-transcribe-2-nano,kokoro,cohere-transcribe-2-nano-web", "--accept-licenses"]), 0)
        self.assertEqual(calls, [("select", "stt", "cohere-transcribe-2-nano"), ("on", "stt", True), ("select", "tts", "kokoro"), ("on", "tts", True)])

    def test_the_models_folder_is_made_when_a_fresh_install_has_none(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            dest = str(Path(d) / "voice-models")
            with mock.patch.object(voice_install.voice_settings, "ensure_models_dir", return_value=dest):
                with mock.patch.object(voice_install, "_download", return_value=True) as dl:
                    with mock.patch.object(voice_install, "_wait_for_environments", return_value=True):
                        self.assertEqual(voice_install.main(["--models", "xtts-v2"]), 0)
            self.assertTrue(Path(dest).is_dir())
            dl.assert_called_once_with("xtts-v2", dest, False)


if __name__ == "__main__":
    unittest.main()
