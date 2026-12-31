"""The failures that came back most often in real work, mended in the tool: an edit that changes nothing among others that do, code written in the place of the language, a site that refuses programs."""
import pytest

from tadamoo.editing import EditError, apply_edits
from tadamoo.tools.registry import ToolArgumentError, validate_arguments
from tadamoo.tools.repair import coerce_arguments

RUN_CODE = {"properties": {"language": {"type": "string", "enum": ["javascript", "python"]}, "code": {"type": "string"}, "timeout": {"type": "number"}}, "required": ["code"]}


def test_an_edit_that_changes_nothing_is_left_out_and_the_others_are_made():
    done = apply_edits("a = 1\nb = 2\nc = 3\n", [{"target": "a = 1", "replacement": "a = 1"}, {"target": "b = 2", "replacement": "b = 5"}])
    assert done.text == "a = 1\nb = 5\nc = 3\n" and done.applied == 1 and "Edit 1 of 2 was left out" in done.notes[0]


@pytest.mark.parametrize("n", [1, 3])
def test_a_call_whose_edits_all_change_nothing_is_still_an_error(n):
    with pytest.raises(EditError, match="are identical"):
        apply_edits("a = 1\n", [{"target": "a = 1", "replacement": "a = 1"}] * n)


def test_another_wrong_edit_still_stops_the_whole_call():
    with pytest.raises(EditError, match="not found"):
        apply_edits("a = 1\n", [{"target": "a = 1", "replacement": "a = 1"}, {"target": "zzz qqq", "replacement": "x"}])


def test_code_written_in_the_place_of_the_language_goes_where_it_belongs():
    out, changed = coerce_arguments(RUN_CODE, {"language": "import os\nprint(os.getcwd())", "timeout": 5})
    assert changed and validate_arguments("run_code", RUN_CODE, out) == {"code": "import os\nprint(os.getcwd())", "timeout": 5}


@pytest.mark.parametrize("given", [{"language": "python"}, {"language": "python\n"}, {}, {"timeout": 3}])
def test_a_call_without_code_is_still_refused(given):
    with pytest.raises(ToolArgumentError, match="missing required argument"):
        validate_arguments("run_code", RUN_CODE, coerce_arguments(RUN_CODE, given)[0])


def test_a_language_that_does_not_exist_is_still_refused_when_there_is_code():
    given = {"language": "cobol", "code": "x"}
    assert coerce_arguments(RUN_CODE, given) == (given, False)
    with pytest.raises(ToolArgumentError, match="must be one of"):
        validate_arguments("run_code", RUN_CODE, given)


def test_the_real_tool_runs_code_without_a_language(tmp_path):
    from tadamoo.tools.execute import register_run_code
    from tadamoo.tools.registry import ToolRegistry
    registry = ToolRegistry()
    register_run_code(registry, tmp_path)
    for args in ({"code": "print(6 * 7)"}, {"language": "print(6 * 7)"}):
        ready = validate_arguments("run_code", registry.get("run_code").parameters, registry.coerce("run_code", args)[0])
        assert "42" in registry.get("run_code").handler(**ready)["stdout"]
