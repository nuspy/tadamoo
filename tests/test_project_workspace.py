"""A Chat conversation works in a folder of its own, and still reads the project things (hooks, MCP servers, skills) of the Chat's folder."""
from pathlib import Path

from tadamoo.stack import AgentConfig, _hook_files


def test_the_hooks_of_the_project_folder_are_read_when_the_conversation_works_in_a_folder_of_its_own(tmp_path):
    root, own = tmp_path / "chat", tmp_path / "chat" / "ab12cd34"
    own.mkdir(parents=True)
    cfg = AgentConfig(workspace=str(own), project_workspace=str(root), workspace_hooks=True, hooks_file=str(tmp_path / "h.json"))
    assert _hook_files(cfg, own)[-1] == root.resolve() / ".tadamoo" / "hooks.json"
    plain = AgentConfig(workspace=str(own), workspace_hooks=True, hooks_file=str(tmp_path / "h.json"))
    assert _hook_files(plain, own)[-1] == own / ".tadamoo" / "hooks.json"


def test_the_capability_index_looks_for_mcp_servers_in_the_project_folder(tmp_path):
    from tadamoo.capabilities import CapabilityIndex
    root, own = tmp_path / "chat", tmp_path / "chat" / "ab12cd34"
    own.mkdir(parents=True)
    (root / ".mcp.json").write_text('{"mcpServers": {"demo": {"type": "http", "url": "https://example.test/mcp"}}}', encoding="utf-8")
    home = tmp_path / "home"
    home.mkdir()
    index = CapabilityIndex(tmp_path / "caps", root, home=home, appdata=home / "appdata")
    assert any(e.get("name") == "demo" for e in index.entries)
