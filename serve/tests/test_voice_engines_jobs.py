"""The installation of the engines' environments from the interface (serve/voice_engines_jobs.py): the run with its progress, a failure and a stop that leave nothing
half-made, the wait for a turn, the environment a model needs, and the routes. The steps are scripts of this Python, not downloads."""
import json
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from serve import downloads, handler, voice_engines_env as env, voice_engines_jobs as jobs
from serve.engine.mock import MockEngine
from serve.frontend import ChatTemplate
from serve.handler import serve
from serve.service import Service
from serve.tests.test_chatvoice_page import HERE, _NoTelemetry
from serve.util.text import ByteTokenizer

PY = sys.executable


def setUpModule():
    env._PROFILE[:] = ["blackwell"]                      # these tests describe an NVIDIA PC, whatever card the one they run on has


def tearDownModule():
    env._PROFILE.clear()


def step(engine, what, code="pass", note=""):
    return {"engine": engine, "what": what, "argv": [PY, "-c", code], "note": note}


def makes_python(folder, extra=""):
    return f"import pathlib, time; {extra} p = pathlib.Path(r'{folder}/Scripts'); p.mkdir(parents=True); (p / 'python.exe').write_text('')"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.inst = jobs.Installer(lambda: self.root)

    def wait(self, phases=("done", "failed", "cancelled"), seconds=30):
        end = time.time() + seconds
        while time.time() < end:
            if self.inst.status()["phase"] in phases:
                return self.inst.status()
            time.sleep(0.05)
        self.fail("the installation did not end: " + str(self.inst.status()))

    def fake_plan(self, steps_of):
        def plan(names, root, base_python="", have_uv=None):
            out = []
            for n in names:
                folder = root / n
                if env.python_of(folder).is_file():
                    out.append({"engine": n, "what": "exists", "argv": [], "note": ""})
                else:
                    out += steps_of(n, folder)
            return out
        return mock.patch.object(env, "plan", plan)

    @staticmethod
    def make_python(folder):
        (folder / "Scripts").mkdir(parents=True, exist_ok=True)
        (folder / "Scripts" / "python.exe").write_text("")


class RunTest(Base):
    def test_an_environment_is_made_step_by_step_and_counts_as_installed_only_at_the_end(self):
        def steps(n, folder):
            return [step(n, "environment", makes_python(folder)), step(n, "packages", "print('installing the packages')")]
        with self.fake_plan(steps):
            self.assertFalse(self.inst.installed("cohere"))
            self.inst.start(["cohere"])
            done = self.wait()
        self.assertEqual((done["phase"], done["error"], done["steps_total"]), ("done", None, 2))
        self.assertIn("installing the packages", " ".join(done["log"]))
        self.assertTrue(self.inst.installed("cohere"))
        self.assertFalse((self.root / ("cohere" + jobs.PARTIAL)).exists())

    def test_a_failed_step_removes_the_environment_it_was_making(self):
        def steps(n, folder):
            return [step(n, "environment", makes_python(folder)), step(n, "packages", "import sys; sys.exit(3)")]
        with self.fake_plan(steps):
            self.inst.start(["cohere"])
            done = self.wait()
        self.assertEqual(done["phase"], "failed")
        self.assertIn("packages failed (code 3)", done["error"])
        self.assertFalse((self.root / "cohere").exists())
        self.assertFalse(self.inst.installed("cohere"))

    def test_a_stop_ends_the_running_step_and_removes_what_was_made(self):
        def steps(n, folder):
            return [step(n, "environment", makes_python(folder)), step(n, "packages", "import time; print('slow', flush=True); time.sleep(60)")]
        with self.fake_plan(steps):
            self.inst.start(["cohere"])
            end = time.time() + 20
            while "slow" not in " ".join(self.inst.status()["log"]) and time.time() < end:
                time.sleep(0.05)
            self.assertTrue(self.inst.cancel())
            done = self.wait()
        self.assertEqual(done["phase"], "cancelled")
        self.assertFalse((self.root / "cohere").exists())

    def test_an_environment_that_is_there_is_left_alone_and_a_half_made_one_is_made_again(self):
        self.make_python(self.root / "xtts")
        (self.root / ("xtts" + jobs.PARTIAL)).write_text("1")                 # a run that never ended
        self.assertFalse(self.inst.installed("xtts"))
        calls = []

        def steps(n, folder):
            calls.append(folder.exists())
            return [step(n, "environment", makes_python(folder))]
        with self.fake_plan(steps):
            self.inst.start(["xtts"])
            self.wait()
        self.assertEqual(calls, [False])
        self.assertTrue(self.inst.installed("xtts"))
        with self.fake_plan(steps):
            self.inst.start(["xtts"])                                           # already there: nothing runs
        self.assertEqual(calls, [False])

    def test_a_note_without_a_command_is_a_warning_not_a_failure(self):
        def steps(n, folder):
            return [step(n, "environment", makes_python(folder)), {"engine": n, "what": "then", "argv": [], "note": "run tools/windows/build_zonos3.ps1"}]
        with self.fake_plan(steps):
            self.inst.start(["xtts"])
            done = self.wait()
        self.assertEqual((done["phase"], done["warnings"]), ("done", ["xtts: run tools/windows/build_zonos3.ps1"]))

    def test_an_engine_built_on_the_pc_fails_by_name_when_its_program_is_not_there_and_keeps_its_environment(self):
        def steps(n, folder):
            return [step(n, "environment", makes_python(folder)), {"engine": n, "what": "then", "argv": [], "note": "run tools/windows/build_zonos3.ps1"}]
        with self.fake_plan(steps):
            self.inst.start(["zonos3"])
            done = self.wait()
        self.assertEqual(done["phase"], "failed")
        self.assertIn("zonos3: its native program is not built", done["error"])
        self.assertFalse(self.inst.installed("zonos3"))
        self.assertTrue((self.root / "zonos3").exists(), "the environment stays: only the build is left to do")

    def test_a_second_request_waits_its_turn(self):
        def steps(n, folder):
            return [step(n, "environment", makes_python(folder, "time.sleep(0.4);"))]
        with self.fake_plan(steps):
            self.inst.start(["xtts"])
            self.inst.start(["orpheus"])
            self.assertEqual(self.inst.status()["waiting"], ["orpheus"])
            end = time.time() + 30
            while not (self.inst.installed("xtts") and self.inst.installed("orpheus")) and time.time() < end:
                time.sleep(0.1)
        self.assertTrue(self.inst.installed("xtts") and self.inst.installed("orpheus"))

    def test_unknown_engines_and_a_missing_confirmation_are_refused(self):
        with self.assertRaises(jobs.Refused):
            self.inst.start(["nope"])
        with self.assertRaises(jobs.Refused) as e:
            jobs.install({"engines": ["cohere"]})
        self.assertEqual(e.exception.status, 409)


