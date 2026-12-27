"""The optional parts and their Install button: the installs run on a fake computer, the page's button on a stand-in DOM."""
import hashlib
import json
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from serve import addons, components, rea_api
from serve.tests.test_rea_api import FakeHost
from tadamoo import addon_path

WEB = Path(__file__).resolve().parents[1] / "web"


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("TADAMOO_DATA", str(tmp_path / "data"))
    monkeypatch.setattr(sys, "path", list(sys.path))
    host = FakeHost()
    monkeypatch.setattr(rea_api, "HOST", host)
    monkeypatch.setattr(components, "_job", {"running": False, "id": "", "ok": None, "output": "", "finished": 0.0})
    return host


def carried(tmp_path, monkeypatch, body="VALUE = 7\n"):
    folder = tmp_path / "addons"
    (folder / "python").mkdir(parents=True)
    pack = folder / "python" / components.DARKWEB_FILE
    with zipfile.ZipFile(pack, "w") as z:
        z.writestr("darkweb/__init__.py", body)
    monkeypatch.setattr(addons, "addons_dir", lambda: folder)
    return hashlib.sha256(pack.read_bytes()).hexdigest()


def test_every_part_is_described_in_both_languages_and_has_a_way(home):
    seen = components.overview()["components"]
    assert {c["id"] for c in seen} == set(components.TABLE)
    for c in seen:
        assert all(s["en"] and s["it"] for s in c["steps"])
        assert c["name"]["it"] and c["what"]["en"] and c["what"]["it"] and c["link"].startswith("https://")
        spec = components.TABLE[c["id"]]
        assert bool(spec.get("do")) != bool(spec.get("ways"))


def test_the_dark_web_package_is_unpacked_only_when_it_is_the_expected_one(home, tmp_path, monkeypatch):
    digest = carried(tmp_path, monkeypatch)
    here = addon_path.folder() / "darkweb" / "__init__.py"
    monkeypatch.setitem(components.TABLE["darkweb"], "have", here.is_file)
    job = components.install("darkweb", wait=True)["job"]
    assert job["ok"] is False and "SHA-256" in job["output"] and not here.exists()
    monkeypatch.setattr(components, "DARKWEB_SHA256", digest)
    out = components.install("darkweb", wait=True)
    assert out["job"]["ok"] is True, out["job"]
    assert here.read_text() == "VALUE = 7\n" and str(addon_path.folder()) == sys.path[-1]


def test_a_python_package_is_the_pinned_one_and_goes_in_the_persons_folder(home, monkeypatch):
    ran = []
    monkeypatch.setattr(home, "run", lambda argv, timeout: (ran.append(argv), (0, "done"))[1])
    monkeypatch.setitem(components.TABLE["psutil"], "have", lambda: bool(ran))
    assert components.install("psutil", wait=True)["job"]["ok"] is True
    assert ran[0][-1].startswith("psutil==") and ran[0][ran[0].index("--target") + 1] == str(addon_path.folder())


def test_requests_that_are_refused(home, monkeypatch):
    assert components.route("POST", "/api/components/install", {"id": "rm -rf"})[0] == 404
    assert components.route("POST", "/api/components/install", {"id": ["x"]})[0] == 404
    monkeypatch.setitem(components.TABLE["pandoc"], "have", lambda: False)
    monkeypatch.setattr(components, "_ways", lambda spec: [])
    assert components.route("POST", "/api/components/install", {"id": "pandoc"})[1]["error"]["code"] == "manual"
    monkeypatch.setitem(components.TABLE["psutil"], "have", lambda: False)
    components._job["running"] = True
    assert components.route("POST", "/api/components/install", {"id": "psutil"})[1]["error"]["code"] == "busy"


def test_a_failed_install_says_why(home, monkeypatch):
    monkeypatch.setitem(components.TABLE["psutil"], "have", lambda: False)
    monkeypatch.setitem(components.TABLE["psutil"], "do", lambda: (1, "no such version"))
    job = components.install("psutil", wait=True)["job"]
    assert job["ok"] is False and "no such version" in job["output"] and not job["running"]


def test_a_job_that_ends_while_the_parts_are_looked_at_is_not_told_as_ended(home, monkeypatch):
    components._job["running"] = True
    monkeypatch.setattr(components, "view", lambda cid: components._job.update(running=False, ok=True) or {"id": cid, "installed": False})
    assert components.overview()["job"]["running"] is True


def test_every_box_in_the_pages_names_a_known_part():
    used = set()
    for f in WEB.glob("*.js"):
        text = f.read_text(encoding="utf-8")
        used |= set(re.findall(r'Components\.box\("([\w-]+)"', text)) | set(re.findall(r'part\("([\w-]+)"\)', text)) | set(re.findall(r'component: "([\w-]+)"', text))
    assert {"darkweb", "gnupg", "psutil", "addons", "zadig", "pandoc", "stt-web"} <= used <= set(components.TABLE)


@pytest.mark.skipif(not shutil.which("node"), reason="node runs the page on the stand-in DOM")
def test_the_button_installs_on_the_second_press_and_tells_the_page():
    out = subprocess.run(["node", str(Path(__file__).with_name("components_dom_check.js"))], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout) == {"posted": ["darkweb"], "done": 1, "failed": True}


def test_the_photo_reader_goes_in_the_persons_folder_for_the_python_of_the_voice_service(home, tmp_path, monkeypatch):
    root = tmp_path / "app"
    (root / "voice" / "venv").mkdir(parents=True)
    (root / "voice" / "venv" / "pyvenv.cfg").write_text("home = x\nversion = 3.11.9\n", encoding="utf-8")
    monkeypatch.setattr(components, "ROOT", root)
    ran = []
    monkeypatch.setattr(home, "run", lambda argv, timeout=0: ran.append(argv) or (0, ""))
    assert components._opencv_have() is False and components._opencv() == (0, "")
    target = Path(ran[0][ran[0].index("--target") + 1])
    assert target.name == "py311" and str(target).startswith(str(tmp_path / "data")) and "--no-deps" in ran[0] and ":all:" in ran[0]          # ready packages only
    (target / "cv2").mkdir()
    (target / "cv2" / "__init__.py").write_text("")
    assert components._opencv_have() is True
