"""The check of a `decompose` task: python decompose_check.py SPEC.json, run in the workspace where the model wrote plan.json. Exit 0 when the plan is right, 1 with the reasons printed.

Right means: valid JSON of the shape {"steps": [{"id", "title", "depends_on": [...]}]}; every real task has exactly one step (found by its own keyword in the title); every dependency the
request imposes is in the plan (the later step waits, directly or through others, for the earlier one); no step waits for a step that does not exist and there is no cycle; none of the
tasks the request says must not be planned appears; and the plan is not longer than the real tasks plus three."""
import json
import sys
from pathlib import Path


def judge(plan, spec):
    problems = []
    steps = plan.get("steps") if isinstance(plan, dict) else None
    if not isinstance(steps, list) or not steps or not all(isinstance(s, dict) and isinstance(s.get("id"), str) and isinstance(s.get("title"), str) for s in steps):
        return ["plan.json is not {\"steps\": [{\"id\", \"title\", \"depends_on\"}]}"]
    ids = [s["id"] for s in steps]
    if len(set(ids)) != len(ids):
        problems.append("two steps share an id")
    waits = {s["id"]: [d for d in (s.get("depends_on") or []) if isinstance(d, str)] for s in steps}
    for sid, ds in waits.items():
        for d in ds:
            if d not in waits:
                problems.append(f"{sid} waits for {d}, which does not exist")
    where = {}
    for i, key in enumerate(spec["keys"]):
        hit = [s["id"] for s in steps if key.lower() in s["title"].lower()]
        if len(hit) != 1:
            problems.append(f"the task '{key}' is in {len(hit)} steps, not one")
        else:
            where[i] = hit[0]

    def closure(start, seen=None):
        seen = set() if seen is None else seen
        for d in waits.get(start, []):
            if d in waits and d not in seen:
                seen.add(d)
                closure(d, seen)
        return seen
    for sid in waits:
        if sid in closure(sid):
            problems.append(f"{sid} waits, through others, for itself (a cycle)")
            break
    for a, b in spec["before"]:
        if a in where and b in where and where[a] not in closure(where[b]):
            problems.append(f"step {where[b]} ({spec['keys'][b]}) does not wait for {where[a]} ({spec['keys'][a]}) as the request says")
    text = " ".join(s["title"].lower() for s in steps)
    for key in spec["absent"]:
        if key.lower() in text:
            problems.append(f"'{key}' is planned although the request says not to")
    if len(steps) > spec["max_steps"]:
        problems.append(f"{len(steps)} steps for {len(spec['keys'])} tasks")
    return problems


def main(argv):
    spec = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
    try:
        plan = json.loads(Path("plan.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        print(f"plan.json: {e}")
        return 1
    problems = judge(plan, spec)
    print("\n".join(problems) or "plan right")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
