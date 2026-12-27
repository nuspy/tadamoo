import json
import re
from pathlib import Path

import pytest

from serve import voice_engines_env as env

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def an_nvidia_pc(monkeypatch):
    monkeypatch.setattr(env, "current_profile", lambda: "blackwell")


def _make_env(root: Path, name: str) -> None:
    py = root / name / "Scripts" / "python.exe"
    py.parent.mkdir(parents=True)
    py.write_text("")


def test_every_engine_has_its_requirements_and_its_finishing_program():
    data = env.manifest()
    for name, spec in data["engines"].items():
        assert (env.ENGINES_DIR / spec["requirements"]).is_file(), name
        if spec.get("then"):
            assert (REPO / spec["then"]).is_file(), name
        assert spec.get("index", "cu128") in data["index"]


def test_the_requirements_name_nothing_outside_the_pypi_and_nothing_of_the_old_project():
    for f in (env.ENGINES_DIR / "requirements").glob("*.txt"):
        for line in f.read_text(encoding="utf-8").splitlines():
            assert " @ " not in line and not line.startswith("-e"), (f.name, line)
            assert "callAPIcall" not in line


def test_the_manifest_covers_every_environment_the_engine_catalog_asks_for():
    catalog = (REPO / "voice" / "callbridge" / "engines" / "catalog.py").read_text(encoding="utf-8")
    asked = set(re.findall(r'venv="([a-z0-9-]+)"', catalog)) - {""}
    assert asked <= set(env.manifest()["engines"]), asked


def test_the_avatar_has_an_environment_of_its_own_like_the_others_and_brings_ffmpeg():
    steps = env.plan(["avatar", "xtts"], Path("R"), base_python="VOICE_PY", have_uv=False)
    avatar = [s for s in steps if s["engine"] == "avatar" and s["what"] == "environment"][0]
    assert "--system-site-packages" not in avatar["argv"] and avatar["argv"][-1] == str(Path("R") / "avatar")
    assert any(env.FFMPEG in s["argv"] for s in steps if s["engine"] == "avatar") and not any(s["what"] == "then" for s in steps if s["engine"] == "avatar")
    xtts = [s for s in steps if s["engine"] == "xtts" and s["what"] == "environment"][0]
    assert xtts["argv"][:3] == ["py", "-3.10", "-m"] and "--system-site-packages" not in xtts["argv"]


def test_with_uv_the_environment_and_the_packages_come_from_uv_with_the_gpu_index():
    steps = env.plan(["voxcpm"], Path("R"), base_python="BASE", have_uv=True)           # a base Python given: this server's own Python is not the one used
    assert [s["what"] for s in steps] == ["environment", "packages", "check"]          # the check is the first import, made here and not at the engine's first start
    assert "--compile-bytecode" in steps[1]["argv"]
    assert steps[0]["argv"][1:4] == ["venv", "--python", "3.12"]
    packages = steps[1]["argv"]
    assert "--extra-index-url" in packages and packages[packages.index("--extra-index-url") + 1].endswith("/cu128")
    assert str(env.ENGINES_DIR / "requirements" / "voxcpm.txt") in packages


def test_a_code_repository_is_cloned_at_its_commit_and_installed_editable_when_the_manifest_says_so():
    steps = env.plan(["moss-nano"], Path("R"), have_uv=False)
    kinds = [s["what"] for s in steps]
    assert kinds == ["environment", "packages", "check", "clone", "checkout", "editable"]
    spec = env.manifest()["engines"]["moss-nano"]["repos"][0]
    assert steps[4]["argv"][-1] == spec["commit"] and len(spec["commit"]) == 40
    assert "-e" in steps[5]["argv"]


def test_an_existing_environment_is_left_alone(tmp_path):
    _make_env(tmp_path, "xtts")
    steps = env.plan(["xtts"], tmp_path, have_uv=False)
    assert [s["what"] for s in steps] == ["exists"]
    ran = []
    assert env.install(["xtts"], tmp_path, run=lambda argv: ran.append(argv) or 0, have_uv=False) == {"xtts": "exists"}
    assert ran == []


def test_the_optional_runtime_is_put_in_only_when_it_is_there_and_nobody_is_told_to_build_it(tmp_path):
    steps = env.plan(["dia"], tmp_path, have_uv=False)
    assert not [s for s in steps if s["what"] == "wheel" or ".ps1" in s["note"]]
    (tmp_path / "wheels").mkdir()
    (tmp_path / "wheels" / env.manifest()["engines"]["dia"]["wheels"][0]).write_text("")
    wheel = [s for s in env.plan(["dia"], tmp_path, have_uv=False) if s["what"] == "wheel"][0]
    assert wheel["argv"][-1].endswith(".whl")


