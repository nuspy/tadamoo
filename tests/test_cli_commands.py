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


class Worked(Mgr):
    """A conversation that works in a copy of its folder, has asked twice, has branches and an action that cannot be undone."""

    def __init__(self):
        super().__init__()
        self.gone_back = None
        self.impact = {"needs_yes": False, "removes": {"requests": 1}, "not_undone": []}

    def history(self, sid):
        return {"turns": 2, "messages": [{"role": "user", "content": "prima  richiesta"}, {"role": "assistant", "content": "ok"}, {"role": "user", "content": "seconda"}, {"role": "assistant", "content": "ok"}]}

    def copy_changes(self, sid):
        return {"changes": [{"path": "a.py", "status": "modified"}, {"path": "b.txt", "status": "added"}]}

    def copy_diff(self, sid, path):
        return {"path": path, "diff": f"--- {path}\n+nuova riga"}

    def back_impact(self, sid, turn):
        return self.impact

    def go_back(self, sid, turn):
        self.gone_back = turn

    def tree(self):
        return {"roots": [{"id": "s", "title": "Radice", "turns": 2, "children": [{"id": "k", "title": "Ramo", "turns": 1, "branched_from": {"session": "s", "turn": 1, "request": "prima"}, "children": []}]}]}


def test_diff_lists_what_the_conversation_changed_in_its_copy_and_shows_one_file():
    mgr = Worked()
    cli = CliCommands(lambda: mgr, lambda: Inference())
    assert cli.run("s", "/diff", "it")["lines"] == ["1. cambiato  a.py", "2. nuovo  b.txt", "Scrivi /diff <numero> per vedere le righe di un file."]
    assert cli.run("s", "/diff 2", "it")["lines"] == ["--- b.txt", "+nuova riga"] and cli.run("s", "/changes a.py", "en")["lines"][0] == "--- a.py"

    class Plain(Worked):
        def copy_changes(self, sid):
            raise RunError("no copy", "no_copy")
    assert "non in una copia" in CliCommands(lambda: Plain(), lambda: Inference()).run("s", "/diff", "it")["lines"][0]


def test_rewind_lists_the_requests_goes_back_and_says_first_what_cannot_be_undone():
    mgr = Worked()
    cli = CliCommands(lambda: mgr, lambda: Inference())
    assert cli.run("s", "/rewind", "it")["lines"][:2] == ["1. prima richiesta", "2. seconda"]
    assert "da 1 a 2" in cli.run("s", "/rewind 5", "it")["lines"][0] and mgr.gone_back is None
    cli.run("s", "/rewind 1", "it")
    assert mgr.gone_back == 1
    mgr.gone_back, mgr.impact = None, {"needs_yes": True, "removes": {"requests": 1}, "not_undone": [{"what": "git push"}]}
    said = cli.run("s", "/undo 1", "it")["lines"]
    assert mgr.gone_back is None and "  - git push" in said and said[-1] == "Per tornare lo stesso: /rewind 1 yes"
    cli.run("s", "/rewind 1 yes", "it")
    assert mgr.gone_back == 1


def test_branches_shows_the_tree_with_the_request_each_branch_comes_from_and_marks_the_open_one():
    mgr = Worked()
    lines = CliCommands(lambda: mgr, lambda: Inference()).run("k", "/branches", "it")["lines"]
    assert lines[0] == "Radice  (2 turni)" and lines[1] == "  Ramo  (1 turni)  dopo la richiesta 1 «prima»  *"


def test_checkpoints_say_the_mode_list_and_restore_by_number(tmp_path, monkeypatch):
    from serve import checkpoints_api
    seen = {}
    monkeypatch.setattr(checkpoints_api, "listing", lambda rec: {"mode": "on", "checkpoints": [{"id": "c1", "time": 0, "description": "prima", "files": 2}, {"id": "c2", "time": 0, "description": "dopo", "files": 1}]})
    monkeypatch.setattr(checkpoints_api, "restore", lambda rec, cid: seen.update(restored=cid) or {"safety_checkpoint": "c3", "not_undone": [{"what": "git push"}]})
    monkeypatch.setattr(checkpoints_api, "set_mode", lambda mode: seen.update(mode=mode))
    cli = CliCommands(lambda: Worked(), lambda: Inference())
    lines = cli.run("s", "/checkpoints", "it")["lines"]
    assert lines[0].startswith("Punti di ripristino: on") and lines[1].endswith("prima  (2 file)") and lines[-1].startswith("Scrivi /checkpoints restore")
    cli.run("s", "/checkpoints soft", "it")
    assert seen["mode"] == "soft"
    out = cli.run("s", "/checkpoints restore 2", "it")["lines"]
    assert seen["restored"] == "c2" and "punto c3" in out[0] and "  - git push" in out
    assert "numero" in cli.run("s", "/checkpoints restore 9", "it")["lines"][0]


