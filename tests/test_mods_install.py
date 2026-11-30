"""Getting mods onto the PC and off it from a folder or a repository with a marketplace, and how much of a mod runs here (read from its source)."""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from tadamoo.mods import compat, installer
from tadamoo.mods.registry import ModError, ModRegistry

FIXTURES = Path(os.environ.get("TADAMOO_MOD_FIXTURES", "D:/tmp/ccmods"))


def make_mod(folder: Path, name: str, source: str, description: str = "") -> Path:
    (folder / ".claude-plugin").mkdir(parents=True)
    (folder / "hooks").mkdir()
    (folder / ".claude-plugin" / "plugin.json").write_text(json.dumps({"name": name, "version": "1.2.0", "description": description or f"the {name} mod"}), encoding="utf-8")
    (folder / "hooks" / "hooks.json").write_text(json.dumps({"modules": ["./register.ts"]}), encoding="utf-8")
    (folder / "hooks" / "register.ts").write_text(source, encoding="utf-8")
    return folder


FULL = "export const register = on => on('tool.call', ($, e, next) => { $.ui.status('x'); return next(e) })\n"
PARTIAL = "export const register = on => { on('turn.step', () => {}); on('tool.call', async ($, e, next) => { await $.audio.play({ asset: 'a' }); return next(e) }) }\n"


def test_a_mod_is_read_for_how_much_of_it_runs_here(tmp_path):
    a = make_mod(tmp_path / "a", "a", FULL)
    b = make_mod(tmp_path / "b", "b", PARTIAL)
    assert compat.scan(a)["level"] == "full" and compat.scan(a)["events"] == ["tool.call"] and compat.scan(a)["calls"] == ["ui.status"]
    got = compat.scan(b)
    assert got["level"] == "partial" and got["missing_events"] == ["turn.step"] and got["missing_calls"] == ["audio.play"]
    c = make_mod(tmp_path / "c", "c", "export const register = on => on('turn.step', () => {})\n")
    assert compat.scan(c)["level"] == "none"


def test_a_mod_is_installed_from_a_folder_replaced_by_a_newer_copy_and_removed(tmp_path):
    reg = ModRegistry(tmp_path / "mods")
    src = make_mod(tmp_path / "src" / "guard", "guard", FULL)
    out = installer.install(reg, str(src))
    assert out["mod"]["id"] == "guard" and out["compat"]["level"] == "full" and (tmp_path / "mods" / "guard" / "hooks" / "register.ts").is_file()
    reg.set_enabled("guard", False)
    (src / "hooks" / "register.ts").write_text(PARTIAL, encoding="utf-8")
    again = installer.install(reg, str(src))                                                    # an update: the earlier copy is replaced
    assert again["compat"]["level"] == "partial" and "audio.play" in (tmp_path / "mods" / "guard" / "hooks" / "register.ts").read_text(encoding="utf-8")
    assert reg.enabled("guard") is False                                                         # what the person chose stays
    assert installer.remove(reg, "guard") == {"removed": "guard"} and reg.installed() == [] and not (tmp_path / "mods" / "guard").exists()
    with pytest.raises(ModError):
        installer.install(reg, str(tmp_path / "nothing"))
    with pytest.raises(ModError):
        installer.install(reg, str(tmp_path / "src"))                                            # a folder with no mod in it


@pytest.mark.skipif(shutil.which("git") is None, reason="no git")
def test_a_repository_with_a_marketplace_offers_its_mods_and_installs_the_one_named(tmp_path):
    repo = tmp_path / "repo"
    make_mod(repo / "mods" / "alpha", "alpha", FULL, "does alpha things")
    make_mod(repo / "mods" / "beta", "beta", PARTIAL, "does beta things")
    (repo / "mods" / "notamod").mkdir()
    (repo / ".claude-plugin").mkdir()
    (repo / ".claude-plugin" / "marketplace.json").write_text(json.dumps({"name": "market", "plugins": [
        {"name": "alpha", "source": "./mods/alpha", "description": "does alpha things"}, {"name": "beta", "source": "./mods/beta"},
        {"name": "notamod", "source": "./mods/notamod"}, {"name": "outside", "source": "../elsewhere"}]}), encoding="utf-8")
    for cmd in (["init", "-q"], ["add", "."], ["-c", "user.email=a@b", "-c", "user.name=t", "commit", "-q", "-m", "x"]):
        subprocess.run(["git", *cmd], cwd=repo, check=True, capture_output=True)
    found = installer.search(str(repo), "")
    assert [f["name"] for f in found] == ["alpha", "beta"] and found[1]["compat"]["level"] == "partial"
    assert [f["name"] for f in installer.search(str(repo), "ALPHA")] == ["alpha"]
    reg = ModRegistry(tmp_path / "mods")
    with pytest.raises(ModError):
        installer.install(reg, str(repo))                                                        # two mods: one must be named
    assert installer.install(reg, str(repo), "beta")["mod"]["id"] == "beta" and [m["id"] for m in reg.installed()] == ["beta"]
    with pytest.raises(ModError):
        installer.install(reg, str(repo), "gamma")


