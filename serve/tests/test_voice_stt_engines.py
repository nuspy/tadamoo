"""The speech recognition of the desktop and of each client: the two engines (Cohere Transcribe 2 and Whisper) in the catalog, Transcribe 2 the default, the choice kept in
voice.json, and the engine of the web page and the phone apps with its rules. No server is started."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from serve import voice_catalog as vc
from serve import voice_settings as vs

HANDLER = (Path(__file__).resolve().parent.parent / "handler.py").read_text(encoding="utf-8")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        patch = mock.patch.dict(os.environ, {"TADAMOO_DATA": str(self.root / "data"), "TADAMOO_CACHE": str(self.root / "cache")})
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(self.tmp.cleanup)

    def stored(self):
        return json.loads((self.root / "data" / "voice.json").read_text(encoding="utf-8"))


class CatalogTest(unittest.TestCase):
    def test_both_engines_are_listed_and_transcribe_2_is_the_default(self):
        ids = [e["id"] for e in vc.models_of("stt")]
        self.assertIn("cohere-transcribe-2", ids)
        self.assertIn("cohere-transcribe-2-nano", ids)
        self.assertIn("whisper-small", ids)
        self.assertEqual(vc.DEFAULTS["stt"], "cohere-transcribe-2")

    def test_the_two_weights_are_pinned_to_a_commit_with_the_hash_of_every_file(self):
        for model, size_gib in (("cohere-transcribe-2", 4.0), ("cohere-transcribe-2-nano", 0.85)):
            entry = vc.find(model)
            (source,) = entry["sources"]
            self.assertEqual(len(source["revision"]), 40, model)
            self.assertEqual(set(source["files"]), set(source["pins"]), model)
            self.assertTrue(all(len(h) == 64 for h in source["pins"].values()), model)
            self.assertEqual(entry["size"], sum(source["sizes"].values()), model)
            self.assertAlmostEqual(entry["size"] / 2 ** 30, size_gib, delta=0.1)
            self.assertEqual((entry["license"], entry["engine"]), ("apache-2.0", "cohere"))

    def test_the_fourteen_languages_do_not_include_hungarian(self):
        langs = vc.find("cohere-transcribe-2")["languages"]
        self.assertEqual(len(langs), 14)
        self.assertNotIn("hu", langs)
        self.assertEqual(vc.find("cohere-transcribe-2-nano")["languages"], langs)


class DesktopChoiceTest(Base):
    def test_the_desktop_starts_on_transcribe_2_and_keeps_what_is_chosen(self):
        self.assertEqual(vs.selected("stt"), "cohere-transcribe-2")
        vs.select("stt", "cohere-transcribe-2-nano")
        self.assertEqual(vs.selected("stt"), "cohere-transcribe-2-nano")
        vs.select("stt", "whisper-large-v3")
        self.assertEqual(vs.selected("stt"), "whisper-large-v3")
        self.assertEqual(self.stored()["services"]["stt"]["selected"], "whisper-large-v3")        # a later session reads the same file


class ClientsTest(Base):
    def test_web_and_phones_start_on_transcribe_2(self):
        self.assertEqual(vs.stt_clients(), {"web": "cohere", "android": "cohere", "ios": "cohere"})

    def test_a_choice_is_kept_and_the_others_stay(self):
        out = vs.set_stt_clients({"android": "system"})
        self.assertEqual(out, {"web": "cohere", "android": "system", "ios": "cohere"})
        self.assertEqual(vs.stt_clients(), out)
        self.assertEqual(self.stored()["stt_clients"], {"android": "system"})

    def test_a_browser_has_no_system_recognizer_here(self):
        with self.assertRaises(vs.VoiceSettingsError):
            vs.set_stt_clients({"web": "system"})

    def test_unknown_clients_and_engines_are_refused_and_nothing_is_written(self):
        for bad in ({"desktop": "cohere"}, {"ios": "parakeet"}, [], "cohere"):
            with self.assertRaises(vs.VoiceSettingsError, msg=bad):
                vs.set_stt_clients(bad)
        self.assertFalse((self.root / "data" / "voice.json").exists())

    def test_a_damaged_value_in_the_file_gives_the_default(self):
        (self.root / "data").mkdir()
        (self.root / "data" / "voice.json").write_text(json.dumps({"stt_clients": {"web": "gone", "ios": 5, "android": "system"}}), encoding="utf-8")
        self.assertEqual(vs.stt_clients(), {"web": "cohere", "android": "system", "ios": "cohere"})

    def test_the_phone_apps_choose_between_nano_on_the_phone_and_the_phones_own_recognizer(self):
        for client in ("android", "ios"):
            with self.assertRaises(vs.VoiceSettingsError):
                vs.set_stt_clients({client: "whisper"})

    def test_the_routes_are_in_the_handler(self):
        self.assertEqual(HANDLER.count('"/api/voice/stt-clients"'), 3)
        self.assertIn('"/api/voice/stt-clients": voice_settings.set_stt_clients', HANDLER)


class EnvironmentTest(unittest.TestCase):
    """The recipe of the Transcribe 2 environment for each platform: torch with CUDA on Windows and Linux, the plain one (Apple silicon) on macOS."""

    def steps(self, platform):
        from serve import voice_engines_env as env
        made, packages, check = env.plan(["cohere"], Path("ROOT"), base_python="py", have_uv=False, platform=platform)
        self.assertEqual(check["what"], "check")                                   # the first import is made at install, not at the engine's first start
        return made, packages

    def test_windows_uses_the_py_launcher_and_the_cuda_index(self):
        made, packages = self.steps("windows")
        self.assertEqual(made["argv"][:3], ["py", "-3.12", "-m"])
        self.assertTrue(packages["argv"][-1].endswith("/whl/cu130"))
        self.assertTrue(any(a.endswith("cohere.txt") for a in packages["argv"]))

    def test_linux_uses_python3_12_and_the_same_cuda_wheels(self):
        made, packages = self.steps("linux")
        self.assertEqual(made["argv"][0], "python3.12")
        self.assertTrue(any(a.endswith("cohere.txt") for a in packages["argv"]))
        self.assertTrue(packages["argv"][-1].endswith("/whl/cu130"))

    def test_macos_uses_its_own_requirements_and_no_cuda_index(self):
        made, packages = self.steps("macos")
        self.assertEqual(made["argv"][0], "python3.12")
        self.assertTrue(any(a.endswith("cohere-macos.txt") for a in packages["argv"]))
        self.assertNotIn("--extra-index-url", packages["argv"])
        lines = (Path(__file__).resolve().parents[2] / "voice" / "engines" / "requirements" / "cohere-macos.txt").read_text(encoding="utf-8").splitlines()
        self.assertIn("torch==2.14.1", lines)
        self.assertFalse([x for x in lines if "+cu" in x])


if __name__ == "__main__":
    unittest.main()
