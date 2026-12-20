"""The capabilities TaDaMoo developed for itself, as the harness knows them: the register of the sources, the line of the block "what you are",
the entries `find_capability` finds, `self_status`, and the limits they removed."""
import pytest

from tadamoo import awareness, capabilities as cap, selflimits, selfmade
from tadamoo.tools.registry import ToolRegistry

ADD = {"name": "contacts_add", "what": "Saves a person in the person's Contacts (the Contacts tab).", "when": "the person asks to add or save someone with a name and a number",
       "tools": ["contacts_add"]}


def test_the_register_of_the_sources_is_code_that_a_program_writes_and_reads_without_running_it(tmp_path):
    assert selfmade.REGISTER.is_file() and selfmade.REGISTER.suffix == ".py"             # it ships wherever the code ships
    assert selfmade.read(selfmade.REGISTER.read_text(encoding="utf-8")) == selfmade.load()
    entry = selfmade.entry(ADD, "missing.contacts_add")
    assert entry == {"id": "contacts_add", "what": ADD["what"], "when": ADD["when"], "tools": ["contacts_add"], "limit": "missing.contacts_add"}
    text = selfmade.with_entry(selfmade.HEAD + selfmade.MARK + "[]\n", entry)
    compile(text, "selfmade_register.py", "exec")
    assert selfmade.read(text) == [entry] and text.startswith('"""The capabilities TaDaMoo developed for itself')
    two = selfmade.with_entry(text, selfmade.entry({**ADD, "name": "contacts_merge", "tools": ["contacts_merge", "contacts_add"]}))
    assert [e["id"] for e in selfmade.read(two)] == ["contacts_add", "contacts_merge"]
    again = selfmade.with_entry(two, {**entry, "what": "Saves a person, with their email too."})      # made better: its entry says what it does now
    assert [(e["id"], e["what"]) for e in selfmade.read(again)] == [("contacts_merge", ADD["what"]), ("contacts_add", "Saves a person, with their email too.")]
    file = tmp_path / "selfmade_register.py"
    file.write_text(two, encoding="utf-8")
    assert len(selfmade.load(file)) == 2 and selfmade.load(tmp_path / "none.py") == []
    for broken in ("", "CAPABILITIES = [", "\nCAPABILITIES = __import__('os').getcwd()\n", '\nCAPABILITIES = [{"id": "x"}]\n', '\nCAPABILITIES = {"a": 1}\n'):
        assert selfmade.read(broken) == []                                               # never run, and an entry that is not whole is not there
    for wrong, why in (("x", "an object"), ({**ADD, "name": "Contacts Add"}, "capability.name"), ({**ADD, "what": " "}, "capability.what"), ({**ADD, "when": ""}, "capability.when"),
                       ({**ADD, "tools": []}, "capability.tools"), ({**ADD, "tools": ["two words"]}, "capability.tools"), ({**ADD, "what": "x" * 500}, "capability.what")):
        with pytest.raises(ValueError) as err:
            selfmade.entry(wrong)
        assert why in str(err.value)


def test_a_conversation_is_told_only_the_capabilities_whose_tools_it_has(tmp_path):
    rows = [selfmade.entry(ADD, "missing.contacts_add"), selfmade.entry({"name": "phone_notes", "what": "Keeps a note of a call.", "when": "after a call", "tools": ["phone_note"]}, "missing.phone_note")]
    line = selfmade.prompt_line(["read_file", "contacts_add"], rows)
    assert line.startswith("- TaDaMoo developed these capabilities for itself") and "`contacts_add`: Saves a person in the person's Contacts (the Contacts tab)." in line
    assert "phone_note" not in line and selfmade.prompt_line(["read_file"], rows) == "" and selfmade.prompt_line(["contacts_add"], []) == ""
    assert selfmade.limits_done(["contacts_add", "phone_note"], rows) == ["missing.contacts_add", "missing.phone_note"] and selfmade.limits_done(["x"], rows) == []
    block = awareness.self_model(model="m", window=1000, mask_at=0.5, compaction_at=0.8, compaction=True, max_turns=0, max_tokens=None, max_seconds=None, absent=[], lessons="",
                                 developed=line)
    assert line in block and line not in awareness.self_model(model="m", window=1000, mask_at=0.5, compaction_at=0.8, compaction=True, max_turns=0, max_tokens=None, max_seconds=None, absent=[], lessons="")
    limits = selflimits.Limits(tmp_path)
    key = limits.report("missing", "Add a contact", "contacts_add", "write a file")["key"]
    limits.decide(key, "accepted")
    assert "contacts_add: Add a contact" in selflimits.prompt_lines(limits) and "contacts_add: Add a contact" not in selflimits.prompt_lines(limits, done=[key])      # developed: no longer a limit


def test_find_capability_gives_a_self_developed_capability_when_the_model_looks_for_a_way(tmp_path, monkeypatch):
    rows = [selfmade.entry(ADD, "missing.contacts_add")]
    monkeypatch.setattr(selfmade, "load", lambda path=None: rows)
    ws = tmp_path / "w"
    ws.mkdir()
    idx = cap.CapabilityIndex(tmp_path / "c", ws, home=tmp_path / "h", appdata=tmp_path / "nope")
    registry = ToolRegistry()
    cap.register_capability_tools(registry, idx)
    found = registry.get("find_capability").handler(query="add a person to the contacts")
    assert "selfmade:contacts_add [builtin, other] contacts add: Your own tool `contacts_add` (developed by TaDaMoo for itself): Saves a person in the person's Contacts" in found      # the tool is named first: a hit is shown cut
    said = registry.get("load_capability").handler(id="selfmade:contacts_add")
    assert said.startswith("Saves a person in the person's Contacts") and "call them directly" in said
    assert selfmade.body("builtin:vision") is None and selfmade.body("selfmade:nothing") is None


def test_self_status_lists_what_tadamoo_developed_and_this_conversation_can_use(tmp_path, monkeypatch):
    from types import SimpleNamespace as NS
    monkeypatch.setattr(selfmade, "load", lambda path=None: [selfmade.entry(ADD)])
    agent = NS(messages=[], turns=[], max_turns=0, total_tokens=0, max_total_tokens=None, max_seconds=None, tools=NS(names=lambda: ["contacts_add", "read_file"]))
    assert awareness.status_of(agent, 1000)["self_developed"] == [{"name": "contacts_add", "what": ADD["what"], "when": ADD["when"], "tools": ["contacts_add"]}]
    agent.tools = NS(names=lambda: ["read_file"])
    assert "self_developed" not in awareness.status_of(agent, 1000)
