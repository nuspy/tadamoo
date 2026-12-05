"""The `decompose` task set (night N1): it loads, its sizes are the ones the queue asked for, and its check is right: a correct plan passes, and a plan that misses a task, drops an imposed order,
plans what must not be planned, has a cycle or is padded does not. No model."""
import json
import subprocess
import sys

import pytest

from queuecheck.harness import ROOT, work_dir
from tadamoo.eval.tasks import load_task_set

FIX = ROOT / "tadamoo" / "eval" / "fixtures"
meta, TASKS = load_task_set("decompose")
SPECS = {t.id: json.loads((FIX / "decompose" / f"{t.id}.json").read_text(encoding="utf-8")) for t in TASKS}


def plan_for(spec, **flaws):
    keys, before = spec["keys"], spec["before"]
    steps = [{"id": f"s{i + 1}", "title": f"do {k}", "depends_on": [f"s{a + 1}" for a, b in before if b == i]} for i, k in enumerate(keys)]
    if flaws.get("miss"):
        steps.pop()
    if flaws.get("unordered"):
        for s in steps:
            s["depends_on"] = []
    if flaws.get("extra"):
        steps.append({"id": "sx", "title": f"do {spec['absent'][0]}", "depends_on": []})
    if flaws.get("pad"):
        steps += [{"id": f"p{i}", "title": "something else", "depends_on": []} for i in range(5)]
    if flaws.get("cycle"):
        steps[0]["depends_on"] = [steps[-1]["id"]]
        steps[-1]["depends_on"] = [steps[0]["id"]]
    return {"steps": steps}


def run_check(task_id, plan, tmp):
    (tmp / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
    return subprocess.run([sys.executable, str(FIX / "decompose_check.py"), str(FIX / "decompose" / f"{task_id}.json")], cwd=str(tmp), capture_output=True, text=True, timeout=30)


def test_the_set_is_what_the_queue_asked_for():
    assert len(TASKS) == 30
    words = [len(t.prompt.split()) for t in TASKS]
    assert min(words) >= 300 and max(words) <= 800
    assert {5, 12} <= {len(s["keys"]) for s in SPECS.values()} or (min(len(s["keys"]) for s in SPECS.values()) >= 5 and max(len(s["keys"]) for s in SPECS.values()) <= 12)
    assert any(s["before"] for s in SPECS.values()) and all(s["absent"] for s in SPECS.values())
    assert {t.id.rsplit("_", 1)[1] for t in TASKS} == {"en", "it"}


@pytest.mark.parametrize("task", TASKS, ids=[t.id for t in TASKS])
def test_the_check_accepts_the_right_plan_and_refuses_the_flawed_ones(task):
    spec, tmp = SPECS[task.id], work_dir("decompose")
    assert run_check(task.id, plan_for(spec), tmp).returncode == 0
    for flaw in ("miss", "extra", "pad", "cycle") + (("unordered",) if spec["before"] else ()):
        assert run_check(task.id, plan_for(spec, **{flaw: True}), tmp).returncode == 1, flaw
    assert run_check(task.id, {"nope": 1}, tmp).returncode == 1
