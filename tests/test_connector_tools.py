"""The connectors tools: the agent lists, reads, installs, removes and switches the connectors through the server's routes; the model is told
that a connector comes before a change of code, and the author of a study can search them and propose one instead of code."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from tadamoo import awareness, selflimits, selfstudy
from tadamoo.integrations.connector_tools import PROMPT_LINE, ConnectorsClient, register_connector_tools
from tadamoo.tools.registry import EffectClass, ToolRegistry

INSTALLED = [{"id": "skill:pdf-tools", "kind": "skill", "name": "PDF tools", "description": "Reads and fills PDF forms. Second sentence.", "state": "active", "source": "folder", "installed": True,
              "version": "1.2", "update_available": True},
             {"id": "mcp:calendar", "kind": "mcp_server", "name": "calendar", "description": "Reads and writes a calendar.", "state": "disabled", "source": "registry", "installed": True}]
AVAILABLE = [{"id": "registry:acme/mail", "kind": "mcp_server", "name": "acme/mail", "description": "Sends and reads mail.", "state": "not_installed", "source": "https://registry.example", "installed": False}]


class Server:
    def __init__(self):
        got, state = self.got, self.state = [], {"off": ["mcp:calendar"]}

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _answer(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                sent = json.loads(body) if body else None
                got.append((self.command, self.path, sent))
                path = self.path.split("?")[0]
                if path == "/api/connectors":
                    out = {"counts": {}, "installed": INSTALLED if "q=nothing" not in self.path else [], "available": AVAILABLE if "q=nothing" not in self.path else []}
                elif path == "/api/connectors/item":
                    out = {**INSTALLED[0], "why": "", "keywords": ["pdf", "forms"], "tree": [], "uses": ["mcp:calendar"], "used_by": [], "alerts": [{"level": "warn", "code": "server_off", "server": "calendar"}],
                           "removal": {"removed": ["skill:pdf-tools"], "kept": ["mcp:calendar"]}}
                elif path == "/api/connectors/install":
                    out = {"installed": {"id": "mcp:mail", "name": "acme/mail"}}
                elif path == "/api/connectors/uninstall":
                    out = {"removed": sent["id"]}
                elif path == "/api/capabilities":
                    out = {"entries": [{"id": "skill:pdf-tools"}, {"id": "mcp:calendar"}], "settings": {"off": list(state["off"])}}
                elif path == "/api/capabilities/settings":
                    state["off"] = sent["off"]
                    out = {"off": sent["off"]}
                elif path == "/api/connectors/updates":
                    out = {"updates": [{"id": "skill:pdf-tools", "name": "PDF tools", "from": "abc123", "to": "def456", "kind": "skill"}], "errors": [{"id": "mcp:calendar", "why": "timeout"}]}
                else:
                    out = {}
                data = json.dumps(out).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            do_GET = do_POST = _answer
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def test_the_agent_sees_compares_installs_removes_and_switches_connectors_through_the_tabs_own_routes():
    server = Server()
    try:
        reg = ToolRegistry()
        register_connector_tools(reg, ConnectorsClient(server.base))
        listed = reg.execute("connectors_list", {})
        assert listed.splitlines() == ["skill:pdf-tools [skill; active, update available, v1.2] PDF tools: Reads and fills PDF forms. Second sentence. (from folder)",
                                       "mcp:calendar [mcp_server; disabled] calendar: Reads and writes a calendar. (from registry)"]
        offered = reg.execute("connectors_list", {"query": "mail", "kind": "mcp_server", "installed": "available"})
        assert offered.startswith("registry:acme/mail [mcp_server; not_installed] acme/mail: Sends and reads mail.") and server.got[-1][1] == "/api/connectors?q=mail&kind=mcp_server"
        assert len(reg.execute("connectors_list", {"installed": "both"}).splitlines()) == 3
        assert "find_online_capability" in reg.execute("connectors_list", {"query": "nothing"})
        info = reg.execute("connector_info", {"id": "skill:pdf-tools"})
        assert "It needs: mcp:calendar" in info and "Warning: level=warn, code=server_off, server=calendar" in info and "Removing it would remove: skill:pdf-tools and keep: mcp:calendar" in info
        assert reg.execute("connector_install", {"id": "registry:acme/mail"}).startswith("Installed acme/mail.") and server.got[-1] == ("POST", "/api/connectors/install", {"id": "registry:acme/mail"})
        assert reg.execute("connector_uninstall", {"id": "mcp:calendar"}).startswith("Removed mcp:calendar")
        assert reg.execute("connector_enable", {"id": "mcp:calendar", "on": True}).startswith("mcp:calendar is now on") and server.state["off"] == []
        assert reg.execute("connector_enable", {"id": "skill:pdf-tools", "on": False}).startswith("skill:pdf-tools is now off") and server.state["off"] == ["skill:pdf-tools"]
        assert "is not an entry that is switched from here" in reg.execute("connector_enable", {"id": "plugin:x", "on": False})
        assert reg.execute("connector_updates", {}) == "skill:pdf-tools (PDF tools): abc123 -> def456\nDid not answer: mcp:calendar"
        effects = {name: reg.get(name).effect for name in ("connectors_list", "connector_info", "connector_install", "connector_uninstall", "connector_enable")}
        assert effects == {"connectors_list": EffectClass.PURE, "connector_info": EffectClass.PURE, "connector_install": EffectClass.IRREVERSIBLE,
                           "connector_uninstall": EffectClass.IRREVERSIBLE, "connector_enable": EffectClass.REVERSIBLE}      # what changes the person's setup asks like any change
    finally:
        server.close()
    down = ToolRegistry()
    register_connector_tools(down, ConnectorsClient("http://127.0.0.1:9", timeout=2))
    assert down.execute("connectors_list", {}).startswith("The connectors could not be reached or refused")


def test_the_model_is_told_that_a_connector_comes_before_a_change_of_code():
    assert awareness.connectors_line(["read_file"]) == "" and awareness.connectors_line(["connectors_list", "read_file"]) == PROMPT_LINE
    assert "Connectors come before code" in PROMPT_LINE and "only when no connector fits" in PROMPT_LINE
    block = awareness.self_model(model="m", window=1000, mask_at=0.5, compaction_at=0.8, compaction=True, max_turns=0, max_tokens=None, max_seconds=None, absent=[], lessons="",
                                 connectors=PROMPT_LINE)
    assert PROMPT_LINE in block and "no connector gives it" in selflimits.PROMPT_LINE


def test_the_author_of_a_study_searches_the_connectors_and_may_propose_one_instead_of_code(tmp_path):
    def reply(*calls):
        made = [{"id": f"c{i}", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}} for i, (name, args) in enumerate(calls)]
        return {"choices": [{"message": {"role": "assistant", "content": None, "tool_calls": made}}]}

    class Model:
        def __init__(self, *replies):
            self.replies, self.tools = list(replies), []

        def chat_completion(self, messages, tools=None, **kw):
            self.tools.append([t["function"]["name"] for t in tools or []])
            self.sent = messages
            return self.replies.pop(0)
    (tmp_path / "tadamoo").mkdir()
    row = {"key": "missing.mail_send", "kind": "missing", "what": "Send an email", "tool": "mail_send", "alternative": "", "times": 1, "waiting": []}
    asked = []
    model = Model(reply(("find_connector", {"query": "send mail"})),
                  reply(("propose", {"title": "Use the mail connector", "analysis": "registry:acme/mail sends and reads mail.", "plan": "Install registry:acme/mail.", "changes": [], "tests": [], "risks": []})))
    made = selfstudy.author(row, model, tmp_path, connectors=lambda q: asked.append(q) or "registry:acme/mail [mcp_server; not_installed] acme/mail: Sends and reads mail.")
    assert asked == ["send mail"] and model.tools[0] == ["list_dir", "read_file", "search", "find_connector", "propose"]
    assert [s["tool"] for s in made["steps"]] == ["find_connector", "propose"] and made["proposal"]["changes"] == [] and made["proposal"]["capability"] is None
    assert "registry:acme/mail [mcp_server; not_installed]" in [m["content"] for m in model.sent if m["role"] == "tool"][0]
    assert "First ask whether a connector would do" in selfstudy.AUTHOR_SYSTEM
    plain = Model(reply(("propose", {"title": "x", "analysis": "a", "plan": "p", "changes": [], "tests": [], "risks": []})))
    selfstudy.author(row, plain, tmp_path)
    assert plain.tools[0] == ["list_dir", "read_file", "search", "propose"]                  # without the connectors the tool is not offered
