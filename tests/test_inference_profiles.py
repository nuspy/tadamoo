"""Inference profiles: stable ids, the machine's own profile that is never deleted, complete settings, the settings of a component worked out from a reference and
its differences, and the thinking level mapped to the nearest one a route offers."""
import json

import pytest

from serve import inference_profiles as ip
from serve import profiles
from tadamoo.llmswitch import reasoning
from tadamoo.planner import dag


@pytest.fixture(autouse=True)
def own_data_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("TADAMOO_DATA", str(tmp_path / "data"))


def save(name, settings):
    profiles.change({"action": "save", "kind": "inference", "name": name, "settings": settings})


def preset(name):
    return profiles._read()["inference"][name]


# -- the nearest level ------------------------------------------------------------------------------------------------------------------------

def test_the_nearest_level_is_the_one_asked_when_the_route_has_it():
    assert reasoning.nearest("high", ["none", "high"]) == "high"


def test_a_level_the_route_lacks_goes_to_the_nearest_and_a_tie_goes_up():
    assert reasoning.nearest("xhigh", ["none", "low", "high"]) == "high"
    assert reasoning.nearest("max", ["none", "low", "medium", "high"]) == "high"
    assert reasoning.nearest("medium", ["none", "low", "high"]) == "high"           # low and high are as far: the higher
    assert reasoning.nearest("minimal", ["none", "high"]) == "none"
    assert reasoning.nearest("xhigh", ["high", "max"]) == "max"                     # as far one way as the other: up


def test_nothing_is_mapped_without_a_list_and_a_route_with_no_levels_gets_none():
    assert reasoning.nearest("xhigh", None) == "xhigh"
    assert reasoning.nearest("xhigh", []) is None
    assert reasoning.nearest(reasoning.INHERIT, ["low"]) == reasoning.INHERIT


def test_every_place_that_takes_a_thinking_level_takes_the_same_levels():
    from serve import agent_sessions
    from tadamoo import session
    assert dag.EFFORT_LEVELS == session.EFFORT_LEVELS == reasoning.LEVELS and agent_sessions.EFFORTS == ("", *reasoning.LEVELS)


# -- ids and the machine's own profile --------------------------------------------------------------------------------------------------------

def test_a_preset_keeps_its_id_when_it_is_saved_again_and_renamed_and_its_version_grows():
    save("Slow", {"effort": "high"})
    first = preset("Slow")
    save("Slow", {"effort": "low"})
    again = preset("Slow")
    assert again["id"] == first["id"] and first["version"] == 1 and again["version"] == 2
    profiles.change({"action": "rename", "kind": "inference", "name": "Slow", "new_name": "Careful"})
    assert preset("Careful")["id"] == first["id"] and "Slow" not in profiles._read()["inference"]


def test_a_preset_saved_before_ids_gets_the_same_id_on_every_read(tmp_path):
    profiles.presets_path().parent.mkdir(parents=True, exist_ok=True)
    profiles.presets_path().write_text(json.dumps({"format": "tadamoo-presets", "version": 1, "presets": {"Old": {"settings": {"effort": "low"}}}}), encoding="utf-8")
    assert preset("Old")["id"] == preset("Old")["id"] and preset("Old")["version"] == 1
    save("Other", {})
    assert preset("Old")["id"] == profiles.preset_id("Old")


def test_the_machine_default_has_a_fixed_id_cannot_be_renamed_and_deleting_it_puts_back_the_programs_values():
    save(profiles.MACHINE_NAME, {"effort": "high", "temperature": "0.4"})
    assert preset(profiles.MACHINE_NAME)["id"] == profiles.MACHINE_ID
    with pytest.raises(ValueError):
        profiles.change({"action": "rename", "kind": "inference", "name": profiles.MACHINE_NAME, "new_name": "Mine"})
    profiles.change({"action": "delete", "kind": "inference", "name": profiles.MACHINE_NAME})
    reset = preset(profiles.MACHINE_NAME)
    assert reset["id"] == profiles.MACHINE_ID and reset["settings"] == {} and reset["version"] == 2


def test_the_listing_carries_the_id_and_the_version():
    save("Slow", {"effort": "high"})
    row = [p for p in profiles.listing()["inference"] if p["name"] == "Slow"][0]
    assert row["id"] == preset("Slow")["id"] and row["version"] == 1


