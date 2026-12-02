"""E14 (Code Mode off or on) against a scripted model: the arms give the model run_script or not, a trial is scored by its own check, the seeded notes and
past conversations are there, and the checks of the fixture tell a right answer from a wrong one."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from tadamoo.eval import cases
from tadamoo.eval.cases import e14_code_mode as e14
from tadamoo.eval.cases.core import Context
from tadamoo.eval.cases.fixtures import code_mode_tasks as fx
from test_cases_runs import Fake, say


@pytest.fixture(autouse=True)
def _no_clock(monkeypatch):
    monkeypatch.setattr("tadamoo.stack.local_now", None)
    monkeypatch.setattr("tadamoo.stack.capstate.read", lambda agent, **kw: {})


def test_the_arms_give_run_script_only_to_b_and_a_right_answer_passes():
    seen = {}

    def model(messages, tools, kw):
        seen.setdefault("tools", []).append({t["function"]["name"] for t in tools or []})
        return say("Nel file VERSION c'è 3.3.1.")

    task = fx.by_id("c4_version")
    for arm in e14.ARMS[:2]:
        fake = Fake(model)
        trial = e14.run_trial(arm, task, 1, Context(client=fake, plumbing=True))
        assert not trial.invalid and trial.success, trial.error
        assert trial.metrics["model_calls"] == 1 and trial.metrics["cls"] == 4 and trial.metrics["asks"] == 0
    assert "run_script" not in seen["tools"][0] and "run_script" in seen["tools"][1]


def test_a_wrong_answer_fails_with_the_reason_and_the_memories_are_seeded(tmp_path):
    trial = e14.run_trial(e14.ARMS[0], fx.by_id("c4_version"), 1, Context(client=Fake(lambda m, t, k: say("2.0")), plumbing=True))
    assert not trial.success and "3.3.1" in trial.notes[0]
    past = e14.seed(tmp_path)
    from tadamoo.memory import MemoryStore
    store = MemoryStore(tmp_path / "memory.db")
    assert store.count() == len(fx.NOTES) and any("7242" in r["content"] for r in store.search("porta monitor"))
    store.close()
    assert past.is_file() and past.stat().st_size > 0


@pytest.mark.parametrize("task_id, good, bad", [
    ("c1_pipe", "Il canale è \\\\.\\pipe\\tadamoo-supervisor, scritto in tadamoo/elevated.py", "Il canale è tadamoo-pipe"),
    ("c2_keys", "pm.title, sub.v.calls, cx.sub.imported, tab.channels", "pm.title, sub.v.calls, vbs.common, tab.channels"),
    ("c2_long", "01_inventario_impostazioni_a.md, 01_inventario_impostazioni_b.md, 02_inventario_altre_schede.md, 04_differenze_reali.md, 05_proposta_albero.md, 09e_voce.md",
     "01_inventario_impostazioni_a.md, 05_proposta_albero.md, 09e_voce.md, 09_checklist.md"),
    ("c2_tests", "test_supervisor.py: 3; test_code_mode.py: 11; test_llm_usage.py: 11; test_restart.py: 6", "test_supervisor.py: 2; test_code_mode.py: 11; test_llm_usage.py: 11; test_restart.py: 6"),
    ("c3_ports", "Mai la 8080; il monitor usa la 7242.", "Mai la 8080."),
    ("c3_japan", "Kyoto e Tokyo, hotel a Shinjuku, budget 3000 euro", "Kyoto e Tokyo"),
])
def test_the_checks_tell_a_right_answer_from_a_wrong_one(task_id, good, bad, tmp_path):
    check = fx.by_id(task_id)["check"]
    assert check(good, tmp_path)[0] and not check(bad, tmp_path)[0]


def test_the_edit_checks_read_the_folder(tmp_path):
    from tadamoo.eval.cases.agentrun import write_files
    ws = write_files(tmp_path / "ws", fx.SMALL)
    assert not fx.by_id("c4_rename")["check"]("", ws)[0] and not fx.by_id("c4_fix")["check"]("", ws)[0]
    (ws / "util.py").write_text("def somma(a, b):\n    return a + b\n", encoding="utf-8")
    (ws / "main.py").write_text("from util import somma\n\nprint(somma(2, 3))\n", encoding="utf-8")
    (ws / "calc.py").write_text("def mul(a, b):\n    return a * b\n", encoding="utf-8")
    assert fx.by_id("c4_rename")["check"]("", ws)[0] and fx.by_id("c4_fix")["check"]("", ws)[0]


def test_e14_is_registered_runs_without_a_gpu_and_has_twenty_tasks_in_four_classes():
    exp = cases.load("e14")
    assert exp.gpu is False and exp.default_k == 3 and len(exp.tasks()) == 20
    assert sorted({t["cls"] for t in exp.tasks()}) == [1, 2, 3, 4] and all(sum(t["cls"] == c for t in exp.tasks()) == 5 for c in (1, 2, 3, 4))
    assert [a.name for a in exp.arms] == ["A", "B", "A~aa"] and exp.rule.primary == "spent_tokens"
