"""Whether a lesson helped is counted from the next call of its tool, and set beside the failures for which no lesson was shown."""
from tadamoo import lessons
from tadamoo.lesson_uses import LessonUses


def end(name, ok=True, decision="executed", **more):
    return {"type": "tool_end", "name": name, "status": "completed" if ok else "failed", "decision": decision, "output": "fine" if ok else "ERROR: old text not found", **more}


def store_with(tmp_path):
    store = lessons.LessonStore(tmp_path / "ws", tmp_path / "global")
    kept = store.add("edit_file failed: old text not found", "the text was not read first", "read the file, then copy the text exactly", scope="global", signature="error_fix|edit_file|old text not found")
    assert kept.ok, kept.reason
    return store, kept.id


def test_the_next_call_says_whether_the_lesson_worked(tmp_path):
    store, lesson = store_with(tmp_path)
    uses = LessonUses(store)
    uses.begin()
    for fine in (False, True):                                  # shown at a failure: the next call fails again and gets it again, the one after goes well
        assert lessons.block_for_tool("edit_file", "old text not found", store, seen=lambda found: uses.after_failure("edit_file", found))
        uses.observe(end("edit_file", ok=False))
        uses.observe(end("read_file"))                          # another tool says nothing
        if fine:
            uses.observe(end("edit_file"))
    uses.observe(end("edit_file"))                              # nothing was awaited any more
    row = uses.of("global")[lesson]
    assert (row["shown"], row["worked"], row["failed"]) == (2, 1, 1)
    assert uses.summary() == {"shown": 2, "with": [1, 2], "without": [0, 0]}


def test_a_failure_without_a_lesson_is_counted_beside(tmp_path):
    store, _ = store_with(tmp_path)
    uses = LessonUses(store)
    for ok in (False, True, False, False, True):
        uses.observe(end("browse_url", ok=ok))
    assert uses.summary()["without"] == [2, 3]


def test_a_command_that_ended_badly_is_a_failure_and_a_call_that_did_not_run_is_nothing(tmp_path):
    store, _ = store_with(tmp_path)
    uses = LessonUses(store)
    uses.observe({**end("shell_command"), "output": '{"exit_code": 1, "stderr": "no such file"}'})
    uses.observe(end("shell_command", ok=False, decision="denied"))
    uses.observe(end("shell_command", parent="c1"))             # a script's own call
    uses.observe(end("shell_command"))
    assert uses.summary()["without"] == [1, 1]


def test_a_new_request_forgets_what_was_awaited(tmp_path):
    store, lesson = store_with(tmp_path)
    uses = LessonUses(store)
    assert lessons.block_for("edit_file old text not found", store, seen=uses.at_start)
    uses.begin()
    uses.observe(end("edit_file"))
    assert uses.of("global")[lesson].get("worked") is None and uses.of("global")[lesson]["shown"] == 1


def test_shown_at_the_start_the_first_call_of_its_tool_says_it(tmp_path):
    store, lesson = store_with(tmp_path)
    uses = LessonUses(store)
    uses.begin()
    lessons.block_for("edit_file old text not found", store, seen=uses.at_start)
    uses.observe(end("edit_file"))
    assert LessonUses(store).of("global")[lesson]["worked"] == 1        # read back from the file by another conversation


def test_the_page_gets_the_counts(tmp_path):
    from serve.lessons_api import LessonsApi
    store, lesson = store_with(tmp_path)
    (tmp_path / "ws").mkdir(exist_ok=True)
    uses = LessonUses(store)
    uses.at_start([store.get(lesson)])
    uses.observe(end("edit_file"))
    seen = LessonsApi(lambda: [("ws", tmp_path / "ws")], tmp_path / "global").overview()
    assert seen["global"][0]["uses"] == {"shown": 1, "worked": 1, "failed": 0} and seen["uses"]["with"] == [1, 1]