def test_the_summary_does_not_call_the_models_own_thinking_high():
    assert "the model's own" in profiles.inference_summary({}) and "reasoning off" in profiles.inference_summary({"effort": "none"})


# -- complete settings and the settings of a component ------------------------------------------------------------------------------------

def test_a_profile_is_completed_with_the_programs_own_values():
    done = ip.complete({"effort": "high"})
    assert set(done) == set(profiles.INFERENCE_KEYS) and done["effort"] == "high" and done["policy"] == "compact" and done["top_k"] is None


def test_the_settings_of_a_component_are_the_profile_read_now_with_its_differences_on_top():
    save("Slow", {"effort": "high", "temperature": 0.7, "top_k": 40})
    ident = preset("Slow")["id"]
    ref = {"profile": ident, "overrides": {"temperature": 0.2, "top_k": None}}
    out = ip.resolve(ref)
    assert out["settings"]["effort"] == "high" and out["settings"]["temperature"] == 0.2 and out["settings"]["top_k"] is None
    assert out["profile_name"] == "Slow" and out["profile_version"] == 1 and out["missing_profile"] is False
    save("Slow", {"effort": "low", "temperature": 0.7, "top_k": 40})                 # the profile changes: the component follows it, its differences stay
    again = ip.resolve(ref)
    assert again["settings"]["effort"] == "low" and again["settings"]["temperature"] == 0.2 and again["profile_version"] == 2


def test_a_key_missing_from_the_differences_is_taken_from_the_profile_and_a_null_removes_it():
    save("Slow", {"top_k": 40, "seed": 7})
    ident = preset("Slow")["id"]
    assert ip.resolve({"profile": ident, "overrides": {}})["settings"]["top_k"] == 40
    assert ip.resolve({"profile": ident, "overrides": {"top_k": None}})["settings"]["top_k"] is None


def test_a_component_with_no_reference_follows_the_machine_default_and_without_one_the_programs_values():
    assert ip.resolve(None)["settings"] == ip.complete({}) and ip.resolve(None)["profile_id"] is None
    save(profiles.MACHINE_NAME, {"effort": "medium"})
    out = ip.resolve({})
    assert out["settings"]["effort"] == "medium" and out["profile_id"] == profiles.MACHINE_ID and out["missing_profile"] is False


def test_a_profile_that_is_gone_gives_way_to_the_machine_default_and_keeps_the_differences():
    save(profiles.MACHINE_NAME, {"effort": "medium"})
    save("Slow", {"effort": "high"})
    ident = preset("Slow")["id"]
    profiles.change({"action": "delete", "kind": "inference", "name": "Slow"})
    out = ip.resolve({"profile": ident, "overrides": {"seed": 3}})
    assert out["missing_profile"] is True and out["settings"]["effort"] == "medium" and out["settings"]["seed"] == 3 and out["profile_id"] == profiles.MACHINE_ID


def test_the_differences_are_checked_and_an_empty_text_is_refused():
    assert ip.check_overrides({"temperature": 0.3, "top_k": None, "abstract_on": None}) == {"temperature": 0.3, "top_k": None, "abstract_on": None}
    for bad in ({"top_k": ""}, {"nonsense": 1}, {"max_turns": 0}, "x"):
        with pytest.raises(ValueError):
            ip.check_overrides(bad)


def test_the_difference_of_settings_against_a_profile_names_what_changed_and_what_was_emptied():
    base = {"effort": "high", "top_k": 40}
    assert ip.difference({**ip.complete(base), "effort": "low", "top_k": None}, base) == {"effort": "low", "top_k": None}
    assert ip.difference(ip.complete(base), base) == {}


# -- a conversation made with a whole copy of its settings ---------------------------------------------------------------------------------------

def make_old_file(folder, records):
    from pathlib import Path
    target = Path(folder) / "sessions" / "agent_sessions.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps({"schema": "1.0", "sessions": records}), encoding="utf-8")


def old_record(sid, copy, **fields):
    return {"id": sid, "inference": copy, "state": "dormant", "workspace": "x", "mode": "default", "created": 1, "updated": 1, **fields}