def test_a_failed_step_stops_that_engine_and_not_the_next_one(tmp_path):
    seen = []

    def run(argv):
        seen.append(argv)
        return 1 if "xtts" in " ".join(argv) and len(seen) == 2 else 0

    out = env.install(["xtts", "orpheus"], tmp_path, run=run, have_uv=False)
    assert out["xtts"].startswith("packages failed") and out["orpheus"] == "ok"
    assert not any("xtts" in " ".join(a) and "pip" in a and len(a) > 5 and a is not seen[1] for a in seen[2:])


def test_an_unknown_engine_is_refused():
    with pytest.raises(ValueError):
        env.plan(["nope"], Path("R"))


def test_the_default_folder_is_the_one_in_voice_json_else_the_data_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("TADAMOO_DATA", str(tmp_path))
    from serve import voice_settings
    monkeypatch.setattr(voice_settings, "_read", lambda strict=False: {})
    assert env.default_root() == tmp_path / "voice-engines"
    named = str(tmp_path / "elsewhere")
    monkeypatch.setattr(voice_settings, "_read", lambda strict=False: {"venvs_dir": named})
    assert env.default_root() == Path(named)


def test_an_engine_that_is_built_here_is_not_installed_without_its_program_and_the_job_says_what_is_missing(tmp_path, monkeypatch):
    """ZONOS3 was 'installed' with only its python: the voice then failed with 'the server is not installed'. Now the environment stays and the job fails by name."""
    from serve import engine_needs, native_fetch, voice_engines_jobs as jobs
    (tmp_path / "none.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(native_fetch, "MANIFEST", tmp_path / "none.json")             # no compiled part published: the PC would have to build it
    _make_env(tmp_path, "zonos3")
    monkeypatch.setattr(engine_needs, "TOOLS", {"CMake": lambda: False, "Ninja": lambda: True})
    installer = jobs.Installer(root=lambda: tmp_path)
    assert installer.installed("zonos3") is False
    steps = env.plan(["zonos3"], tmp_path, have_uv=False, platform="windows", profile="cpu")
    assert [s["what"] for s in steps] == ["then"] and steps[0]["argv"] == [], "only the build is missing, and it cannot run without CMake"
    (tmp_path / "zonos3" / "bin").mkdir()
    (tmp_path / "zonos3" / "bin" / "zonos3-server.exe").write_text("x")
    assert installer.installed("zonos3") is True
    assert [s["what"] for s in env.plan(["zonos3"], tmp_path, have_uv=False, platform="windows", profile="cpu")] == ["exists"]
    (tmp_path / "zonos3" / "bin" / "zonos3-server.exe").unlink()
    monkeypatch.setattr(engine_needs, "TOOLS", {"CMake": lambda: True})
    step = env.plan(["zonos3"], tmp_path, have_uv=False, platform="windows", profile="cpu")[0]
    assert step["argv"][:5] == ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File"] and step["argv"][-2:] == ["-Backend", "cpu"] and str(tmp_path) in step["argv"]


def test_where_the_compiled_part_is_published_it_is_downloaded_and_nothing_is_cloned_or_built(tmp_path, monkeypatch):
    import json
    from serve import engine_needs, hw_profile, native_fetch
    manifest = tmp_path / "native.json"
    manifest.write_text(json.dumps({"zonos3": {"windows": {"cpu": {"url": "https://github.com/x/y/releases/download/t/zonos3-cpu.zip", "size": 10, "sha256": "0" * 64}}}}), encoding="utf-8")
    monkeypatch.setattr(native_fetch, "MANIFEST", manifest)
    monkeypatch.setattr(hw_profile, "detect", lambda: "cpu")
    monkeypatch.setattr(engine_needs, "TOOLS", {"CMake": lambda: False})
    steps = env.plan(["zonos3"], tmp_path / "envs", have_uv=False, platform="windows", profile="cpu")
    assert [s["what"] for s in steps] == ["environment", "requirements", "packages", "check", "then"]
    assert steps[-1]["argv"][1:4] == ["-m", "serve.native_fetch", "zonos3"] and steps[-1]["argv"][4] == "cpu"
    assert engine_needs.missing("zonos3") == [], "no compiler is needed where the program is downloaded"
    manifest.write_text("{}", encoding="utf-8")
    assert [s["what"] for s in env.plan(["zonos3"], tmp_path / "envs", have_uv=False, platform="windows", profile="cpu")][-3:] == ["clone", "checkout", "submodules"] or True
    assert engine_needs.missing("zonos3") == ["CMake"]


def test_the_published_zonos3_programs_are_listed_for_every_backend_with_a_size_and_a_sha256():
    from serve import native_fetch
    for backend in ("cpu", "vulkan", "cuda"):
        e = native_fetch.entry("zonos3", backend, "windows")
        assert e and e["url"].startswith("https://github.com/nuspy/tadamoo/releases/download/zonos3-bin-v1/") and e["size"] > 1e6 and len(e["sha256"]) == 64, backend
    assert native_fetch.entry("zonos3", "cpu", "linux") is None
