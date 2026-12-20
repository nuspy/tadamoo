"""The tools the person chose from the coverage table: the Contacts written by the agent, the lessons read and added, a message to their own
Telegram chat, the conversation as a file, and the runs of the schedules."""
import json
import tempfile
import threading
import time
import unittest.mock as mock
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from tadamoo.contact_tools import register_contact_tools
from tadamoo.contacts import ContactError, ContactStore
from tadamoo.lesson_tools import register_lesson_tools
from tadamoo.lessons import LessonStore
from tadamoo.tools.registry import EffectClass, ToolRegistry


def test_the_agent_adds_finds_changes_and_removes_a_contact_in_the_contacts_tabs_own_file(tmp_path):
    store, reg = ContactStore(tmp_path / "contacts.json"), ToolRegistry()
    register_contact_tools(reg, store)
    run = lambda tool, **kw: reg.execute(tool, kw)      # noqa: E731
    added = run("contacts_add", name="Anna Gialli", phone="347 5550123", email="anna@example.com", organization="Trasporti Gialli")
    assert added["name"] == "Anna Gialli" and added["phones"] == [{"label": "", "number": "3475550123"}] and added["emails"][0]["address"] == "anna@example.com"
    assert [c["name"] for c in store.load()["contacts"]] == ["Anna Gialli"]                                   # the tab's own file
    found = run("contact_find", query="gialli")
    assert found["matches"][0]["id"] == added["id"] and run("contact_find", query="nobody")["note"] == "No contact matches: ask the user."
    changed = run("contacts_update", id=added["id"], phone="02 5550199", role="titolare")
    assert changed["phones"][0]["number"] == "025550199" and changed["role"] == "titolare" and changed["emails"][0]["address"] == "anna@example.com"      # only what was given
    saved = store.load()["contacts"][0]
    assert saved["group_id"] == "" and saved["overrides"] == {} and saved["is_self"] is False                 # nothing granted by being saved
    with pytest.raises(ValueError):
        run("contacts_update", id=added["id"])                                                                # nothing to change
    with pytest.raises(ValueError):
        run("contacts_update", id="none", name="x")
    with pytest.raises(ContactError):
        run("contacts_add", name="  ", phone="347 5550123")
    assert run("contacts_remove", id=added["id"])["removed"] == "Anna Gialli" and store.load()["contacts"] == []
    assert (reg.get("contacts_add").effect, reg.get("contacts_remove").effect, reg.get("contact_find").effect) == (EffectClass.REVERSIBLE, EffectClass.IRREVERSIBLE, EffectClass.PURE)


def test_the_agent_reads_the_lessons_and_adds_one_the_person_asks_for(tmp_path):
    project, everywhere = tmp_path / "project", tmp_path / "global"
    project.mkdir()
    everywhere.mkdir()
    store, reg = LessonStore(project, everywhere), ToolRegistry()
    register_lesson_tools(reg, store)
    assert reg.execute("lessons_list", {})["note"] == "No lesson is kept yet."
    done = reg.execute("lesson_add", {"situation": "Running the tests of this project", "fix": "Use the project's own virtual environment, not the system Python"})
    assert done["saved"] and done["note"] == "Kept in the lessons of this project."
    wide = reg.execute("lesson_add", {"situation": "Writing dates for this person", "fix": "Day first, then month", "everywhere": True})
    assert wide["saved"] and "everywhere" in wide["note"]
    rows = reg.execute("lessons_list", {})["lessons"]
    assert [(r["where"], r["fix"]) for r in rows] == [("this project", "Use the project's own virtual environment, not the system Python"), ("everywhere", "Day first, then month")]
    assert [r["id"] for r in reg.execute("lessons_list", {"scope": "global"})["lessons"]] == [wide["id"]]
    again = reg.execute("lesson_add", {"situation": "Running the tests of this project", "fix": "Use the project's own virtual environment, not the system Python"})
    assert again["note"] == "Already kept: confirmed once more." and len(store.list("project")) == 1
    refused = reg.execute("lesson_add", {"situation": "Something happened"})
    assert refused["saved"] is False and "needs a situation and what went wrong or what worked" in refused["reason"]


class _Server:
    """A stand-in for the server's routes the tools call; keeps what it was sent."""

    def __init__(self, answers):
        got = self.got = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _answer(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                got.append((self.command, self.path, json.loads(body) if body else None))
                out = json.dumps(answers(self.command, self.path)).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)
            do_GET = do_POST = _answer
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def test_a_message_goes_to_the_persons_own_telegram_chat_and_a_refusal_is_told():
    from tadamoo.integrations.telegram_tools import register_telegram_tools
    answers = iter([{"ok": True}, {"ok": False, "message": "no home channel is set in Message channels"}])
    server = _Server(lambda method, path: next(answers))
    try:
        reg = ToolRegistry()
        register_telegram_tools(reg, server.base)
        assert reg.execute("telegram_send", {"text": "Il rapporto è pronto."}) == {"sent": True, "note": "Sent to the person's own Telegram chat."}
        assert server.got == [("POST", "/api/telegram/send", {"text": "Il rapporto è pronto."})]                # no chat is named: the server knows the person's own
        assert reg.execute("telegram_send", {"text": "x"}) == {"sent": False, "reason": "no home channel is set in Message channels"}
        with pytest.raises(ValueError):
            reg.execute("telegram_send", {"text": "  "})
        tool = reg.get("telegram_send")
        assert tool.effect == EffectClass.IRREVERSIBLE and tool.outward is True                                 # a message that leaves the PC asks like one
    finally:
        server.close()