def test_a_conversation_with_a_whole_copy_follows_the_machine_default_and_keeps_only_what_differs(tmp_path):
    from serve.agent_sessions import SessionManager
    save(profiles.MACHINE_NAME, {"effort": "high", "temperature": "0.7", "top_k": 40, "policy": "compact", "threshold": "80"})
    make_old_file(tmp_path / "j", [
        old_record("same", {"effort": "high", "temperature": "0.7", "top_k": "40", "policy": "compact", "threshold": "80"}, effort="high"),
        old_record("less", {"effort": "low", "temperature": "0.3", "policy": "compact", "threshold": "80"}, effort="low", temperature=0.3),
    ])
    mgr = SessionManager(tmp_path / "j", "http://127.0.0.1:1", command=None)
    try:
        same, less = mgr.get("same"), mgr.get("less")
        assert same["inference_ref"] == {"profile": profiles.MACHINE_ID, "overrides": {}}                        # equal to the default: nothing of its own
        assert less["inference_ref"]["overrides"] == {"effort": "low", "temperature": 0.3, "top_k": None}        # top_k was not in its copy: it stays without one
        assert less["effort"] == "low" and less["temperature"] == 0.3 and "top_k" not in less["sampling"] and "top_k" not in less["inference"]
        assert same["sampling"] == {"top_k": 40} and same["temperature"] == 0.7
    finally:
        mgr.shutdown()


def test_a_saved_profile_reaches_a_conversation_that_follows_it_and_not_the_one_that_has_its_own_value(tmp_path):
    from serve.agent_sessions import SessionManager
    save(profiles.MACHINE_NAME, {"effort": "low"})
    mgr = SessionManager(tmp_path / "j", "http://127.0.0.1:1", command=None)
    try:
        follows = mgr.create(str(tmp_path))
        own = mgr.create(str(tmp_path), inference_settings={"effort": "none"})
        sent = []
        mgr._tell_if_running = lambda s, cmd: sent.append((s, cmd)) or True
        save(profiles.MACHINE_NAME, {"effort": "high", "temperature": 0.5})
        assert mgr.profile_changed(profiles.MACHINE_ID) == 2
        assert mgr.get(follows["id"])["effort"] == "high" and mgr.get(own["id"])["effort"] == "none"
        assert mgr.get(own["id"])["temperature"] == 0.5 and (follows["id"], {"cmd": "effort", "level": "high"}) in sent
        assert not any(cmd.get("cmd") == "effort" and s == own["id"] for s, cmd in sent)
    finally:
        mgr.shutdown()


def test_emptying_a_value_the_profile_gives_is_kept_as_no_value_and_a_value_equal_to_the_profile_is_not_kept(tmp_path):
    from serve.agent_sessions import SessionManager
    save(profiles.MACHINE_NAME, {"top_k": 40, "temperature": 0.7})
    mgr = SessionManager(tmp_path / "j", "http://127.0.0.1:1", command=None)
    try:
        sid = mgr.create(str(tmp_path))["id"]
        out = mgr.set_inference(sid, {"temperature": "0.7"})                                 # top_k left out of the panel: emptied
        assert out["inference_ref"]["overrides"] == {"top_k": None} and "top_k" not in out["sampling"]
        out = mgr.set_inference(sid, {"temperature": "0.7", "top_k": "40"})
        assert out["inference_ref"]["overrides"] == {} and out["sampling"] == {"top_k": 40}
    finally:
        mgr.shutdown()


def test_a_command_a_conversation_runs_reads_the_whole_profile_of_that_conversation_again(tmp_path):
    from serve.agent_sessions import SessionManager
    save(profiles.MACHINE_NAME, {"effort": "low", "top_k": 20})
    mgr = SessionManager(tmp_path / "j", "http://127.0.0.1:1", command=None)
    try:
        sid = mgr.create(str(tmp_path), inference_ref={"profile": profiles.MACHINE_ID, "overrides": {"temperature": 0.2}})["id"]
        first = mgr.inference_now(sid)
        assert first["settings"]["effort"] == "low" and first["settings"]["top_k"] == 20 and first["settings"]["temperature"] == 0.2 and first["profile_name"] == profiles.MACHINE_NAME
        save(profiles.MACHINE_NAME, {"effort": "high"})                                         # the profile changes while the command runs
        again = mgr.inference_now(sid)
        assert again["settings"]["effort"] == "high" and again["settings"]["top_k"] is None and again["settings"]["temperature"] == 0.2 and again["profile_version"] == 2
    finally:
        mgr.shutdown()


