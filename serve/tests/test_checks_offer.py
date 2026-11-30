"""The one-time offer of a folder's own checks: when it is still due, what the person's answer saves, and that it is never asked twice."""
import json
import sys
from pathlib import Path

import pytest

from serve.agent_sessions import SessionManager
from serve.coding_prefs import CodingPrefs
from serve.tests.test_agent_sessions import STUB, kinds, until

PYTEST_CMD = "python -m pytest -x -q"


@pytest.fixture(autouse=True)
def own_data_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("TADAMOO_DATA", str(tmp_path / "data"))


@pytest.fixture
def folder(tmp_path):
    root = tmp_path / "proj"
    (root / "tests").mkdir(parents=True)
    (root / "pyproject.toml").write_text("[tool.pytest.ini_options]\ntestpaths = ['tests']\n[tool.ruff]\nline-length = 100\n", encoding="utf-8")
    (root / "tests" / "test_x.py").write_text("def test_x():\n    assert True\n", encoding="utf-8")
    return root


def prefs(tmp_path):
    return CodingPrefs(tmp_path / "coding.json")


def test_the_offer_is_due_once_for_a_folder_with_detected_checks(tmp_path, folder):
    p = prefs(tmp_path)
    assert p.offer_pending(folder) and "--offer-checks" in p.flags(folder)
    p.mark_offered(folder)
    assert not p.offer_pending(folder) and "--offer-checks" not in p.flags(folder)


def test_no_offer_for_an_empty_folder_a_folder_with_no_checks_or_one_already_set_up(tmp_path, folder):
    p = prefs(tmp_path)
    empty = tmp_path / "empty"
    empty.mkdir()
    plain = tmp_path / "plain"
    plain.mkdir()
    (plain / "notes.txt").write_text("x", encoding="utf-8")
    assert not p.offer_pending(empty) and not p.offer_pending(plain)
    p.accept(folder, own="make check")
    assert not p.offer_pending(folder)                                              # the person typed their own
    other = tmp_path / "other"
    (other / "tests").mkdir(parents=True)
    (other / "pyproject.toml").write_text("[tool.pytest.ini_options]\n", encoding="utf-8")
    p.accept(other, accepted=[{"command": PYTEST_CMD, "gate": True}])
    assert not p.offer_pending(other)


@pytest.fixture
def mgr(tmp_path):
    made = SessionManager(tmp_path / "j", "http://127.0.0.1:1", command=lambda sid, rec, history: [sys.executable, STUB, "--session-id", sid, "--history-dir", str(history), "--die-times", "0"],
                          tick_s=0.1, coding=CodingPrefs(tmp_path / "coding.json"))
    yield made
    made.shutdown()


def test_the_rows_that_name_the_checks_mark_the_folder_and_are_kept_for_the_conversation(tmp_path, folder, mgr):
    sid = mgr.create(str(folder))["id"]
    assert mgr.coding.offer_pending(folder)
    mgr.send(sid, "offer")
    until(lambda: mgr.get(sid).get("suggestions"))
    rows = mgr.get(sid)["suggestions"]
    assert rows[0]["kind"] == "next" and "pytest" in rows[0]["prompt"] and not mgr.get(sid).get("question") and not mgr.get(sid).get("ask")
    assert not mgr.coding.offer_pending(folder)                                      # named once: not again, whatever comes next
    until(lambda: kinds(mgr, sid).count("done") == 1)