@pytest.mark.skipif(not FIXTURES.is_dir(), reason="no copy of the official mods")
def test_the_official_mods_are_read_and_say_how_much_of_each_runs_here():
    levels = {name: compat.scan(FIXTURES / name)["level"] for name in ("agents-md", "privacy", "hipaa-default", "sec-default", "telemetry", "diff", "easel")}
    assert set(levels.values()) <= {"full", "partial", "none"} and levels["sec-default"] == "partial" and levels["diff"] == "partial"


# -- keeping up -----------------------------------------------------------------------------------------------------------------------------------

def test_the_names_of_a_declaration_are_compared_with_what_was_seen_and_with_what_is_answered(tmp_path, monkeypatch):
    from tadamoo.mods import updates
    reg = ModRegistry(tmp_path / "mods")
    v1 = tmp_path / "v1.d.ts"
    v1.write_text("// Written by Claude Code 2.1.312\n  'tool.call': X;\n  'fs.read': Y;\n  'fs.copy': Z;\n  'ui.toast': W;\n", encoding="utf-8")
    first = updates.check_api(reg, v1)
    assert first["checked"] and first["version"] == "2.1.312" and first["names"] == 4 and first["answered"] == 3 and first["new"] == [] and first["gone"] == []
    v2 = tmp_path / "v2.d.ts"
    v2.write_text("// Written by Claude Code 2.1.400\n  'tool.call': X;\n  'fs.read': Y;\n  'fs.remove': Z;\n  'ui.toast': W;\n", encoding="utf-8")
    second = updates.check_api(reg, v2)
    assert second["new"] == ["fs.remove"] and second["gone"] == ["fs.copy"] and second["version"] == "2.1.400"
    monkeypatch.delenv("TADAMOO_CC_TYPES", raising=False)
    assert updates.check_api(ModRegistry(tmp_path / "other"))["checked"] is False                       # no copy and no network asked: it says so


@pytest.mark.skipif(shutil.which("git") is None, reason="no git")
def test_a_mod_installed_from_a_repository_is_checked_against_its_newest_commit(tmp_path):
    from tadamoo.mods import updates
    repo = tmp_path / "repo"
    make_mod(repo, "watched", FULL)
    git = lambda *a: subprocess.run(["git", "-c", "user.email=a@b", "-c", "user.name=t", *a], cwd=repo, check=True, capture_output=True)
    git("init", "-q"); git("add", "."); git("commit", "-q", "-m", "one")
    reg = ModRegistry(tmp_path / "mods")
    url = repo.as_posix()
    sh = installer._origin(url, repo)                                                                      # a folder is no repository address: nothing to watch
    assert "commit" not in sh
    folder = reg.root / "watched"
    shutil.copytree(repo, folder, ignore=shutil.ignore_patterns(".git"))
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True).stdout.strip()
    (folder / ".tadamoo-source.json").write_text(json.dumps({"source": "x/y", "url": url, "commit": head}), encoding="utf-8")
    assert updates.check_mods(reg)[0]["update"] is False
    (repo / "hooks" / "register.ts").write_text(PARTIAL, encoding="utf-8")
    git("add", "."); git("commit", "-q", "-m", "two")
    got = updates.check_mods(reg)[0]
    assert got["update"] is True and got["installed"] != got["latest"]
    out = updates.run(reg, fetch=False)
    assert out["pending"] == 1 and updates.last(reg)["mods"][0]["id"] == "watched" and updates.due(reg) is False and updates.due(reg, now=out["at"] + 25 * 3600) is True