# -- an archive has a profile for making it and one for using it ---------------------------------------------------------------------------------

def test_an_archive_keeps_the_profile_to_make_it_and_the_one_to_use_it_and_the_enrichment_asks_with_the_first(tmp_path):
    from serve.rag_api import RagApi
    from tadamoo.rag import RagError, RagStore, project_key
    save("Strong", {"effort": "xhigh", "temperature": 0.1})
    strong = preset("Strong")["id"]
    store = RagStore(tmp_path / "rag")
    aid = store.create("Brevetti", project=project_key("p-prof"))["id"]
    store.add_bytes(aid, "doc.md", b"# Title\n\nThe adeno-associated vector carries the genes and is delivered by injection into the eye of the animal.\n")
    meta = store.update(aid, {"inference_build": {"profile": strong, "overrides": {"top_k": 7}}, "inference_use": {"profile": profiles.MACHINE_ID, "overrides": {}}})
    assert meta["inference_build"]["profile"] == strong and meta["inference_use"]["overrides"] == {}
    for bad in ({"inference_build": "x"}, {"inference_use": {"profile": "a", "extra": 1}}):
        with pytest.raises(RagError):
            store.update(aid, bad)
    store.update(aid, {"inference_use": None})
    seen = []

    class Model:
        def stays_local(self):
            return True

        def side_context(self):
            return 0

        def chat_completion(self, messages, **kw):
            seen.append(kw)
            raise ConnectionError("stop here")
    api = RagApi(store, describer=lambda: Model())
    try:
        job = api.enrich(aid, {})["job"]
    except Exception:
        job = None
    import time
    time.sleep(1.0)
    assert seen and seen[0]["extra"]["reasoning_effort"] == "xhigh" and seen[0]["extra"]["top_k"] == 7 and seen[0]["temperature"] == 0.1


# -- the one API the screens use -----------------------------------------------------------------------------------------------------------------

def test_the_component_api_gives_the_settings_with_where_each_comes_from_and_takes_a_change_in_either_form(tmp_path):
    from serve.agent_sessions import SessionManager
    from serve.inference_api import InferenceApi, InferenceError
    save(profiles.MACHINE_NAME, {"effort": "low", "temperature": 0.7, "top_k": 40})
    save("Strong", {"effort": "xhigh", "temperature": 0.2})
    strong = preset("Strong")["id"]
    mgr = SessionManager(tmp_path / "j", "http://127.0.0.1:1", command=None)
    try:
        sid = mgr.create(str(tmp_path))["id"]
        api = InferenceApi(lambda: mgr, lambda: None, lambda: None, lambda: None)
        got = api.get("session", sid)
        assert got["profile"]["name"] == profiles.MACHINE_NAME and got["overrides"] == {} and {f["key"]: f["from"] for f in got["fields"]}["temperature"] == "profile"
        changed = api.put("session", sid, {"set": {"temperature": 0.1}, "clear": ["top_k"]})
        origin = {f["key"]: f["from"] for f in changed["fields"]}
        assert origin["temperature"] == "override" and origin["top_k"] == "cleared" and changed["overrides"] == {"temperature": 0.1, "top_k": None}
        assert mgr.get(sid)["temperature"] == 0.1 and "top_k" not in mgr.get(sid)["sampling"]
        back = api.put("session", sid, {"reset": ["temperature"]})
        assert back["overrides"] == {"top_k": None} and mgr.get(sid)["temperature"] == 0.7
        moved = api.put("session", sid, {"profile": strong})                                  # another profile: the differences stay
        assert moved["profile"]["name"] == "Strong" and moved["overrides"] == {"top_k": None} and moved["effort"]["saved"] == "xhigh"
        whole = api.put("session", sid, {"settings": {"effort": "high", "temperature": "0.2", "policy": "compact", "threshold": "80", "max_turns": "-1"}})
        assert whole["overrides"] == {"effort": "high"} and whole["effort"]["saved"] == "high"
        with pytest.raises(InferenceError):
            api.put("session", sid, {"profile": "nope"})
        with pytest.raises(InferenceError):
            api.put("session", sid, {"set": {"top_k": "many"}})
        assert api.listing()["machine"] == profiles.MACHINE_ID and {p["name"] for p in api.listing()["profiles"]} == {profiles.MACHINE_NAME, "Strong"}
    finally:
        mgr.shutdown()
