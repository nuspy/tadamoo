"""The embeddings/Docling Python environment: find a suitable Python already on this PC, build a venv for it, install torch (CUDA 13), transformers and
docling into it, never download an interpreter."""
from pathlib import Path

import pytest

from tadamoo.rag import embed_env as ee


class FakeRun:
    def __init__(self, returncode=0, out="", err=""):
        self.returncode, self.stdout, self.stderr = returncode, out, err


def test_find_python_keeps_only_3_10_through_3_14_and_skips_what_does_not_answer(monkeypatch):
    def fake_run(argv, timeout, env=None):
        version = {"old": "3 9", "new": "3 14", "toonew": "3 15", "mid": "3 12"}.get(Path(argv[0]).name)
        if version is None:
            raise OSError("no such interpreter")
        return FakeRun(0, version)
    monkeypatch.setattr(ee, "_run", fake_run)
    assert ee.find_python(["old", "broken", "toonew", "mid"]) == "mid"
    assert ee.find_python(["old", "toonew"]) == ""


def test_install_builds_the_venv_pins_torchs_cuda13_index_then_transformers_and_docling(tmp_path, monkeypatch):
    monkeypatch.setattr(ee, "find_python", lambda: "py312")
    calls = []

    def fake_run(argv, timeout, env=None):
        calls.append(argv)
        if argv[1:3] == ["-m", "venv"]:
            (tmp_path / "rt" / "venv" / "Scripts").mkdir(parents=True, exist_ok=True)
            (tmp_path / "rt" / "venv" / "Scripts" / "python.exe").write_bytes(b"")
        return FakeRun(0)
    rt = ee.Runtime(tmp_path / "rt", runner=fake_run)
    assert not rt.installed()
    said = []
    rt.install(say=said.append)
    assert rt.installed() and any("installed" in s for s in said)
    assert calls[0][1:3] == ["-m", "venv"]
    torch_call = next(c for c in calls if ee.TORCH in c)
    assert "--index-url" in torch_call and torch_call[torch_call.index("--index-url") + 1] == ee.TORCH_INDEX
    pkgs_call = calls[-1]
    assert all(p in pkgs_call for p in ee.PACKAGES)


def test_install_without_a_suitable_python_refuses_clearly(tmp_path, monkeypatch):
    monkeypatch.setattr(ee, "find_python", lambda: "")
    rt = ee.Runtime(tmp_path / "rt", runner=lambda *a, **k: FakeRun(0))
    with pytest.raises(ee.EmbedEnvError, match="3.10"):
        rt.install()
    assert not rt.installed()


REAL_PIN = ee.torch_pin


@pytest.fixture(autouse=True)
def an_nvidia_pc(monkeypatch):
    monkeypatch.setattr(ee.Runtime, "_uv", staticmethod(lambda: None))                       # these tests are about a copy without uv; the last ones have it
    monkeypatch.setattr(ee, "torch_pin", lambda device="": (ee.TORCH, ee.TORCH_INDEX))


def test_torch_follows_the_card_of_the_pc(monkeypatch):
    from serve import hw_profile
    for profile, want in (("blackwell", (ee.TORCH, ee.TORCH_INDEX)), ("nvidia", (ee.TORCH, ee.TORCH_INDEX)),
                          ("amd", (ee.TORCH_CPU, ee.TORCH_CPU_INDEX)), ("cpu", (ee.TORCH_CPU, ee.TORCH_CPU_INDEX))):
        monkeypatch.setattr(hw_profile, "detect", lambda p=profile: p)
        assert REAL_PIN() == want, profile
    assert ee.TORCH_CPU_INDEX == hw_profile.TORCH_CPU_INDEX and ee.TORCH_CPU.endswith("+cpu")


def test_on_a_pc_without_an_nvidia_card_the_environment_gets_the_cpu_torch(tmp_path, monkeypatch):
    monkeypatch.setattr(ee, "torch_pin", lambda device="": (ee.TORCH_CPU, ee.TORCH_CPU_INDEX))
    monkeypatch.setattr(ee, "find_python", lambda: "py312")
    calls = []

    def fake_run(argv, timeout, env=None):
        calls.append(argv)
        if argv[1:3] == ["-m", "venv"]:
            (tmp_path / "rt" / "venv" / "Scripts").mkdir(parents=True, exist_ok=True)
            (tmp_path / "rt" / "venv" / "Scripts" / "python.exe").write_bytes(b"")
        return FakeRun(0)
    ee.Runtime(tmp_path / "rt", runner=fake_run).install()
    torch_call = next(c for c in calls if ee.TORCH_CPU in c)
    assert torch_call[torch_call.index("--index-url") + 1] == ee.TORCH_CPU_INDEX and not any(ee.TORCH in c for c in calls)


