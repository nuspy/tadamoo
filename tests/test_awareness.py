"""What the agent is told about itself, and the live numbers it can read."""
from tadamoo import awareness
from tadamoo.stack import AgentConfig, build_agent


def test_the_block_says_the_limits_and_what_is_missing_but_not_the_size_of_the_context_and_never_changes_for_the_same_setup():
    kw = dict(model="", window=24000, mask_at=0.7, compaction_at=0.85, compaction=True, max_turns=-1, max_tokens=None, max_seconds=None,
              absent=awareness.absent_features({"memory": True}), lessons="")
    text = awareness.self_model(**kw)
    assert "read again" in text and "24000" not in text and "70%" not in text and "85%" not in text and "its window" not in text
    assert "no interactive browser" in text and "no project notes" not in text and "no limit on the steps" in text
    assert awareness.self_model(**kw) == text


def test_a_conversation_without_folding_says_nothing_of_folding():
    text = awareness.self_model(model="", window=1000, mask_at=0.5, compaction_at=0.9, compaction=False, max_turns=8, max_tokens=5000, max_seconds=60, absent=[], lessons="")
    assert "not folded" not in text and "8 steps" in text and "5000 tokens" in text and "60 seconds" in text
    assert "not significant" not in text


def test_a_folding_conversation_says_nothing_of_the_room_left():
    text = awareness.self_model(model="", window=24000, mask_at=0.7, compaction_at=0.85, compaction=True, max_turns=-1, max_tokens=None, max_seconds=None, absent=[], lessons="")
    assert "keeps the conversation inside its window" not in text and "folded into a record" not in text
    assert "not significant" not in text and "do not watch it" not in text and "new conversation" not in text


def test_the_built_agent_carries_the_block_and_the_tool_reads_the_live_state(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    built = build_agent(AgentConfig(workspace=str(ws), data_dir=str(tmp_path / "data"), use_memory=False, use_checkpoints=False, permission_mode="default", max_turns=7),
                        client=object())
    system = built.agent.messages[0]["content"]
    assert "# About yourself" in system and "7 steps" in system
    got = built.agent.tools.get("self_status").handler()
    assert "context" not in got and got["steps"]["max"] == 7 and got["loop_strikes"] == 0 and got["level"] == "default"


def test_a_changed_setting_is_told_once_before_the_request_that_follows(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    built = build_agent(AgentConfig(workspace=str(ws), data_dir=str(tmp_path / "data"), use_memory=False, use_checkpoints=False, permission_mode="default", max_turns=7),
                        client=object())
    agent = built.agent
    system = agent.messages[0]["content"]
    notes = lambda: [m["content"] for m in agent.messages if m.get("note") and str(m.get("content")).startswith("[state]")]
    agent.add_user_message("first")
    assert len(notes()) == 1 and "steps=7" in notes()[0] and "window" not in notes()[0]       # the window was in the prompt already
    agent.add_user_message("second")
    assert len(notes()) == 1                                                                      # nothing changed
    agent.sampling["reasoning_effort"] = "high"
    agent.add_user_message("third")
    assert notes()[-1] == "[state] effort=high" and len(notes()) == 2
    assert agent.messages[0]["content"] == system                                                 # the prompt prefix is the same
    assert built.agent.tools.get("self_status").handler()["settings"]["effort"] == "high"


def test_the_editing_line_names_only_the_tools_that_exist():
    from tadamoo.awareness import editing_line
    none = editing_line([])
    assert "`docx_edit`" not in none and "`xlsx_edit`" not in none and "no tools here to change a PDF" in none and "write_file" in none
    word = editing_line(["docx_outline", "docx_read", "docx_edit"])
    assert "`docx_edit`" in word and "footers" in word and "`pdf_edit`" not in word
    full = editing_line(["docx_outline", "docx_read", "docx_edit", "xlsx_outline", "xlsx_read", "xlsx_edit", "pptx_outline", "pptx_read", "pptx_edit", "pdf_outline", "pdf_edit"])
    assert all(f"`{n}`" in full for n in ("xlsx_edit", "pptx_edit", "pdf_edit", "pdf_find")) and "no tools here to change a PDF" not in full and "document-editing" in full


def test_the_web_line_says_the_agent_can_go_online_and_names_only_the_tools_that_exist(tmp_path):
    from tadamoo.awareness import web_line
    assert web_line([]) == ""
    read = web_line(["browse_url"])
    assert "`browse_url`" in read and "`search_web`" not in read and "never say that you cannot go online" in read
    both = web_line(["browse_url", "search_web"])
    assert "`search_web`" in both and "`browse_url`" in both
    ws = tmp_path / "ws"
    ws.mkdir()
    built = build_agent(AgentConfig(workspace=str(ws), data_dir=str(tmp_path / "data"), use_memory=False, use_checkpoints=False, permission_mode="default", max_turns=7),
                        client=object())
    system = built.agent.messages[0]["content"]
    assert "You can use the web" in system and "no interactive browser" in system


def test_every_editing_tool_is_registered_and_known_to_the_permission_and_checkpoint_lists(tmp_path):
    pytest = __import__("pytest")
    pytest.importorskip("docx"), pytest.importorskip("openpyxl"), pytest.importorskip("pptx"), pytest.importorskip("pikepdf")
    from tadamoo.checkpoints import call_paths
    from tadamoo.permissions import GROUPS
    from tadamoo.tools import create_standard_tool_registry
    registry, _ = create_standard_tool_registry(tmp_path)
    for name in ("xlsx_outline", "xlsx_read", "xlsx_edit", "xlsx_create", "pptx_outline", "pptx_read", "pptx_edit", "pptx_create", "pdf_outline", "pdf_find", "pdf_edit"):
        assert registry.get(name) is not None, name
    assert {"xlsx_edit", "xlsx_create", "pptx_edit", "pptx_create", "pdf_edit"} <= set(GROUPS["write"])
    assert {"xlsx_read", "pptx_read", "pdf_find"} <= set(GROUPS["read"])
    assert call_paths(tmp_path, "pdf_edit", {"path": "a.pdf", "output": "b.pdf"}) == [(tmp_path / "a.pdf").resolve(), (tmp_path / "b.pdf").resolve()]
