"""The `constraints` task set (night N3): 500 prompts in two languages, each constraint stated in its prompt, never two that clash, and a check that tells a text that respects a constraint from one that does not."""
import json

import pytest

from queuecheck.harness import ROOT
from tadamoo.eval.fixtures import constraints_check as cc
from tadamoo.eval.fixtures.constraints_make import CLASH
from tadamoo.eval.tasks import load_task_set

FIX = ROOT / "tadamoo" / "eval" / "fixtures"
meta, TASKS = load_task_set("constraints")


def test_the_set_has_500_prompts_in_both_languages_with_their_constraints_stated():
    assert len(TASKS) == 500 and {t.id[-2:] for t in TASKS} == {"en", "it"}
    kinds = set()
    for t in TASKS:
        spec = json.loads((FIX / "constraints" / f"{t.id}.json").read_text(encoding="utf-8"))
        names = [c["kind"] for c in spec]
        kinds.update(names)
        assert 1 <= len(names) <= 3 and len(set(names)) == len(names) and "answer.txt" in t.prompt
        assert not any({a, b} in CLASH for a in names for b in names if a != b), t.id
    assert len(kinds) >= 14


CASES = [
    ({"kind": "words_min", "n": 5}, "one two three four five six", "one two"),
    ({"kind": "words_max", "n": 3}, "one two", "one two three four"),
    ({"kind": "sentences_min", "n": 2}, "Uno. Due.", "Uno solo."),
    ({"kind": "paragraphs", "n": 2}, "a\n\nb", "a\nb"),
    ({"kind": "bullets", "n": 2}, "- a\n- b", "- a\ntext\n- b\n- c"),
    ({"kind": "forbid", "word": "very"}, "so good", "very good"),
    ({"kind": "require", "word": "river", "times": 2}, "River and river", "river once"),
    ({"kind": "lowercase"}, "all low", "Not low"),
    ({"kind": "uppercase"}, "ALL UP", "Not UP"),
    ({"kind": "no_commas"}, "no commas here", "a, b"),
    ({"kind": "ends_with", "text": "That is all."}, "Text. That is all.", "That is all. More"),
    ({"kind": "starts_with", "text": "Well,"}, "Well, yes", "Yes, well"),
    ({"kind": "quoted"}, '"in quotes"', "not quoted"),
    ({"kind": "title"}, "<<A title>>\ntext", "no title"),
    ({"kind": "json_keys", "keys": ["title", "summary"]}, '{"title": 1, "summary": 2}', "not json"),
]


@pytest.mark.parametrize("constraint,good,bad", CASES, ids=[c[0]["kind"] for c in CASES])
def test_a_constraint_is_told_from_its_breach(constraint, good, bad):
    assert cc.holds(constraint, good) and not cc.holds(constraint, bad)
