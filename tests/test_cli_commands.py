"""The slash commands for a terminal: the list, what each kind does with a conversation's record, and how the process's answers read as text."""
import pytest

from serve.agent_runs import RunError
from serve.cli_commands import CliCommands
from tadamoo import slash_catalog as sc


class Mgr:
    def __init__(self):
        self.rec = {"effort": "", "mode": "default", "workspace": r"C:\Work\app"}
        self.events_ = []
        self.cancelled = False

    def get(self, sid):
        return dict(self.rec)

    def set_effort(self, sid, level):
        self.rec["effort"] = level

    def set_mode(self, sid, mode):
        self.rec["mode"] = mode

    def rename(self, sid, title):
        self.rec["title"] = title

    def cancel(self, sid):
        self.cancelled = True

    def history(self, sid):
        return {"turns": 2, "messages": [{"role": "user", "content": "ciao"}, {"role": "assistant", "content": "prima"}, {"role": "user", "content": "ancora"}, {"role": "assistant", "content": "seconda"}]}

    def branch(self, sid, turn):
        return {"id": "child"}

    def view(self):
        return {"sessions": [{"id": "a", "title": "Una", "state": "idle", "updated": 3, "turns": 2, "workspace": r"C:\Work\app"},
                             {"id": "b", "title": "Due", "state": "idle", "updated": 5, "turns": 1, "workspace": "c:/work/app/"},
                             {"id": "c", "state": "closed", "turns": 4, "workspace": r"C:\Work\app"},
                             {"id": "d", "title": "Altra cartella", "state": "idle", "updated": 4, "turns": 1, "workspace": r"C:\Work\other"},
                             {"id": "e", "title": "Vuota", "state": "idle", "updated": 6, "turns": 0, "workspace": r"C:\Work\app"}]}

    def events(self, sid, after=0):
        return {"events": self.events_}

    def slash(self, sid, name, args):
        self.events_ = [{"seq": 9, "event": "command", "id": "x1", "name": name, "ok": True, "data": {"tokens": 1200, "window": 8000, "share": 0.15, "messages": 4}}]
        return {"id": "x1"}

    def rag_lines(self, sid, action, name):
        return [f"{action}:{name}"]


class Inference:
    def get(self, kind, sid):
        return {"profile": {"name": "Machine Default"}, "fields": [{"key": "effort", "value": "low", "from": "override"}, {"key": "temperature", "value": None, "from": "profile"}],
                "functions": [{"label": {"it": "Compattazione", "en": "Compaction"}, "value": "none", "from": "profile"}, {"label": {"it": "Giudice", "en": "Judge"}, "value": None, "from": "override"}]}


def make():
    mgr = Mgr()
    return mgr, CliCommands(lambda: mgr, lambda: Inference(), model=lambda: "Qwen",
                            skills=lambda: [{"id": "s1", "name": "riassumi", "description": "Riassume"}, {"id": "s2", "name": "status", "description": "x"}],
                            plans=lambda: [{"plan_id": "p1", "title": "Piano uno", "state": "active"}], personal=lambda: [{"slug": "ps", "name": "Mia", "description": "d"}])


def test_the_list_has_every_command_of_the_chat_in_italian_and_the_skills_that_are_not_commands():
    _, cli = make()
    got = cli.listing("it")
    names = {c["name"] for c in got["commands"]}
    assert {"help", "effort", "mode", "plan", "status", "context", "compact", "init", "review", "council", "rag", "resume", "copy", "export"} <= names
    assert next(c for c in got["commands"] if c["name"] == "effort")["text"] == "Quanto ragiona il modello"
    assert [s["name"] for s in got["skills"]] == ["riassumi"]                              # `status` is a command already
    assert next(c for c in cli.listing("en")["commands"] if c["name"] == "effort")["text"] == "How long the model thinks"
    assert cli.listing("xx")["lang"] == "it"


