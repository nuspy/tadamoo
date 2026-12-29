"""The drafter of the Loader: the choice of `--drafter` is offered only for a model whose engine takes it, only with the drafters its file really carries, and only
when there is more than one; and the page shows it beside the MTP box, in a real headless browser, at three screen sizes in English and in Italian.
Skipped where there is no browser or no node (the browser part)."""
import http.client
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
from model_file import ModelWriter  # noqa: E402
from serve import loader, loader_api, settings  # noqa: E402

SCREENS = ("desktop 1280x800", "phone 360x640", "phone 390x844")


def pack(path: Path, arch: str, mtp: bool = False, dflash2: bool = False) -> Path:
    """A small .basalt of an architecture, with the drafter sections asked for (what the Loader reads: the sections and the meta)."""
    w = ModelWriter(str(path))
    meta = {"format": "basalt", "version": 1, "name": path.stem, "gguf_kv": {"general.architecture": arch, "general.file_type": 23},
            "sources": [], "tensors": {"output.weight": {"bytes": 4096, "shape": [256, 1000]}, "token_embd.weight": {"bytes": 4096}}, "profile": {"slots": 8}}
    w.add_bytes("meta", json.dumps(meta).encode())
    w.add_bytes("dense", b"\1" * 5000)
    w.add_bytes("experts", b"\2" * 8000)
    w.add_bytes("experts.layout", b"# experts v5: layer gu_type d_type offset blob_bytes (n_expert 4, total 8000)\n0 18 20 0 1000\n1 18 20 4000 1000\n")
    w.add_bytes("profile", b"\0" * 64)
    if mtp:
        w.add_bytes("mtp/dense", b"\3" * 100)
        w.add_bytes("mtp/experts", b"\4" * 100)
    if dflash2:
        w.add_bytes("dflash2", b"\5" * 100)
    for n, b in (("vocab.json", b'{"a": 0}'), ("merges.txt", b"a a"), ("token_type.json", b"[1]"), ("chat_template.jinja", b"{{ messages }}")):
        w.add_bytes("tokenizer/" + n, b)
    w.close()
    return path


class Choices(unittest.TestCase):
    def test_a_model_offers_the_drafters_its_file_carries_and_the_combination_only_with_both(self):
        facts = lambda **kw: {"arch": "qwen4exp", **kw}      # noqa: E731
        self.assertEqual(loader_api.drafter_choices(facts(has_mtp=True, has_dflash2=True)), ["mtp", "dflash2", "dmtp"])
        self.assertEqual(loader_api.drafter_choices(facts(has_mtp=True, has_dflash2=False)), ["mtp"])
        self.assertEqual(loader_api.drafter_choices(facts(has_mtp=False, has_dflash2=True)), ["dflash2"])
        self.assertEqual(loader_api.drafter_choices(facts(has_mtp=False, has_dflash2=False)), [])

    def test_a_model_whose_engine_has_no_such_flag_offers_nothing(self):
        self.assertEqual(loader_api.drafter_choices({"arch": "deepseek41", "has_mtp": True, "has_dflash2": True}), [])
        self.assertIn("engine.drafter", loader_api.not_for_model("deepseek41"))
        self.assertNotIn("engine.drafter", loader_api.not_for_model("qwen4exp"))

    def test_the_facts_of_a_file_say_whether_it_has_the_block_drafter(self):
        with tempfile.TemporaryDirectory() as tmp:
            both = loader.model_facts(str(pack(Path(tmp) / "both.basalt", "qwen4exp", mtp=True, dflash2=True)))
            only = loader.model_facts(str(pack(Path(tmp) / "only.basalt", "qwen4exp", mtp=True)))
        self.assertEqual((both["has_mtp"], both["has_dflash2"]), (True, True))
        self.assertEqual((only["has_mtp"], only["has_dflash2"]), (True, False))
        self.assertEqual(loader_api.drafter_choices(both), ["mtp", "dflash2", "dmtp"])
        self.assertEqual(loader_api.drafter_choices(only), ["mtp"])


class Value(unittest.TestCase):
    def test_the_field_takes_a_known_drafter_and_the_loader_saves_it(self):
        for given, want in (("mtp", "mtp"), (" DFlash2 ", "dflash2"), ("DMTP", "dmtp")):
            self.assertEqual(settings.check_value("engine", "drafter", given), want)
        for bad in ("", "dspark", True, 3):
            with self.assertRaises(ValueError):
                settings.check_value("engine", "drafter", bad)
        self.assertIn(("engine", "drafter"), settings.LOADER_FIELDS)
        self.assertIn("engine.drafter", loader.ENGINE_DEFAULTS)


class InARealBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        candidates = (os.environ.get("TADAMOO_TEST_BROWSER", ""), r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                      shutil.which("google-chrome") or "", shutil.which("chromium") or "")
        cls.browser = next((p for p in candidates if p and os.path.exists(p)), None)
        cls.node = shutil.which("node")
        if not cls.browser or not cls.node:
            raise unittest.SkipTest("no headless browser or no node")

    def server(self):
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()
        tmp = tempfile.mkdtemp(prefix="ldd-data-")
        self.addCleanup(shutil.rmtree, tmp, True)
        models = Path(tmp) / "models"
        models.mkdir()
        pack(models / "Both-Drafters.basalt", "qwen4exp", mtp=True, dflash2=True)
        pack(models / "Mtp-Only.basalt", "qwen4exp", mtp=True)
        pack(models / "Other-Family.basalt", "deepseek41")
        data = Path(tmp) / "data"
        data.mkdir()
        (data / "models.json").write_text(json.dumps({"dirs": [str(models)]}), encoding="utf-8")
        env = {**os.environ, "TADAMOO_DATA": str(data), "TADAMOO_CACHE": tmp + "/cache"}
        proc = subprocess.Popen([sys.executable, "-m", "serve.server", "--mock-engine", "--port", str(port)], cwd=str(ROOT), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(lambda: (proc.terminate(), proc.wait(timeout=20)))
        url = f"http://127.0.0.1:{port}/"
        for _ in range(80):
            try:
                urllib.request.urlopen(url, timeout=1).read(1)
                break
            except (OSError, http.client.HTTPException):
                time.sleep(0.25)
        else:
            self.skipTest("the mock server did not start")
        return url

    def test_the_field_sits_with_the_mtp_box_follows_it_and_shows_only_what_the_model_has(self):
        self.maxDiff = None
        results, log = [], ""
        for screen in SCREENS:
            for lang in ("en", "it"):
                if os.environ.get("LDD_ONLY") and os.environ["LDD_ONLY"] != f"{screen}:{lang}":
                    continue
                url = self.server()
                out = subprocess.run([self.node, str(Path(__file__).resolve().parent / "loader_drafter_dom_check.js"), url, self.browser, screen, lang], capture_output=True, text=True, timeout=400)
                results += json.loads(out.stdout.strip().splitlines()[-1])
                log += out.stderr[-800:]
        self.assertEqual([r["name"] + ": " + r["error"] for r in results if not r["ok"]], [], log)
        if not os.environ.get("LDD_ONLY"):
            self.assertEqual(len(results), 4 * 3 * 2, results)


if __name__ == "__main__":
    unittest.main()
