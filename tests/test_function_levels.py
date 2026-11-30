"""The thinking level of each function: a setting of the profile, overridden by the component that asks."""
import json

import pytest

from tadamoo import function_levels as fl


@pytest.fixture(autouse=True)
def clean():
    original = fl.machine
    fl.configure(None)
    fl.machine = None
    yield
    fl.configure(None)
    fl.machine = original


def test_every_function_has_a_level_and_the_authors_think_at_the_highest_one():
    assert fl.level("memory_rank") == "none" and fl.level("compaction") == "none"
    assert fl.level("skill_author") == "max" and fl.level("mod_author") == "max"
    assert fl.extra("router") == {"reasoning_effort": "none"}
    with pytest.raises(KeyError):
        fl.level("nothing")


def test_a_function_with_no_value_is_left_to_the_provider_and_sends_nothing():
    fl.configure({"router": None, "skill_author": "high"})
    assert fl.level("router") == "inherit" and fl.extra("router") == {} and fl.extra("skill_author") == {"reasoning_effort": "high"}
    assert fl.level("compaction") == "none"                                      # not named: its own


def test_a_wrong_level_is_refused_when_kept_and_ignored_when_applied():
    with pytest.raises(ValueError):
        fl.check("tall")
    fl.configure({"router": "tall", "judge": "low"})
    assert fl.level("router") == "none" and fl.level("judge") == "low"


def test_a_job_with_no_conversation_reads_the_machine_default():
    fl.machine = lambda: {"fx_judge": "medium", "fx_router": None}
    assert fl.level("judge") == "medium" and fl.level("router") == "inherit" and fl.level("compaction") == "none"


def test_the_levels_come_out_of_a_component_s_settings():
    got = fl.levels_in({"fx_judge": "high", "fx_router": None})
    assert got["judge"] == "high" and got["router"] is None and got["compaction"] == "none"


def test_the_profile_keeps_the_levels_with_the_other_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("TADAMOO_DATA", str(tmp_path))
    import importlib
    from serve import inference, inference_profiles as ip
    importlib.reload(ip)
    assert ip.resolve({})["settings"]["fx_router"] == "none" and ip.resolve({})["settings"]["fx_skill_author"] == "max"
    ref = {"profile": "machine-default", "overrides": {"fx_router": "low", "fx_judge": None}}
    got = ip.resolve(ref)["settings"]
    assert got["fx_router"] == "low" and got["fx_judge"] is None and got["fx_compaction"] == "none"
    assert fl.levels_in(got)["judge"] is None
    assert inference.normalize({"fx_router": "high"})["fx_router"] == "high"
    with pytest.raises(ValueError):
        inference.normalize({"fx_router": "tall"})
    ip.check_overrides({"fx_router": None})
    assert ip.reference(inference.normalize({"fx_router": "low"}))["overrides"]["fx_router"] == "low"
    assert fl.machine is not None and fl.level("judge") == "none"


def test_the_process_hears_the_levels_in_a_settings_command():
    from tadamoo.session import _valid_settings
    assert _valid_settings({"cmd": "settings", "function_levels": {"router": "low", "judge": None}})
    assert not _valid_settings({"cmd": "settings", "function_levels": {"router": 3}})
    assert not _valid_settings({"cmd": "settings", "function_levels": []})
    json.dumps(fl.levels_in({}))