class ModelTest(Base):
    def test_each_engine_of_the_catalog_knows_its_environment(self):
        want = {"xtts": "xtts", "qwen3tts": "dia", "dia": "dia", "orpheus": "orpheus", "zonos3": "zonos3", "cohere": "cohere", "musetalk": "avatar"}
        for engine, name in want.items():
            self.assertEqual(self.inst.env_for(engine), name, engine)
        for engine in ("whisper", "kokoro", "piper", "silero", "sherpa-onnx", "openwakeword"):
            self.assertIsNone(self.inst.env_for(engine), engine)

    def test_a_finished_download_of_a_model_starts_its_environment_when_it_is_missing(self):
        started = []
        with mock.patch.object(self.inst, "start", lambda names: started.append(names)):
            self.inst.after_download("cohere-transcribe-2-nano")
            self.inst.after_download("whisper-small")                           # runs in the voice service: no environment
            self.inst.after_download("not-a-voice-model")
            self.inst.after_download("cohere-transcribe-2-nano-web")            # a file for the browser: no environment
            self.make_python(self.root / "xtts")
            self.inst.after_download("xtts-v2")                                  # its environment is there already
        self.assertEqual(started, [["cohere"]])

    def test_the_downloader_calls_the_hook(self):
        self.assertIn(jobs.INSTALLER.after_download, downloads.ON_DONE)


class RouteTest(Base):
    def test_the_routes_list_install_and_stop(self):
        tok = ByteTokenizer()
        svc = Service(MockEngine(tok, ["x"] * 4, max_context=100000), tok, ChatTemplate.from_file(HERE.parents[1] / "serve" / "chat_template.jinja"))
        svc.telemetry = _NoTelemetry()
        sessions = mock.patch.object(handler, "_SESSIONS", None)
        sessions.start()
        patch_root = mock.patch.object(jobs, "INSTALLER", self.inst)
        patch_root.start()
        httpd = serve(svc, port=0)
        try:
            base = f"http://127.0.0.1:{httpd.server_address[1]}/api/voice/engines"
            get = lambda path="": json.load(urllib.request.urlopen(base + path, timeout=10))
            post = lambda path, body: json.load(urllib.request.urlopen(urllib.request.Request(base + path, json.dumps(body).encode(), {"Content-Type": "application/json"}), timeout=10))
            listing = get()
            self.assertEqual({e["id"] for e in listing["engines"]}, set(env.manifest()["engines"]))
            self.assertEqual(listing["job"]["phase"], "idle")
            with self.assertRaises(urllib.error.HTTPError) as e:
                post("/install", {"engines": ["cohere"]})
            self.assertEqual(e.exception.code, 409)
            self.assertEqual(post("/cancel", {})["phase"], "idle")
        finally:
            httpd.shutdown()
            httpd.server_close()
            patch_root.stop()
            if handler._SESSIONS is not None:
                handler._SESSIONS.shutdown()
            sessions.stop()


if __name__ == "__main__":
    unittest.main()
