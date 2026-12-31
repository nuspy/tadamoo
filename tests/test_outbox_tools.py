"""The agent's tools for the Outbox against the real routes' functions."""
from urllib.parse import parse_qs, urlsplit

import pytest

from serve import a2a_server, outbox_api
from tadamoo.integrations._http import ServiceError
from tadamoo.integrations.outbox_tools import register_outbox_tools
from tadamoo.tools.registry import ToolRegistry


class Client:
    def call(self, method, path, payload=None):
        try:
            return outbox_api.box(parse_qs(urlsplit(path).query)) if method == "GET" else outbox_api.box_post(payload)
        except (ValueError, KeyError) as e:
            raise ServiceError("http_error", str(e)) from None


@pytest.fixture
def reg(tmp_path, monkeypatch):
    monkeypatch.setenv("TADAMOO_DATA", str(tmp_path / "data"))
    a2a_server.KEYS.create("Buddy")
    registry = ToolRegistry()
    register_outbox_tools(registry, Client())
    return registry


def test_a_message_is_left_and_seen_read(reg):
    left = reg.execute("outbox_leave", {"to": "buddy", "subject": "backup", "text": "It is complete."})
    assert left["to"] == "Buddy" and reg.execute("outbox_read", {"id": left["left"]})["read"] is False
    assert outbox_api.ack(left["left"], "Buddy")
    seen = reg.execute("outbox_read", {"id": left["left"]})
    assert seen["read"] is True and seen["read_by"][0]["reader"] == "Buddy"
    assert "Buddy" in reg.execute("outbox_leave", {"to": "nobody", "text": "x"})                # the names there are


def test_what_others_left_is_read_and_marked_done(reg):
    m = outbox_api.deposit("Buddy", "The list is ready.", to="TaDaMoo")
    out = reg.execute("outbox_read", {})
    assert [x["id"] for x in out["messages"]] == [m["id"]] and out["agents"] == ["Buddy"]
    reg.execute("outbox_read", {"handled": [m["id"]]})
    assert reg.execute("outbox_read", {})["messages"] == []


def test_reading_is_from_outside_and_leaving_goes_out(reg):
    assert reg.get("outbox_read").untrusted and reg.get("outbox_leave").outward and reg.get("outbox_leave").effect.value == "irreversible"


def test_the_harness_tells_the_model_about_the_outbox_when_its_tools_are_there():
    from tadamoo import awareness
    from tadamoo.integrations.outbox_tools import PROMPT_LINE
    assert awareness.agents_line(["read_file"]) == "" and awareness.agents_line(["outbox_leave", "outbox_read"]) == PROMPT_LINE
    block = awareness.self_model(model="m", window=1000, mask_at=0.5, compaction_at=0.8, compaction=True, max_turns=0, max_tokens=None, max_seconds=None, absent=[], lessons="", agents=PROMPT_LINE)
    assert PROMPT_LINE in block
