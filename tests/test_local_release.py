"""tadamoo/local_release.py: the commit of named paths, the send to the harness's copy, which components a change rebuilds, the build and the tests before anything is stopped,
the install with the old files kept, and the way back when the new version does not answer. Real git repositories in a temporary folder; the commands, the supervisor and the
health of the program are stand-ins."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tadamoo import local_release as lr, selfgit


def git(path, *args):
    return subprocess.run(["git", "-C", str(path), "-c", "user.name=t", "-c", "user.email=t@t", *args], capture_output=True, text=True, check=True).stdout.strip()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.main, self.copy_path, self.self_dir = root / "main", root / "copy", root / "self"
        self.main.mkdir()
        git(self.main, "init", "-q", "-b", "master")
        for name in ("a.py", "b.py"):
            (self.main / name).write_text("1\n")
        git(self.main, "add", "-A")
        git(self.main, "commit", "-q", "-m", "first")
        self.self_dir.mkdir()
        selfgit.write_settings(self.self_dir, self.copy_path, self.main)
        selfgit.Copy(self.copy_path, self.main).create()
        git(self.copy_path, "config", "user.name", "t")
        git(self.copy_path, "config", "user.email", "t@t")
        (self.copy_path / "bin").mkdir()
        (self.copy_path / "build-win" / "stage").mkdir(parents=True)
        (self.copy_path / "bin" / "basalt.exe").write_text("old")
        (self.copy_path / "build-win" / "stage" / "basalt.exe").write_text("new")
        self.said, self.ran, self.up, self.codes = [], [], True, {}
        self.release = self.make()
        self.release._remember(git(self.copy_path, "rev-parse", "--short=10", "HEAD"), [])
        patch = mock.patch.object(lr.LocalRelease, "_supervisor_root", lambda s: str(self.copy_path))
        patch.start()
        self.addCleanup(patch.stop)
        probe = mock.patch.object(lr.LocalRelease, "probe", lambda s: None)
        probe.start()
        self.addCleanup(probe.stop)

    def make(self, answers=True):
        def exec_(argv, cwd=None, env=None, say=print, timeout=0):
            self.ran.append([Path(a).name if i == 0 else a for i, a in enumerate(argv)])
            if argv[0].endswith("TaDaMooSupervisor.exe"):
                self.up = argv[1] == "start" and answers
            return self.codes.get(Path(argv[0]).name, 0)
        return lr.LocalRelease(self.self_dir, self.main, port=7232, say=self.said.append, exec_=exec_, health=lambda port: {"status": "ok", "loading": False} if self.up else None, wait_scale=0.01)

    def change(self, name, text="2\n", commit=True):
        (self.main / name).parent.mkdir(parents=True, exist_ok=True)
        (self.main / name).write_text(text)
        if commit:
            git(self.main, "add", "-A")
            git(self.main, "commit", "-q", "-m", "change " + name)


class ComponentsTest(unittest.TestCase):
    def test_paths_say_which_components_a_change_touches(self):
        got = lr.LocalRelease.components(["src/models/x.cpp", "serve/handler.py", "tools/windows/tray/TrayApp.cs", "tools\\windows\\desktop\\MainForm.cs", "voice/service.py", "mobile/lib/a.dart",
                                          "tools/windows/supervisor/Program.cs", "docs/a.md"])
        self.assertEqual(sorted(got), ["android", "desktop", "engine", "supervisor", "tray", "voice"])


class CommitTest(Base):
    def test_only_the_named_paths_are_committed_and_the_rest_is_left_out(self):
        self.change("a.py", commit=False)
        self.change("b.py", "3\n", commit=False)
        before = git(self.main, "rev-parse", "HEAD")
        sha = self.release.commit(["a.py"], "a only")
        self.assertNotEqual(git(self.main, "rev-parse", "HEAD"), before)
        self.assertEqual(git(self.main, "show", "--stat", "--format=", "HEAD").split()[0], "a.py")
        self.assertEqual(self.release.uncommitted(), ["b.py"])
        self.assertTrue(sha)

    def test_a_commit_needs_its_message_and_nothing_named_commits_nothing(self):
        self.assertIsNone(self.release.commit([], ""))
        with self.assertRaises(lr.Failed):
            self.release.commit(["a.py"], "  ")


class RunTest(Base):
    def test_a_python_change_is_sent_and_the_program_is_restarted_without_a_build(self):
        self.change("a.py")
        out = self.release.run()
        self.assertEqual(out["built"], [])
        self.assertEqual(git(self.copy_path, "rev-parse", "--short=10", "HEAD"), out["head"])
        self.assertEqual([c[1] for c in self.ran if c[0] == "TaDaMooSupervisor.exe"], ["stop", "start"])
        self.assertFalse([c for c in self.ran if c[0] in ("powershell", "ctest", "dotnet")])
        self.assertEqual(self.release.last()["commit"], out["head"])

    def test_an_engine_change_builds_tests_then_replaces_the_programs_keeping_the_old_ones(self):
        self.change("src/core/a.cpp")
        out = self.release.run()
        self.assertEqual(out["built"], ["engine"])
        names = [c[0] for c in self.ran]
        self.assertLess(names.index("powershell"), names.index("ctest"))
        self.assertLess(names.index("ctest"), names.index("TaDaMooSupervisor.exe"))
        self.assertEqual((self.copy_path / "bin" / "basalt.exe").read_text(), "new")
        self.assertEqual((self.copy_path / "bin.prev" / "basalt.exe").read_text(), "old")

    def test_red_engine_tests_stop_everything_before_anything_is_stopped(self):
        self.codes = {"ctest": 8}
        self.change("src/core/a.cpp")
        with self.assertRaises(lr.Failed) as e:
            self.release.run()
        self.assertIn("CPU tests", str(e.exception))
        self.assertFalse([c for c in self.ran if c[0] == "TaDaMooSupervisor.exe"])
        self.assertEqual((self.copy_path / "bin" / "basalt.exe").read_text(), "old")

    def test_a_conflict_stops_the_release_and_names_the_files(self):
        git(self.copy_path, "checkout", "-q", "-b", "self/0001-mine")
        (self.copy_path / "a.py").write_text("mine\n")
        git(self.copy_path, "commit", "-q", "-am", "self change")
        self.change("a.py", "theirs\n")
        with self.assertRaises(lr.Failed) as e:
            self.release.run()
        self.assertIn("a.py", str(e.exception))
        self.assertFalse([c for c in self.ran if c[0] == "TaDaMooSupervisor.exe"])

    def test_a_new_version_that_does_not_answer_is_replaced_by_the_old_one(self):
        self.change("src/core/a.cpp")
        release = self.make(answers=False)                       # `start` leaves the program down
        release.last = self.release.last
        calls = []
        real = release._supervisor
        release._supervisor = lambda *a: (calls.append(a[0]), real(*a))[1]
        with self.assertRaises(lr.Failed) as e:
            release.run()
        self.assertIn("does not either", str(e.exception))
        self.assertEqual(calls[:2], ["stop", "start"])
        self.assertEqual((self.copy_path / "bin" / "basalt.exe").read_text(), "old")        # the old programs were put back

    def own_change(self, name="a.py", text="broken\n", mod="sm-1"):
        """A change of TaDaMoo's own in the chain, not released yet."""
        git(self.copy_path, "checkout", "-q", "-b", "self/0001-mine")
        (self.copy_path / name).write_text(text)
        git(self.copy_path, "commit", "-q", "-am", f"self: mine\n\nSelf-Mod-Id: {mod}\nSelf-Limit: k")

    def result(self):
        return json.loads((self.self_dir / lr.RESULT).read_text(encoding="utf-8"))

    def broken_with(self, name, text):
        """Starts only when `name` in the copy does not hold `text`."""
        release = self.make()
        real = release.exec

        def exec_(argv, **kw):
            code = real(argv, **kw)
            if argv[0].endswith("TaDaMooSupervisor.exe") and argv[1] == "start":
                self.up = (self.copy_path / name).read_text() != text
            return code
        release.exec = exec_
        return release

    def test_its_own_change_that_does_not_start_is_taken_back_and_the_program_runs_again(self):
        self.own_change()
        self.change("b.py", "theirs\n")
        release = self.broken_with("a.py", "broken\n")
        with self.assertRaises(lr.Failed) as e:
            release.run()
        self.assertIn("the old one is back", str(e.exception))
        self.assertTrue(self.up)
        self.assertEqual(((self.copy_path / "a.py").read_text(), (self.copy_path / "b.py").read_text()), ("1\n", "theirs\n"))      # only its own change went
        self.assertEqual((self.result()["state"], self.result()["reverted"]), ("failed", ["sm-1"]))
        self.assertIn("self: mine", git(self.copy_path, "log", "--format=%s"))                                                     # the history is not rewritten

    def test_a_fault_of_masters_commits_puts_the_files_of_the_last_release_back(self):
        old = self.release.last()["commit"]
        self.own_change("b.py", "fine\n")
        self.change("a.py", "broken\n")
        with self.assertRaises(lr.Failed):
            self.broken_with("a.py", "broken\n").run()
        self.assertTrue(self.up)
        self.assertEqual(git(self.copy_path, "rev-parse", "--short=10", "HEAD"), old)
        self.change("a.py", "mended\n")                             # the next release goes on from the tip of the chain
        self.assertEqual(self.release.run()["built"], [])
        self.assertEqual((self.copy_path / "a.py").read_text(), "mended\n")
        self.assertEqual(self.result()["state"], "done")

    def test_a_version_that_fails_its_try_leaves_the_copy_as_before_and_stops_nothing(self):
        self.own_change()

        def probe(release):
            if (self.copy_path / "a.py").read_text() == "broken\n":
                raise lr.Failed("the new version does not start: nothing is installed")
        with mock.patch.object(lr.LocalRelease, "probe", probe), self.assertRaises(lr.Failed):
            self.release.run()
        self.assertEqual((self.copy_path / "a.py").read_text(), "1\n")
        self.assertFalse([c for c in self.ran if c[0] == "TaDaMooSupervisor.exe"])
        self.assertEqual(self.result()["reverted"], ["sm-1"])

    def test_a_model_being_loaded_holds_the_release(self):
        release = self.make()
        release.health = lambda port: {"loading": True}
        with self.assertRaises(lr.Failed):
            release.run()
        self.assertFalse(self.ran)

    def test_the_supervisor_must_start_the_program_from_the_copy(self):
        with mock.patch.object(lr.LocalRelease, "_supervisor_root", lambda s: "E:/somewhere/else"):
            with self.assertRaises(lr.Failed) as e:
                self.release.run()
        self.assertIn("supervisor", str(e.exception))


