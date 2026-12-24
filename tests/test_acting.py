"""tadamoo/acting.py: what pages and windows have in common for the model. Numbers stay each element's own, a change is told as a difference, and the way of
working is written for the tools a conversation has."""
import pytest

from tadamoo import acting


def test_a_number_stays_its_elements_own_when_others_come_and_go():
    n = acting.Numbers()
    assert n.assign(["name", "mail", "save"]) == [1, 2, 3]
    assert n.assign(["banner", "name", "mail", "save"]) == [4, 1, 2, 3]
    assert n.place(3) == 3 and n.place(9) is None and n.place(True) is None
    assert n.assign(["name", "save"]) == [1, 3] and n.place(2) is None
    assert n.assign(["name", "mail", "save"]) == [1, 2, 3]                 # it came back: the same number


def test_twins_take_new_numbers_when_there_is_one_more_or_one_less():
    n = acting.Numbers()
    assert n.assign(["delete", "delete", "delete"]) == [1, 2, 3]
    assert n.assign(["delete", "delete", "delete"]) == [1, 2, 3]
    assert n.assign(["delete", "delete"]) == [4, 5]                        # which one went away is not known: an old number presses nothing


def test_a_change_is_the_difference_and_another_page_is_given_whole():
    before = {1: '[1] input "Name"', 2: '[2] button "Save"', 3: '[3] link "Help"'}
    after = {1: '[1] input "Name" value=Anna', 2: '[2] button "Save"', 4: '[4] button "Undo"'}
    lines, whole = acting.changes(before, after, "Form\nSave", "Form\nSave\nSaved at 10:15")
    assert not whole and lines == ["New:", '[4] button "Undo"', "Changed:", '[1] input "Name" value=Anna', 'Gone: [3] link "Help"', "Text that appeared:", "Saved at 10:15"]
    assert acting.changes(before, before, "a", "a") == ([], False)
    assert acting.changes(before, {n: f"[{n}] x" for n in range(50, 90)})[1] is True


def test_the_way_of_working_names_only_the_tools_that_are_there():
    assert acting.method(["read_file"]) == ""
    web = acting.method(["browser_click", "browser_fill", "browser_wait"])
    assert "`browser_*`" in web and "`browser_fill`" in web and "computer" not in web
    both = acting.method(["browser_click", "browser_fill", "browser_wait", "computer_click", "computer_fill", "computer_wait"])
    assert "`browser_fill` or `computer_fill`" in both and "`browser_*` and `computer_*`" in both


def test_fields_are_read_from_what_a_model_writes():
    want = [{"ref": 3, "value": "x"}]
    assert acting.fields_of(want, "ref") == want and acting.fields_of('[{"ref": 3, "value": "x"}]', "ref") == want and acting.fields_of({"3": "x"}, "ref") == want
    for bad in ([], "nonsense", [{"ref": 3}], [{"value": "x"}]):
        with pytest.raises(ValueError):
            acting.fields_of(bad, "ref")
    assert acting.yes("True") is True and acting.yes("no") is False and acting.yes("Italy") is None