def test_install_removes_the_half_made_venv_when_torch_fails_to_install(tmp_path, monkeypatch):
    monkeypatch.setattr(ee, "find_python", lambda: "py312")

    def fake_run(argv, timeout, env=None):
        if argv[1:3] == ["-m", "venv"]:
            (tmp_path / "rt" / "venv" / "Scripts").mkdir(parents=True, exist_ok=True)
            (tmp_path / "rt" / "venv" / "Scripts" / "python.exe").write_bytes(b"")
            return FakeRun(0)
        if ee.TORCH in argv:
            return FakeRun(1, err="no matching distribution")
        return FakeRun(0)
    rt = ee.Runtime(tmp_path / "rt", runner=fake_run)
    with pytest.raises(ee.EmbedEnvError, match="no matching distribution"):
        rt.install()
    assert not rt.installed()


def test_install_removes_the_venv_when_transformers_or_docling_fail_after_torch_succeeded(tmp_path, monkeypatch):
    monkeypatch.setattr(ee, "find_python", lambda: "py312")

    def fake_run(argv, timeout, env=None):
        if argv[1:3] == ["-m", "venv"]:
            (tmp_path / "rt" / "venv" / "Scripts").mkdir(parents=True, exist_ok=True)
            (tmp_path / "rt" / "venv" / "Scripts" / "python.exe").write_bytes(b"")
            return FakeRun(0)
        if any(p in argv for p in ee.PACKAGES):
            return FakeRun(1, err="docling needs a newer pip")
        return FakeRun(0)
    rt = ee.Runtime(tmp_path / "rt", runner=fake_run)
    with pytest.raises(ee.EmbedEnvError, match="docling needs a newer pip"):
        rt.install()
    assert not rt.installed()


def test_probe_reads_cuda_or_cpu_from_the_venvs_own_torch_and_is_empty_without_one(tmp_path):
    rt = ee.Runtime(tmp_path / "rt", runner=lambda *a, **k: FakeRun(0))
    assert rt.probe() == ""
    (rt.venv / "Scripts").mkdir(parents=True)
    (rt.venv / "Scripts" / "python.exe").write_bytes(b"")
    rt2 = ee.Runtime(tmp_path / "rt", runner=lambda argv, timeout, env=None: FakeRun(0, "cuda"))
    assert rt2.probe() == "cuda"


def test_remove_deletes_the_venv(tmp_path, monkeypatch):
    monkeypatch.setattr(ee, "find_python", lambda: "py312")

    def fake_run(argv, timeout, env=None):
        if argv[1:3] == ["-m", "venv"]:
            (tmp_path / "rt" / "venv" / "Scripts").mkdir(parents=True, exist_ok=True)
            (tmp_path / "rt" / "venv" / "Scripts" / "python.exe").write_bytes(b"")
        return FakeRun(0)
    rt = ee.Runtime(tmp_path / "rt", runner=fake_run)
    rt.install()
    assert rt.installed()
    rt.remove()
    assert not rt.installed()


def test_with_uv_no_python_has_to_be_on_the_pc_and_an_unfinished_environment_is_not_a_ready_one(tmp_path, monkeypatch):
    monkeypatch.setattr(ee.Runtime, "_uv", staticmethod(lambda: "uv"))
    monkeypatch.setattr(ee, "find_python", lambda: "")
    calls, fail = [], [True]

    def fake_run(argv, timeout, env=None):
        calls.append(argv)
        if argv[1] == "venv":
            (tmp_path / "rt" / "venv" / "Scripts").mkdir(parents=True)
            (tmp_path / "rt" / "venv" / "Scripts" / "python.exe").write_bytes(b"")
        return FakeRun(1, err="connection reset") if argv[1] == "pip" and fail else FakeRun(0)
    rt = ee.Runtime(tmp_path / "rt", runner=fake_run)
    with pytest.raises(ee.EmbedEnvError, match="connection reset"):
        rt.install()
    assert not rt.installed() and rt.ready_python() is None and rt.info()["python_found"]
    fail.clear()
    rt.install(device="gpu")
    assert rt.installed() and [c[1] for c in calls] == ["venv", "pip", "pip"]                 # the second try goes on from the same environment
    assert ee.TORCH in calls[-1] and "torchvision" in calls[-1] and all(p in calls[-1] for p in ee.PACKAGES)
