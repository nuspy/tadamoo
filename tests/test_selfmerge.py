"""Joining the files in conflict: git's marks are read into places, a model joins each one and says whether it is sure, and the text of the file
comes from its joins and, for the places it was not sure of, from the person's choices."""
import json

import pytest

from tadamoo import selfmerge

MARKED = '''def hello():
<<<<<<< HEAD
    return "hello"
||||||| 1234abc
    return "hi"
=======
    return "good morning"
>>>>>>> origin/master


LIMIT = 3
<<<<<<< HEAD
NAMES = ["a", "b", "c"]
||||||| 1234abc
NAMES = ["a", "b"]
=======
NAMES = ["a", "b", "z"]
>>>>>>> origin/master
'''
CONFLICT = {"path": "tadamoo/hello.py", "base": "", "chain": "x", "master": "y", "marked": MARKED, "purpose": "self: hello_whole: Says the whole word."}


class Model:
    def __init__(self, places):
        self.places, self.sent = places, None

    def chat_completion(self, messages, tools=None, **kw):
        self.sent = messages
        made = [{"id": "c0", "type": "function", "function": {"name": "join", "arguments": json.dumps({"places": self.places})}}] if self.places is not None else []
        return {"choices": [{"message": {"role": "assistant", "content": None, "tool_calls": made}}]}


def test_the_marks_of_git_are_read_into_places_with_the_text_before_both_changes():
    parts = selfmerge.split(MARKED)
    assert [type(p).__name__ for p in parts] == ["str", "dict", "str", "dict"] and parts[0] == "def hello():\n"
    assert parts[1] == {"chain": '    return "hello"\n', "base": '    return "hi"\n', "master": '    return "good morning"\n'} and parts[2] == "\n\nLIMIT = 3\n"
    assert selfmerge.split("no marks\n") == ["no marks\n"] and selfmerge.split(MARKED.replace("\n", "\r\n")) == parts
    with pytest.raises(ValueError):
        selfmerge.split("<<<<<<< HEAD\na\n=======\nb\n")


def test_a_model_joins_each_place_and_the_ones_it_is_not_sure_of_wait_for_the_person():
    model = Model([{"n": 1, "text": '    return "hello, good morning"', "sure": False, "why": "both change the same word", "question": "Which greeting should hello() give?"},
                   {"n": 2, "text": 'NAMES = ["a", "b", "c", "z"]\n', "sure": True, "why": "each side adds one name"}])
    joined = selfmerge.join_file(CONFLICT, model, "it")
    assert joined["whole"] is False and selfmerge.open_places(joined) == [1]
    assert joined["places"][0]["text"] == '    return "hello, good morning"\n' and joined["places"][0]["question"] == "Which greeting should hello() give?"      # the line end the place had
    asked = json.loads(model.sent[1]["content"].split("The places:\n", 1)[1].split("\n\nThe person reads", 1)[0])
    assert asked[0]["before"] == "def hello():\n" and asked[0]["after"] == "\n\nLIMIT = 3\n" and asked[1]["chain"] == 'NAMES = ["a", "b", "c"]\n'
    assert "self: hello_whole: Says the whole word." in model.sent[1]["content"] and model.sent[1]["content"].endswith("write every `why` and `question` in Italian.")
    with pytest.raises(selfmerge.Unanswered):
        selfmerge.content(CONFLICT, joined, {})
    kept = 'def hello():\n{}\n\nLIMIT = 3\nNAMES = ["a", "b", "c", "z"]\n'
    assert selfmerge.content(CONFLICT, joined, {"1": "joined"}) == kept.format('    return "hello, good morning"\n')
    assert selfmerge.content(CONFLICT, joined, {1: "chain"}) == kept.format('    return "hello"\n')
    assert selfmerge.content(CONFLICT, joined, {"1": "master", "2": "master"}) == 'def hello():\n    return "good morning"\n\n\nLIMIT = 3\nNAMES = ["a", "b", "z"]\n'
    assert selfmerge.still(CONFLICT, joined) and not selfmerge.still({**CONFLICT, "marked": MARKED.replace("good morning", "good evening")}, joined)


def test_a_place_the_model_left_out_and_a_join_that_does_not_compile_go_to_the_person():
    silent = selfmerge.join_file(CONFLICT, Model([{"n": 2, "text": 'NAMES = ["a"]\n', "sure": True, "why": "x"}]))
    assert selfmerge.open_places(silent) == [1] and silent["places"][0]["text"] is None
    with pytest.raises(selfmerge.Unanswered):
        selfmerge.content(CONFLICT, silent, {"1": "joined"})                       # there is no join to keep
    assert selfmerge.open_places(selfmerge.join_file(CONFLICT, Model(None))) == [1, 2]
    broken = selfmerge.join_file(CONFLICT, Model([{"n": 1, "text": "    return (\n", "sure": True, "why": "x"}, {"n": 2, "text": "NAMES = []\n", "sure": True, "why": "y"}]))
    assert selfmerge.open_places(broken) == [1, 2] and "does not compile" in broken["places"][0]["question"]
    fine = selfmerge.join_file(CONFLICT, Model([{"n": 1, "text": '    return "x"\n', "sure": True, "why": "x"}, {"n": 2, "text": "NAMES = []\n", "sure": True, "why": "y"}]))
    assert selfmerge.open_places(fine) == [] and selfmerge.content(CONFLICT, fine, {}) == 'def hello():\n    return "x"\n\n\nLIMIT = 3\nNAMES = []\n'


def test_a_file_one_side_removed_is_put_to_the_person_without_asking_a_model():
    gone = {"path": "tadamoo/old.py", "base": "A = 1\n", "chain": "A = 2\n", "master": None, "marked": "A = 2\n", "purpose": ""}
    joined = selfmerge.join_file(gone, None)                                         # no model is called
    assert joined["whole"] is True and joined["places"][0]["gone"] == "master" and selfmerge.open_places(joined) == [1]
    with pytest.raises(selfmerge.Unanswered):
        selfmerge.content(gone, joined, {"1": "joined"})
    assert selfmerge.content(gone, joined, {"1": "chain"}) == "A = 2\n" and selfmerge.content(gone, joined, {"1": "master"}) is None      # None: the file goes
    assert selfmerge.still(gone, joined) and not selfmerge.still({**gone, "chain": "A = 3\n"}, joined)
