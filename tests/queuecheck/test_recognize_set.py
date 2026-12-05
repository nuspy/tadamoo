"""The `recognize` task set (night N2): 300 tasks, each with a gold answer, and a check that accepts the gold answer and refuses a wrong one."""
import json
import subprocess
import sys

import pytest

from queuecheck.harness import ROOT, work_dir
from tadamoo.eval.tasks import load_task_set

FIX = ROOT / "tadamoo" / "eval" / "fixtures"
meta, TASKS = load_task_set("recognize")


def test_the_set_has_300_tasks_of_three_kinds_in_two_languages():
    assert len(TASKS) == 300 and {t.category for t in TASKS} == {"recognize-entities", "recognize-intent", "recognize-language"}
    assert {t.id[-2:] for t in TASKS} == {"en", "it"}


@pytest.mark.parametrize("task", TASKS[::7], ids=[t.id for t in TASKS[::7]])
def test_the_check_accepts_the_gold_answer_and_refuses_another(task):
    spec = json.loads((FIX / "recognize" / f"{task.id}.json").read_text(encoding="utf-8"))
    tmp = work_dir("recognize")
    gold = json.dumps(spec["gold"]) if spec["kind"] == "fields" else spec["gold"]
    wrong = json.dumps({k: "x" for k in spec["gold"]}) if spec["kind"] == "fields" else "nothing"

    def run(text):
        (tmp / "answer.txt").write_text(text, encoding="utf-8")
        return subprocess.run([sys.executable, str(FIX / "recognize_check.py"), str(FIX / "recognize" / f"{task.id}.json")], cwd=str(tmp), capture_output=True, text=True, timeout=30).returncode
    assert run(gold) == 0 and run(wrong) == 1
