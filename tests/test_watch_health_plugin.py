"""The watch-health plugin (skills/plugins/watch-health): it imports like any plugin, offers its four tools from plugin.json, and answers from the files the server keeps
(serve/health_store.py) with the age of each value."""
import sys
import time
from pathlib import Path

import pytest

from serve import health_store as hs
from tadamoo import plugin
from tadamoo.importer import Importer, Spaces
from tadamoo.planner import PlanStore
from tadamoo.tools.registry import ToolRegistry

FOLDER = Path(__file__).resolve().parent.parent / "skills" / "plugins" / "watch-health"


@pytest.fixture
def world(tmp_path):
    hs.forget()
    spaces = Spaces.from_data(tmp_path / "data")
    Importer(spaces, PlanStore(spaces.plans_dir)).import_("plugin", FOLDER)
    registry = ToolRegistry()
    done = plugin.register_tools(registry, spaces.cap_dir, plugin.Host(data_dir=tmp_path / "data"))
    yield registry, done, tmp_path / "data"
    for name in [n for n in sys.modules if n.split(".")[0] == "watch_health"]:
        del sys.modules[name]
    plugin._LOADED.clear()
    sys.path[:] = [p for p in sys.path if "watch-health" not in p]
    hs.forget()


def send(data, kind, rows, source="watch"):
    now = int(time.time() * 1000)
    records = [{"kind": kind, "at": now - ago_s * 1000, "data": d} for ago_s, d in rows]
    assert hs.ingest(data, {"source": source, "records": records})["rejected"] == []


def test_the_plugin_offers_its_four_tools_and_loads_nothing_until_one_is_called(world):
    registry, done, _ = world
    assert sorted(done) == ["health_now", "health_overview", "health_recent", "health_stats"]
    assert "watch_health" not in sys.modules
    assert registry.get("health_recent").parameters["required"] == ["kind"]


def test_with_nothing_sent_the_answers_say_so_instead_of_inventing(world):
    registry, _, _ = world
    assert registry.get("health_overview").handler()["kinds"] == {}
    assert registry.get("health_now").handler()["latest"] == {}
    assert registry.get("health_recent").handler(kind="vitals")["count"] == 0
    assert registry.get("health_stats").handler(kind="vitals", field="hr")["count"] == 0


def test_now_gives_the_newest_record_of_each_kind_with_its_age(world):
    registry, _, data = world
    send(data, "vitals", [(600, {"hr": 70}), (30, {"hr": 62, "steps": 4100})])
    send(data, "ecg_report", [(7200, {"rhythm": "sinus", "confidence": 0.9})], source="watch_ecg")
    latest = registry.get("health_now").handler()["latest"]
    assert latest["vitals"]["data"] == {"hr": 62, "steps": 4100} and latest["vitals"]["age"].endswith(" s")
    assert latest["ecg_report"]["age"] == "2 h" and latest["ecg_report"]["source"] == "watch_ecg"
    over = registry.get("health_overview").handler()["kinds"]
    assert over["vitals"]["records"] == 2 and over["ecg_report"]["last_age"] == "2 h"


def test_recent_returns_the_period_oldest_first_and_at_most_the_limit(world):
    registry, _, data = world
    send(data, "vitals", [(3 * 3600, {"hr": 80}), (3000, {"hr": 61}), (2000, {"hr": 62}), (1000, {"hr": 63})])
    out = registry.get("health_recent").handler(kind="vitals", hours=1)
    assert [r["data"]["hr"] for r in out["records"]] == [61, 62, 63]
    assert [r["data"]["hr"] for r in registry.get("health_recent").handler(kind="vitals", hours=24, limit=2)["records"]] == [62, 63]


def test_stats_are_over_the_numbers_of_the_field_in_the_period(world):
    registry, _, data = world
    send(data, "vitals", [(5000, {"hr": 60}), (4000, {"hr": 90}), (3000, {"hr": 75}), (2000, {"steps": 10}), (1000, {"hr": "x"})])
    out = registry.get("health_stats").handler(kind="vitals", field="hr", hours=2)
    assert (out["count"], out["min"], out["max"], out["mean"], out["median"]) == (3, 60.0, 90.0, 75.0, 75.0)


def test_a_kind_that_is_not_a_plain_name_is_refused_and_no_path_is_built_from_it(world):
    registry, _, _ = world
    for bad in ("../secret", "Vitals", "a/b", ""):
        with pytest.raises(ValueError):
            registry.get("health_recent").handler(kind=bad)
