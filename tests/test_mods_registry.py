"""The mods installed on this PC and which are on where: the program's on/off, a plan's, a conversation's and a skill's, each keeping only what differs; the conversation's process is told."""
import json
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "serve" / "tests"))

from serve.agent_sessions import SessionManager  # noqa: E402
from serve.mods_api import ModsApi  # noqa: E402
from serve.plans import PlanService  # noqa: E402
from tadamoo.mods.registry import ModError, ModRegistry  # noqa: E402
from tadamoo.personal_skills.store import PersonalSkills  # noqa: E402
from test_planner_starts import n, plan  # noqa: E402


def install(root: Path, name: str, options=None) -> None:
    folder = root / name
    (folder / ".claude-plugin").mkdir(parents=True)
    (folder / "hooks").mkdir()
    manifest = {"name": name, "version": "1.0.0", "description": f"the {name} mod"}
    if options:
        manifest["userConfig"] = options
    (folder / ".claude-plugin" / "plugin.json").write_text(json.dumps(manifest), encoding="utf-8")
    (folder / "hooks" / "hooks.json").write_text(json.dumps({"modules": ["./register.ts"]}), encoding="utf-8")
    (folder / "hooks" / "register.ts").write_text("export const register = () => {}\n", encoding="utf-8")


@pytest.fixture
def mods_root(tmp_path):
    root = tmp_path / "mods"
    install(root, "alpha", {"greeting": {"type": "string", "default": "hi"}})
    install(root, "beta")
    (root / "notamod").mkdir()
    return root


def test_the_installed_mods_are_the_folders_that_are_mods_and_a_new_one_is_on(mods_root):
    reg = ModRegistry(mods_root)
    assert [m["id"] for m in reg.installed()] == ["alpha", "beta"] and all(m["enabled"] for m in reg.listing())
    alpha = reg.get("alpha")
    assert alpha["options"] == {"greeting": "hi"} and alpha["entry"].endswith("register.ts") and alpha["version"] == "1.0.0"
    with pytest.raises(ModError):
        reg.get("nothing")


def test_each_level_keeps_only_what_differs_and_the_last_one_wins(mods_root):
    reg = ModRegistry(mods_root)
    assert [s["id"] for s in reg.specs()] == ["alpha", "beta"]
    reg.set_enabled("beta", False)
    assert [s["id"] for s in reg.specs()] == ["alpha"]                                                    # off for the program
    assert [s["id"] for s in reg.specs([{"beta": True}])] == ["alpha", "beta"]                           # a conversation turns it on again
    assert [s["id"] for s in reg.specs([{"alpha": False}, {"beta": True}, {"alpha": True}])] == ["alpha", "beta"]
    assert reg.listing()[1]["enabled"] is False
    with pytest.raises(ModError):
        reg.set_enabled("beta", "yes")


@pytest.fixture
def mgr(tmp_path, mods_root):
    made = SessionManager(tmp_path / "j", "http://127.0.0.1:1", command=None, tick_s=0.1, mods=ModRegistry(mods_root))
    yield made
    made.shutdown()


def test_a_conversation_gets_the_file_of_the_mods_it_has_on_and_a_running_one_is_told(mgr, tmp_path):
    sid = mgr.create(str(tmp_path))["id"]
    told = []
    mgr._tell_if_running = lambda s, cmd: told.append((s, cmd)) or True
    history = mgr.history_dir(sid)
    assert [m["id"] for m in json.loads(mgr._mods_file(mgr._record(sid), history).read_text(encoding="utf-8"))] == ["alpha", "beta"]
    out = mgr.set_mods(sid, {"beta": False})
    assert out["mods"] == {"beta": False}
    sent = told[-1][1]
    assert sent["cmd"] == "mods" and [m["id"] for m in json.loads(Path(sent["file"]).read_text(encoding="utf-8"))] == ["alpha"]
    mgr.set_mods(sid, {"beta": None})                                                                    # follows the program again
    assert mgr.get(sid)["mods"] == {} and len(json.loads(Path(told[-1][1]["file"]).read_text(encoding="utf-8"))) == 2
    mgr.set_mods(sid, {"alpha": False, "beta": False})
    assert told[-1][1]["file"] == ""                                                                      # none on: no file
    with pytest.raises(Exception):
        mgr.set_mods(sid, {"alpha": "yes"})


def test_a_plan_a_conversation_that_carries_it_and_a_skill_each_turn_mods_on_or_off(mgr, tmp_path, mods_root):
    svc = PlanService(tmp_path / "planner")
    svc.create({"plan": plan("p", n("a")), "profile": {"mods": {"alpha": False}}})
    assert svc.mods_of("p") == {"alpha": False} and svc.mods_of("missing") == {}
    mgr.plan_mods = svc.mods_of
    sid = mgr.create(str(tmp_path), inference_ref={"plan": "p", "overrides": {}})["id"]
    assert [m["id"] for m in json.loads(mgr._mods_file(mgr._record(sid), mgr.history_dir(sid)).read_text(encoding="utf-8"))] == ["beta"]
    mgr.set_mods(sid, {"alpha": True})                                                                   # the conversation's own beats the plan's
    assert [m["id"] for m in json.loads(mgr._mods_file(mgr._record(sid), mgr.history_dir(sid)).read_text(encoding="utf-8"))] == ["alpha", "beta"]
    mgr._skill_mods[sid] = {"beta": False}                                                                # a skill that runs turns one off while it does
    assert [m["id"] for m in json.loads(mgr._mods_file(mgr._record(sid), mgr.history_dir(sid)).read_text(encoding="utf-8"))] == ["alpha"]


def test_the_api_lists_toggles_and_changes_what_a_component_turns_on(mgr, tmp_path, mods_root):
    svc = PlanService(tmp_path / "planner")
    svc.create({"plan": plan("p", n("a")), "profile": {}})
    skills = PersonalSkills(tmp_path / "skills")
    skills.save({"name": "Greeter", "params": []}, "def main(params):\n    return 'hi'\n")
    mgr.skills = skills
    sid = mgr.create(str(tmp_path))["id"]
    api = ModsApi(mgr.mods, lambda: mgr, lambda: svc)
    assert [m["id"] for m in api.listing()["mods"]] == ["alpha", "beta"]
    assert api.toggle("beta", {"enabled": False})["mod"]["enabled"] is False
    assert api.component("session", sid)["on"] == ["alpha"]
    assert api.change("session", sid, {"set": {"beta": True}})["on"] == ["alpha", "beta"]
    assert api.change("plan", "p", {"set": {"alpha": False}})["mine"] == {"alpha": False} and svc.mods_of("p") == {"alpha": False}
    assert api.change("skill", "greeter", {"set": {"alpha": False}})["mine"] == {"alpha": False} and skills.get("greeter")["mods"] == {"alpha": False}
    with pytest.raises(ModError):
        api.change("session", sid, {"set": {"ghost": True}})
    with pytest.raises(ModError):
        api.change("session", sid, {"set": {"alpha": "yes"}})