def test_effort_and_mode_are_read_and_set_on_the_conversation():
    mgr, cli = make()
    assert "alto" in cli.run("s", "/effort", "it")["lines"][0]
    assert cli.run("s", "/effort low", "it")["lines"] == ["Ragionamento: low"] and mgr.rec["effort"] == "low"
    cli.run("s", "/effort auto", "it")
    assert mgr.rec["effort"] == ""
    mgr.rec["effort"] = "max"
    assert "Livelli" in cli.run("s", "/effort tall", "it")["lines"][0] and mgr.rec["effort"] == "max"
    assert cli.run("s", "/mode read", "it")["lines"] == ["Modalità: read_only"] and mgr.rec["mode"] == "read_only"
    out = cli.run("s", "/plan scrivi un indice", "it")
    assert mgr.rec["mode"] == "plan" and out["send"] == "scrivi un indice"


def test_the_requests_are_given_to_the_model_and_a_skill_is_asked_by_its_name():
    _, cli = make()
    assert cli.run("s", "/init", "it")["send"].startswith("Look through this folder")
    assert cli.run("s", "/research", "it")["send"] is None and cli.run("s", "/research onde gravitazionali", "it")["send"].endswith("onde gravitazionali")
    assert cli.run("s", "/riassumi il testo", "it")["send"] == "Load the skill s1 with load_capability and follow it. What I need: il testo"
    assert cli.run("s", "/council è giusto?", "it")["send"] == "/council è giusto?"
    assert "sconosciuto" in cli.run("s", "/nulla", "it")["lines"][0]
    with pytest.raises(RunError):
        cli.run("s", "senza barra", "it")


def test_a_command_of_the_process_waits_for_its_answer_and_reads_it_as_text():
    _, cli = make()
    out = cli.run("s", "/context", "it")
    assert out["lines"][0] == "1200 token su 8000 (15%)" and out["lines"][1] == "Messaggi: 4"


def test_what_only_the_terminal_can_do_is_told_as_an_action():
    mgr, cli = make()
    assert cli.run("s", "/clear", "en")["action"] == "new_session" and cli.run("s", "/new", "it")["action"] == "new_session"
    assert cli.run("s", "/copy", "it") == {"lines": ["Copiata negli appunti."], "send": None, "action": "copy", "value": "seconda"}
    assert cli.run("s", "/copy 2", "it")["value"] == "prima"
    assert cli.run("s", "/export", "it")["value"].startswith("[user]\nciao\n\n[assistant]\nprima")
    assert cli.run("s", "/branch", "it")["value"] == "child" and cli.run("s", "/fork", "it")["action"] == "switch"
    listed = cli.run("s", "/resume", "it")["lines"]
    assert listed[0].startswith("1. Due  (") and listed[1].startswith("2. Una  (") and not any("Altra cartella" in l or "Vuota" in l for l in listed)   # this folder, with something said in it
    assert any("Altra cartella" in l for l in cli.run("s", "/resume all", "it")["lines"])
    assert cli.run("s", "/resume 2", "it") == {"lines": ["Conversazione: Una"], "send": None, "action": "resume", "value": "a"}
    cli.run("s", "/stop", "it")
    assert mgr.cancelled


def test_settings_shows_the_profile_the_fields_and_the_function_levels_with_what_was_changed_here():
    _, cli = make()
    lines = cli.run("s", "/settings", "it")["lines"]
    assert lines[0] == "Profilo: Machine Default" and "  effort: low  (modificato qui)" in lines and "  temperature: -" in lines
    assert "  Compattazione: none" in lines and "  Giudice: -  (modificato qui)" in lines


def test_the_words_of_the_process_answers_read_in_both_languages():
    assert sc.render("audit", {"valid": True, "records": 5}, "en") == ["The record is intact (5 entries)."]
    assert sc.render("compact", {"done": False, "reason": "busy"}, "it") == ["Non ora: la conversazione sta lavorando."]
    assert sc.render("tasks", {"available": True, "tasks": [{"id": "t1", "state": "open", "title": "Fare", "depth": 0}]}, "it")[1] == "  t1 [open] Fare"
    assert sc.render("reload-skills", {"done": True, "skills": ["a"], "added": ["a"], "removed": []}, "it")[0] == "Skill rilette (1)"