class PlanTest(Base):
    def test_the_plan_says_what_would_happen_and_changes_nothing(self):
        self.change("src/core/a.cpp")
        self.change("b.py", "9\n", commit=False)
        plan = self.release.plan(["b.py"], "msg")
        self.assertEqual(plan["will_commit"], ["b.py"])
        self.assertEqual(plan["master_commits_to_send"], 1)
        self.assertEqual(plan["uncommitted_left_out"], [])
        self.assertTrue(plan["supervisor_points_at_copy"])
        self.assertEqual(git(self.main, "rev-parse", "HEAD"), git(self.main, "rev-parse", "master"))
        self.assertFalse(self.ran)


if __name__ == "__main__":
    unittest.main()


def test_the_build_leaves_the_python_environment_of_the_running_program_alone():
    script = (Path(__file__).resolve().parents[1] / "tools" / "windows" / "Build-Engine.ps1").read_text(encoding="utf-8")
    assert "-DBASALT_PYTHON_ENV=OFF" in script


def test_what_git_does_not_carry_is_made_the_same_in_the_copy(tmp_path):
    source, target = tmp_path / "a", tmp_path / "b"
    (source / "x").mkdir(parents=True)
    (source / "x" / "program.exe").write_bytes(b"new")
    (source / "same.txt").write_text("same", encoding="utf-8")
    target.mkdir()
    (target / "gone.txt").write_text("old", encoding="utf-8")
    assert lr.mirror(source, target) == 3
    assert (target / "x" / "program.exe").read_bytes() == b"new" and (target / "same.txt").exists() and not (target / "gone.txt").exists()
    assert lr.mirror(source, target) == 0                  # nothing to do the second time
    assert "tools/vendored" in lr.CARRIED                    # agent-browser and agent-desktop: without them the tools work with less