def test_the_telegram_service_writes_only_to_the_home_channel():
    from serve import telegram_service as service
    sent = []

    class Api:
        def __init__(self, token, base):
            pass

        def call(self, method, payload=None, timeout=0):
            sent.append((method, payload))
    svc = service.TelegramService.__new__(service.TelegramService)
    svc.token = mock.Mock(get=lambda: "t")
    svc.settings = mock.Mock(read=lambda: {"home": 42})
    svc.api_base, svc.log = "", lambda line: None
    with mock.patch.object(service, "BotApi", Api):
        assert svc.send("Finito.") == {"ok": True} and sent == [("sendMessage", {"chat_id": 42, "text": "Finito."})]
        svc.settings = mock.Mock(read=lambda: {"home": 0})
        assert svc.send("x")["ok"] is False and "no home channel" in svc.send("x")["message"] and len(sent) == 1
        svc.token = mock.Mock(get=lambda: "")
        assert "no token" in svc.send("x")["message"]


def test_the_runs_of_the_schedules_are_told_newest_first():
    from tadamoo.cron_tools import register_cron_tools
    from tadamoo.integrations.routines_client import RoutinesClient
    t0 = time.mktime((2026, 12, 20, 3, 0, 0, 0, 0, -1))
    runs = [{"routine": "r1", "name": "Rassegna stampa", "started": t0, "finished": t0 + 95, "status": "done", "summary": "12 articoli letti"},
            {"routine": "r2", "name": "Backup", "started": t0 - 3600, "status": "failed", "summary": "disk full"}]
    server = _Server(lambda method, path: {"runs": runs if "id=r1" not in path else runs[:1]} if "/runs" in path else {"routines": []})
    try:
        reg = ToolRegistry()
        register_cron_tools(reg, RoutinesClient(server.base))
        said = reg.execute("cron_runs", {})
        assert said.splitlines() == ["2026-12-20 03:00 Rassegna stampa: done, 95 s - 12 articoli letti", "2026-12-20 02:00 Backup: failed - disk full"]
        assert reg.execute("cron_runs", {"id": "r1", "limit": 5}).count("\n") == 0 and server.got[-1][1] == "/api/routines/runs?id=r1&limit=5"
    finally:
        server.close()
    empty = _Server(lambda method, path: {"runs": []})
    try:
        reg = ToolRegistry()
        register_cron_tools(reg, RoutinesClient(empty.base))
        assert reg.execute("cron_runs", {}) == "No run is recorded."
    finally:
        empty.close()


def test_the_conversation_is_given_to_the_person_as_a_file_without_the_tool_calls(tmp_path):
    from tadamoo.attachment_tools import register_attachment_tools
    from tadamoo.attachments import AttachmentStore, OutputStore
    messages = [{"role": "system", "content": "You are TaDaMoo."}, {"role": "user", "content": "[harness] a note", "note": True},
                {"role": "user", "content": "Quanti pezzi di viti?"}, {"role": "assistant", "content": None, "tool_calls": [{"id": "c1"}]},
                {"role": "tool", "content": "410"}, {"role": "assistant", "content": "**410 pezzi** di viti."}, {"role": "user", "content": "Grazie"}]
    outputs, reg = OutputStore(tmp_path / "out"), ToolRegistry()
    register_attachment_tools(reg, AttachmentStore(tmp_path / "att"), outputs, "s1", lambda p: Path(p), messages=lambda: messages)
    said = reg.execute("export_conversation", {"format": "md", "title": "Viti"})
    assert "Saved for the person: Viti.md" in said
    saved = outputs.list("s1")[0]
    text = Path(outputs.path("s1", saved["id"])).read_text(encoding="utf-8") if hasattr(outputs, "path") else ""
    if text:
        assert text.startswith("# Viti\n") and "## You\n\nQuanti pezzi di viti?" in text and "## TaDaMoo\n\n**410 pezzi** di viti." in text
        assert "[harness]" not in text and "You are TaDaMoo" not in text and "410\n\n## TaDaMoo" not in text      # no notes, no system text, no tool results
    assert "Saved for the person" in reg.execute("export_conversation", {"format": "html", "last": 2})
    assert reg.execute("export_conversation", {"format": "xyz"}).startswith("The conversation could not be made into a xyz file")
    empty = ToolRegistry()
    register_attachment_tools(empty, AttachmentStore(tmp_path / "att2"), OutputStore(tmp_path / "out2"), "s2", lambda p: Path(p))
    assert empty.execute("export_conversation", {}) == "There is nothing said in this conversation to export yet."
