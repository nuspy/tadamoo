"""The check of a `recognize` task (night N2): python recognize_check.py SPEC.json, run in the workspace where the model wrote answer.txt.

The spec is {"kind": "fields", "gold": {name: text}} (answer.txt is a JSON object that holds every gold field exactly, after trimming and ignoring case; a missing field fails) or
{"kind": "label", "gold": "x"} (answer.txt, trimmed, is that label). Exit 0 when right, 1 with what differs."""
import json
import sys
from pathlib import Path


def norm(v):
    return " ".join(str(v).strip().strip("\"'.").casefold().split())


def judge(spec, text):
    if spec["kind"] == "label":
        return [] if norm(text) == norm(spec["gold"]) else [f"label {text.strip()!r}, wanted {spec['gold']!r}"]
    try:
        data = json.loads(text)
    except ValueError:
        return ["answer.txt is not JSON"]
    if not isinstance(data, dict):
        return ["answer.txt is not a JSON object"]
    return [f"{k}: {data.get(k)!r}, wanted {v!r}" for k, v in spec["gold"].items() if norm(data.get(k, "")) != norm(v)]


def main(argv):
    spec = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
    try:
        text = Path("answer.txt").read_text(encoding="utf-8")
    except OSError as e:
        print(f"answer.txt: {e}")
        return 1
    bad = judge(spec, text)
    print("\n".join(bad) or "right")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
