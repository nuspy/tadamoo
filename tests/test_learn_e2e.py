"""Learn a Skill from end to end on the real desktop: a person fills a small form (their keys and clicks, recorded), the recording becomes a draft, the draft is decided and published as a plan,
and the player does the same work again with other values on a fresh form through the real computer tools. The form writes what it received, and that is what is checked.

This takes the mouse and the keyboard for about a minute, so it runs only when asked: TADAMOO_DESKTOP_TESTS=1."""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from tests.test_learn_recorder import ENABLED, ROOT, click, press, type_text, wait_for
from tests.test_learn_player import plan_of
from tadamoo.learn import draft, events, reconstruct

sys.path.insert(0, str(ROOT / "tadamoo" / "personal_skills" / "runtime"))
import tadamoo_learn as player  # noqa: E402


def form(out, log):
    return subprocess.Popen(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "tests" / "learn_form.ps1"), "-Out", str(out), "-Log", str(log)])


def where(out):
    return wait_for(lambda: json.loads(out.read_text(encoding="utf-8")) if out.exists() and out.stat().st_size else None, 60, "the form shows")


@unittest.skipUnless(ENABLED, "needs the desktop: set TADAMOO_DESKTOP_TESTS=1")
class LearnEndToEndTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.procs = []
        self.addCleanup(lambda: [subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True) for p in self.procs if p.poll() is None])

    def test_a_form_filled_once_is_filled_again_with_other_values(self):
        base = Path(self.tmp.name)
        rec_dir = base / "rec"
        rec_dir.mkdir()
        events.write_json(rec_dir / "meta.json", {"name": "Righe", "lang": "it", "started_epoch": time.time()})
        recorder = subprocess.Popen([sys.executable, "-m", "tadamoo.learn.recorder", "--dir", str(rec_dir), "--lang", "it", "--no-mic"], cwd=str(ROOT))
        self.procs.append(recorder)
        wait_for(lambda: events.read_json(rec_dir / "status.json").get("state") == "recording", 40, "the recorder starts")
        first = form(base / "form1.json", base / "log1.txt")
        self.procs.append(first)
        w = where(base / "form1.json")
        time.sleep(1.5)
        click(*w["password"])
        type_text("S3cret!x")
        for code in ("ABC123", "X9", "K77"):
            click(*w["codice"])
            type_text(code)
            click(*w["aggiungi"])
        time.sleep(1.0)
        events.send(rec_dir, cmd="stop")
        wait_for(lambda: events.read_json(rec_dir / "status.json").get("state") == "stopped", 30, "the recorder stops")
        recorder.wait(timeout=20)
        first.kill()
        self.assertEqual((base / "log1.txt").read_text(encoding="utf-8").split(), ["ABC123|S3cret!x", "X9|S3cret!x", "K77|S3cret!x"])

        d = reconstruct.build(events.read(rec_dir / "events.jsonl"), {**events.read_json(rec_dir / "meta.json"), "id": "rec"})
        self.assertEqual([s["kind"] for s in d["steps"]], ["window", "secret", "loop"], [s["text"] for s in d["steps"]])
        self.assertEqual(d["steps"][2]["seen"], 3)
        d = draft.edit(d, {"op": "set_meta", "name": "Righe", "description": "Inserisce le righe"})
        d = draft.edit(d, {"op": "set_var", "name": "codice", "source": "ask"})
        d = draft.edit(d, {"op": "set_secret", "id": "s2", "vault": "ask"})
        plan = plan_of(d)

        second = form(base / "form2.json", base / "log2.txt")
        self.procs.append(second)
        where(base / "form2.json")
        time.sleep(1.5)
        from tadamoo.computer import register_computer_tools
        from tadamoo.computer.windows import WindowsBackend
        from tadamoo.tools.registry import ToolRegistry
        registry = ToolRegistry(default_timeout=None)
        register_computer_tools(registry, None, backend=WindowsBackend(), auto=lambda: True, rules=lambda: [], sleep=time.sleep)

        class Io:
            said, asked = [], []

            @staticmethod
            def tool(name, **args):
                out = registry.execute(name, args)
                if isinstance(out, dict) and out.get("error"):
                    raise RuntimeError(f"{name}: {out['error']}")
                return out if isinstance(out, str) else json.dumps(out)

            @staticmethod
            def ask(question, options):
                Io.asked.append(question)
                return "Pw-9876" if "Password" in question else (options[0] if options else "")

            @staticmethod
            def say(text):
                Io.said.append(text)

            @staticmethod
            def ai(prompt, **inputs):
                raise AssertionError("the model was not needed")
        result = player.play(plan, {"rows_l1": "N1\nN2\nN3\nN4", "assisted": False}, Io)
        time.sleep(1.0)
        self.assertEqual((base / "log2.txt").read_text(encoding="utf-8").split(), ["N1|Pw-9876", "N2|Pw-9876", "N3|Pw-9876", "N4|Pw-9876"], (Io.said, Io.asked))
        self.assertTrue(result.startswith("Fatto."), result)


if __name__ == "__main__":
    unittest.main()
