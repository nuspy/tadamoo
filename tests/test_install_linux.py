"""deploy/linux/install.sh: install and update are one command that goes on from what is installed. The configuration file, the server key, the address and port, the engine and its
model, the folders and the account stand unless an option changes them; a program folder that is replaced is kept beside it; tools/vendored is not taken away by an archive built
without it. The script is loaded without running a command (TADAMOO_INSTALL_NO_RUN) and its functions are tried on temporary folders. Skipped where there is no bash."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "deploy" / "linux" / "install.sh"


def find_bash():
    for p in (os.environ.get("TADAMOO_TEST_BASH", ""), r"C:\Program Files\Git\bin\bash.exe", shutil.which("bash") or ""):
        if p and os.path.exists(p):
            return p
    return None


BASH = find_bash()


@unittest.skipUnless(BASH, "no bash")
class InstallScriptTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="inst-"))
        self.etc, self.data, self.prefix = self.tmp / "etc", self.tmp / "data", self.tmp / "prefix"
        for d in (self.etc, self.data, self.prefix):
            d.mkdir()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def sh(self, body, **extra):
        """Runs body (bash) after loading the script's functions; returns (exit code, stdout, stderr)."""
        env = {**os.environ, "TADAMOO_INSTALL_NO_RUN": "1", "TADAMOO_INSTALL_PYTHON": Path(sys.executable).as_posix(),
               "TADAMOO_UNIT_FILE": (self.tmp / "tadamoo.service").as_posix(), **extra}
        head = f'. "{SCRIPT.as_posix()}"; CONF="{self.etc.as_posix()}"; DATA="{self.data.as_posix()}"; PREFIX="{self.prefix.as_posix()}"; '
        p = subprocess.run([BASH, "-c", head + body], capture_output=True, text=True, env=env, timeout=120)
        return p.returncode, p.stdout, p.stderr

    def config(self):
        return json.loads((self.etc / "tadamoo_config.json").read_text(encoding="utf-8"))

    def env_lines(self):
        return (self.etc / "tadamoo.env").read_text(encoding="utf-8").splitlines()

    # ---- the configuration file ----
    def test_a_fresh_install_writes_the_file_the_way_it_always_did(self):
        code, out, err = self.sh('PUBLIC=(x.example.org); REMOTE_ADMIN=1; write_config')
        self.assertEqual(code, 0, err)
        self.assertEqual(self.config(), {"version": 2, "server": {"allowed-hosts": ["x.example.org"], "remote-admin": True}, "models": []})
        self.assertEqual(self.env_lines()[0], f"TADAMOO_DATA={self.data.as_posix()}")

    def test_an_update_keeps_the_names_remote_admin_and_the_key_and_adds_what_this_release_asks_for(self):
        (self.etc / "tadamoo_config.json").write_text('{"server": {"allowed-hosts": ["hrns.example.org"], "remote-admin": true}}', encoding="utf-8")
        (self.etc / "tadamoo.env").write_text(f"TADAMOO_DATA={self.data.as_posix()}\nTADAMOO_API_KEY=KEEP-ME\nOTHER=1\n", encoding="utf-8")
        code, out, err = self.sh("write_config")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.config(), {"version": 2, "server": {"allowed-hosts": ["hrns.example.org"], "remote-admin": True}, "models": []})
        self.assertIn("TADAMOO_API_KEY=KEEP-ME", self.env_lines())
        self.assertIn("OTHER=1", self.env_lines())
        self.assertNotIn("KEEP-ME", out + err, "the kept key must not be printed")

    def test_a_name_is_added_once_and_the_other_sections_stay(self):
        (self.etc / "tadamoo_config.json").write_text('{"version": 2, "server": {"allowed-hosts": ["a.example.org"]}, "engine": {"kv": "int8"}, "models": [{"model": "m.basalt"}]}', encoding="utf-8")
        code, out, err = self.sh("PUBLIC=(a.example.org b.example.org); NO_WEB=1; write_config")
        self.assertEqual(code, 0, err)
        cfg = self.config()
        self.assertEqual(cfg["server"], {"allowed-hosts": ["a.example.org", "b.example.org"], "no-web": True})
        self.assertEqual(cfg["engine"], {"kv": "int8"})
        self.assertEqual(cfg["models"], [{"model": "m.basalt"}])

    def test_a_file_that_is_right_is_not_rewritten(self):
        path = self.etc / "tadamoo_config.json"
        path.write_text('{"version": 2, "server": {"allowed-hosts": []}, "models": []}\n', encoding="utf-8")
        before = path.stat().st_mtime_ns
        code, out, err = self.sh("write_config")
        self.assertEqual(code, 0, err)
        self.assertEqual(path.stat().st_mtime_ns, before)
        self.assertIn("kept as it is", out)

    def test_a_file_that_is_not_json_stops_the_command_and_is_left_alone(self):
        path = self.etc / "tadamoo_config.json"
        path.write_text("{not json", encoding="utf-8")
        code, out, err = self.sh("write_config")
        self.assertNotEqual(code, 0)
        self.assertEqual(path.read_text(encoding="utf-8"), "{not json")

    # ---- the server key ----
    def test_a_key_given_replaces_the_old_one_and_generate_key_makes_a_new_one(self):
        (self.etc / "tadamoo.env").write_text(f"TADAMOO_DATA={self.data.as_posix()}\nTADAMOO_API_KEY=OLD\n", encoding="utf-8")
        self.assertEqual(self.sh('API_KEY=NEWKEY; write_config')[0], 0)
        self.assertIn("TADAMOO_API_KEY=NEWKEY", self.env_lines())
        self.assertEqual(self.sh('API_KEY=""; GENERATE_KEY=1; write_config')[0], 0)
        key = next(l for l in self.env_lines() if l.startswith("TADAMOO_API_KEY=")).split("=", 1)[1]
        self.assertEqual(len(key), 32)
        self.assertNotEqual(key, "NEWKEY")

    def test_no_key_at_all_stays_no_key(self):
        self.assertEqual(self.sh("write_config")[0], 0)
        self.assertIn("TADAMOO_API_KEY=", self.env_lines())
        self.assertEqual(next(l for l in self.env_lines() if l.startswith("TADAMOO_API_KEY=")), "TADAMOO_API_KEY=")

    # ---- what the installation already says ----
    def write_unit(self):
        (self.tmp / "tadamoo.service").write_text(
            "[Service]\nUser=svcuser\n"
            f"EnvironmentFile={self.etc.as_posix()}/tadamoo.env\nWorkingDirectory={self.prefix.as_posix()}/program\n"
            f"ExecStart={self.prefix.as_posix()}/.venv/bin/python -m serve.server --standby --engine-bin {self.prefix.as_posix()}/engines/basalt/bin/basalt "
            f"--model /m/q.basalt --host 10.1.2.3 --port 7999 --config {self.etc.as_posix()}/tadamoo_config.json --api-key ${{TADAMOO_API_KEY}}\n", encoding="utf-8")
        (self.etc / "tadamoo.env").write_text("TADAMOO_DATA=/somewhere/else\nTADAMOO_API_KEY=K\n", encoding="utf-8")

    def test_an_update_takes_up_the_unit_and_the_options_given_win(self):
        self.write_unit()
        show = 'echo "$HOST|$PORT|$COMPONENTS|$MODEL|$RUN_USER|$DATA|$PREFIX|$CONF"'
        code, out, err = self.sh('PREFIX=/opt/tadamoo; CONF=/etc/tadamoo; RUN_USER=tadamoo; inherit_install; ' + show)
        self.assertEqual(code, 0, err)
        host, port, comp, model, user, data, prefix, conf = out.strip().splitlines()[-1].split("|")
        self.assertEqual((host, port, comp, model, user), ("10.1.2.3", "7999", "harness,basalt", "/m/q.basalt", "svcuser"))
        self.assertEqual((data, prefix, conf), ("/somewhere/else", self.prefix.as_posix(), self.etc.as_posix()))
        code, out, err = self.sh('GIVEN=" host port"; HOST=127.0.0.1; PORT=8000; inherit_install; ' + show)
        self.assertEqual(out.strip().splitlines()[-1].split("|")[:2], ["127.0.0.1", "8000"])

    def test_the_unit_written_by_an_update_keeps_the_address_the_port_and_the_engine(self):
        self.write_unit()
        code, out, err = self.sh('PREFIX=/opt/tadamoo; CONF=/etc/tadamoo; inherit_install; DRY=1; write_unit')
        self.assertEqual(code, 0, err)
        exec_line = next(l for l in out.splitlines() if "ExecStart=" in l)
        for part in ("--host 10.1.2.3", "--port 7999", "--model /m/q.basalt", "/engines/basalt/bin/basalt"):
            self.assertIn(part, exec_line)

    # ---- the program folder ----
    def make_tree(self, root, files):
        for rel, text in files.items():
            p = Path(root) / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")

    def copy_with(self, no_rsync):
        src = self.tmp / "src"
        self.make_tree(src, {"serve/server.py": "new-release-content", "requirements.txt": "x"})
        self.make_tree(self.prefix / "program", {"serve/server.py": "old", "gone.py": "old", "tools/vendored/agent-desktop/run": "bin",
                                                 "licenses-agent-desktop-x86_64-unknown-linux-gnu.txt": "lic"})
        return self.sh(f'SRC="{src.as_posix()}"; DRY=0; copy_program', **({"TADAMOO_INSTALL_NO_RSYNC": "1"} if no_rsync else {}))

    def check_program(self):
        prog = self.prefix / "program"
        self.assertEqual((prog / "serve" / "server.py").read_text(encoding="utf-8"), "new-release-content")
        self.assertFalse((prog / "gone.py").exists(), "a file the new release dropped is gone")
        self.assertTrue((prog / "tools" / "vendored" / "agent-desktop" / "run").exists(), "tools/vendored was taken away")
        self.assertTrue((prog / "licenses-agent-desktop-x86_64-unknown-linux-gnu.txt").exists(), "the licence file was taken away")

    def test_the_copy_without_rsync_keeps_vendored_the_licences_and_the_old_folder(self):
        code, out, err = self.copy_with(no_rsync=True)
        self.assertEqual(code, 0, err)
        self.check_program()
        old = [p for p in self.prefix.iterdir() if p.name.startswith("program.old-")]
        self.assertEqual(len(old), 1, [p.name for p in self.prefix.iterdir()])
        self.assertEqual((old[0] / "gone.py").read_text(encoding="utf-8"), "old")
        self.assertIn("kept in", out)

    @unittest.skipUnless(shutil.which("rsync"), "no rsync")
    def test_the_copy_with_rsync_protects_vendored_and_the_licences_from_delete(self):
        code, out, err = self.copy_with(no_rsync=False)
        self.assertEqual(code, 0, err)
        self.check_program()


if __name__ == "__main__":
    unittest.main()