def test_wallet_names_what_it_holds_and_never_a_value():
    wallet = lambda: {"entries": [{"id": "e1", "label": "Posta", "kind": "login", "fields": {"password": "segreto"}}], "systems": [{"id": "p1", "label": "Carta", "waiver": {"until": 1}}],
                      "rule_of_two": {"level": "auto"}, "browser": {"enabled": True}, "problems": []}
    lines = CliCommands(lambda: Worked(), lambda: Inference(), wallet=wallet).run("s", "/wallet", "it")["lines"]
    assert "  Posta  (login)" in lines and "  Carta  (esonero attivo)" in lines and "Rule of Two: auto" in lines and "Browser: acceso" in lines
    assert not any("segreto" in l for l in lines)


class Skills:
    """What the panel of Settings > Skills asks of the server, answered from a table."""

    def __init__(self):
        self.calls = []

    def __call__(self, method, path, req):
        self.calls.append((method, path, req))
        if (method, path) == ("GET", "/api/skills"):
            return 200, {"skills": [{"name": "ocr", "state": "not_installed"}, {"name": "notes", "state": "on"}]}
        if path == "/api/skills/plan":
            return 200, {"token": "tok", "candidates": [{"id": "c1", "name": "found", "kind": "skill", "description": "does a thing", "warnings": ["runs a script"]},
                                                         {"id": "c2", "name": "bad", "kind": "plugin", "blockers": ["needs a program"]}]}
        return 200, {}


def test_install_skill_lists_turns_on_and_off_and_asks_before_it_removes():
    route = Skills()
    cli = CliCommands(lambda: Worked(), lambda: Inference(), skills_route=route)
    assert cli.run("s", "/install-skill", "it")["lines"][:2] == ["ocr  [not_installed]", "notes  [on]"]
    assert cli.run("s", "/install-skill off notes", "it")["lines"] == ["Spenta."] and route.calls[-1] == ("POST", "/api/skills/disable", {"name": "notes"})
    assert "non si disfa" in cli.run("s", "/install-skill remove notes", "it")["lines"][0] and route.calls[-1][1] == "/api/skills/disable"
    cli.run("s", "/install-skill remove notes yes", "it")
    assert route.calls[-1] == ("POST", "/api/skills/remove", {"name": "notes"})


def test_install_skill_reads_an_address_first_and_installs_only_what_can_be_installed_after_a_yes():
    route = Skills()
    cli = CliCommands(lambda: Worked(), lambda: Inference(), skills_route=route)
    assert "Nothing waits" in cli.run("s", "/install-skill yes", "en")["lines"][0]
    said = cli.run("s", "/install-skill https://example.org/skills", "en")["lines"]
    assert said[0] == "found  (skill)  does a thing" and "  ! runs a script" in said and any("cannot be installed: needs a program" in l for l in said)
    assert not any(c[1] == "/api/skills/install" for c in route.calls)
    cli.run("s", "/install-skill yes", "en")
    assert route.calls[-1] == ("POST", "/api/skills/install", {"token": "tok", "only": ["c1"]})
    cli.run("s", "/install-skill ocr", "en")                                               # a built-in skill: named, read, then a yes
    cli.run("s", "/install-skill yes", "en")
    assert route.calls[-1] == ("POST", "/api/skills/install", {"names": ["ocr"]})


def test_a_personal_skill_runs_with_its_values_and_the_terminal_goes_on_to_show_it():
    ran = {}

    class WithSkills(Worked):
        def run_skill(self, sid, slug, values):
            ran.update(slug=slug, values=values)
    cli = CliCommands(lambda: WithSkills(), lambda: Inference(), personal=lambda: [{"slug": "report", "name": "Report", "description": "d"}])
    assert cli.run("s", "/skilluse", "it")["lines"] == ["report  -  Report  d"]
    out = cli.run("s", '/skilluse report day="ieri sera" n=3', "it")
    assert out["action"] == "follow" and ran == {"slug": "report", "values": {"day": "ieri sera", "n": "3"}}
    assert "Nessuna skill personale" in cli.run("s", "/skilluse nope", "it")["lines"][0]


def test_learning_a_skill_counts_the_requests_and_asks_the_model_for_it_at_the_end():
    cli = CliCommands(lambda: Worked(), lambda: Inference())
    assert "Non stai imparando" in cli.run("s", "/stop-learn-skill", "it")["lines"][0]
    assert "dalla 3" in cli.run("s", "/start-learn-skill", "it")["lines"][0]
    assert "non hai fatto richieste" in cli.run("s", "/stop-learn-skill", "it")["lines"][0]
    cli.run("s", "/start-learn-skill", "it")
    cli._learning["s"] = 1
    out = cli.run("s", "/stop-learn-skill", "it")
    assert "from 1 to 2" not in out["send"] and out["send"].startswith("Make a personal skill from my requests number 1 to 2")
