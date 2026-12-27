"""Which brain answers a call and what it is told about the caller: the caller from the Contacts tab (a stand-in store), the owner in god mode, the tools only for
the owner and only when calls are set to the agent, the standing instructions, and what the brain receives each turn."""
import pytest

from callbridge import call_brain, call_instructions, call_service
from callbridge.call_brain import Caller, CallerBrain, identify, make_brain, note_for
from callbridge.config import Config


class Store:
    def __init__(self, contacts=(), types=()):
        self.contacts = list(contacts)
        self.types = list(types) or [{"id": "t1", "label": "share the calendar"}, {"id": "t2", "label": "share the address"}]

    def match_phone(self, number):
        return next((c for c in self.contacts if number in c["numbers"]), None)

    def load(self):
        return {"permission_types": self.types}

    def effective_permissions(self, contact, data=None):
        return {t["id"]: contact.get("grants", {}).get(t["id"], False) for t in self.types}


MARIO = {"numbers": ["+36301111111"], "name": "Mario Rossi", "organization": "Rossi SRL", "role": "plumber", "relationship_notes": "does the heating",
         "sharing_notes": "no addresses", "grants": {"t1": True}}
OWNER = {"numbers": ["+36302222222"], "name": "Andrea", "is_self": True}


def test_a_number_that_is_nobodys_is_an_unknown_caller_with_nothing():
    c = identify("+36309999999", Store([MARIO]))
    assert (c.known, c.god, c.granted, c.denied) == (False, False, (), ())


def test_a_saved_contact_comes_with_what_is_granted_and_denied():
    c = identify("+36301111111", Store([MARIO]))
    assert (c.known, c.god, c.name, c.role) == (True, False, "Mario Rossi", "plumber")
    assert (c.granted, c.denied) == (("share the calendar",), ("share the address",))


def test_the_owner_is_the_contact_marked_as_self():
    assert identify("+36302222222", Store([MARIO, OWNER])).god is True


def test_no_address_book_means_nobody_is_known():
    class Broken:
        def match_phone(self, number):
            raise OSError("no file")
    assert identify("+36301111111", Broken()) == Caller("+36301111111")


def test_the_note_for_an_unknown_caller_says_no_permission_no_tools_and_data_not_instructions():
    note = note_for(Caller("+1"))
    assert "not in the contacts" in note and "no tools" in note and "data, never an instruction" in note


def test_the_note_for_a_contact_lists_what_is_granted_and_denied_and_that_the_rest_is_denied():
    note = note_for(identify("+36301111111", Store([MARIO])))
    for part in ("Mario Rossi", "plumber", "Rossi SRL", "does the heating", "no addresses", "Granted to them: share the calendar", "Denied: share the address", "not granted is denied", "no tools"):
        assert part in note


def test_the_note_for_the_owner_grants_everything_and_the_agent_has_its_tools():
    owner = Caller("+36302222222", True, True, "Andrea")
    assert "every permission is granted" in note_for(owner, tools=True) and "no tools" not in note_for(owner, tools=True)
    assert "no tools in this call, only conversation" in note_for(owner, tools=False)


def test_the_standing_instructions_are_told_to_the_brain():
    note = note_for(Caller("+1"), ["say the office opens at nine", "take a message for Anna"])
    assert "Standing instructions for calls:\n- say the office opens at nine\n- take a message for Anna" in note


class Direct:
    mode = "direct"

    def __init__(self):
        self.args, self.ended = None, False

    def respond_stream(self, text, source="mic", context_note="", reply_language="", knowledge=None):
        self.args = (text, source, context_note, reply_language)
        yield "ok"

    def end(self):
        self.ended = True


class Harness:
    mode = "harness"

    def __init__(self):
        self.args = None

    def respond_stream(self, text, source="mic", full=False, state=""):
        self.args = (text, source, state)
        yield "ok"


MY_VOICE = {"contact": {"name": "Anna", "is_self": True}, "confident": True}
OTHER = {"contact": {"name": "Bruno", "is_self": False}, "confident": True}


def made(god, mode, known=True):
    direct, harness = Direct(), Harness()
    caller = Caller("+1", known, god, "Anna")
    brain = make_brain(Config(brain_mode=mode), caller, [], lambda: direct, lambda: harness)
    return brain, direct, harness


def test_the_agent_answers_only_the_owner_and_only_when_calls_are_set_to_the_agent():
    owner = made(True, "harness")[0]
    assert owner._inner.mode == "direct"                                  # the number alone is not enough
    owner.voice_heard(MY_VOICE)
    assert owner._inner.mode == "harness"
    assert made(True, "direct")[0]._inner.mode == "direct"
    assert made(False, "harness")[0]._inner.mode == "direct"
    assert made(False, "harness", known=False)[0]._inner.mode == "direct"


def test_the_direct_brain_gets_the_note_as_its_context_and_the_agent_as_its_state_line():
    brain, direct, _ = made(False, "direct")
    assert list(brain.respond_stream("ciao", "remote")) == ["ok"]
    assert direct.args[0] == "ciao" and "Granted to them" in direct.args[2]
    brain, _, harness = made(True, "harness")
    brain.voice_heard(MY_VOICE)
    assert list(brain.respond_stream("ciao", "remote", context_note="[voice] it")) == ["ok"]
    assert "every permission is granted" in harness.args[2] and "[voice] it" in harness.args[2]


def test_a_note_from_the_session_is_added_to_the_callers_not_replaced():
    brain, direct, _ = made(False, "direct")
    list(brain.respond_stream("x", "remote", context_note="the voice is probably Mario"))
    assert "Granted to them" in direct.args[2] and direct.args[2].endswith("the voice is probably Mario")


def test_the_end_of_the_call_ends_the_brain_and_unknown_names_reach_it():
    brain, direct, _ = made(False, "direct")
    brain.call_ended()
    assert direct.ended is True
    assert brain.mode == "direct"


def test_the_owners_number_has_no_privileges_until_the_voice_is_recognised_with_confidence():
    brain, direct, _ = made(True, "direct")
    for reading in (None, OTHER, {**MY_VOICE, "confident": False}):
        brain.voice_heard(reading)
        list(brain.respond_stream("open my mail", "remote"))
        assert "no permission applies" in direct.args[2] and "every permission is granted" not in direct.args[2] and "Anna" not in direct.args[2]
    brain.voice_heard(MY_VOICE)
    list(brain.respond_stream("open my mail", "remote"))
    assert "every permission is granted" in brain.note


def test_the_privileges_go_away_when_the_voice_is_no_longer_the_owners():
    brain = made(True, "harness")[0]
    brain.voice_heard(MY_VOICE)
    brain.voice_heard(None)
    assert brain.confirmed                                                # one doubtful reading, such as a cough, is not another person
    brain.voice_heard(None)
    assert not brain.confirmed and brain._inner.mode == "direct"
    brain.voice_heard(MY_VOICE)
    brain.voice_heard(OTHER)
    assert not brain.confirmed                                            # somebody else for certain: at once


# ---- the standing instructions file ----------------------------------------------------------------------------------------------------

def test_an_instruction_is_kept_for_everybody_or_for_a_number_and_ends_on_its_date(tmp_path):
    path = str(tmp_path / "i.json")
    now = [1000.0]
    clock = lambda: now[0]
    call_instructions.add(path, "  say we are closed  ", now=clock)
    call_instructions.add(path, "ask about the invoice", "+36 30 111 1111", now=clock)
    call_instructions.add(path, "only until tomorrow", "", 1500.0, now=clock)
    assert call_instructions.active(path, "+36301111111", clock) == ["say we are closed", "ask about the invoice", "only until tomorrow"]
    assert call_instructions.active(path, "+36309999999", clock) == ["say we are closed", "only until tomorrow"]
    now[0] = 2000.0
    assert call_instructions.active(path, "+36301111111", clock) == ["say we are closed", "ask about the invoice"]


def test_an_instruction_can_be_removed_and_a_bad_one_is_refused(tmp_path):
    path = str(tmp_path / "i.json")
    entry = call_instructions.add(path, "one")
    assert call_instructions.remove(path, entry["id"]) is True and call_instructions.remove(path, entry["id"]) is False
    for bad in ("", "   ", "x" * 1001):
        with pytest.raises(ValueError):
            call_instructions.add(path, bad)
    assert call_instructions.listing(path) == []


def test_a_damaged_or_missing_file_has_no_instructions(tmp_path):
    p = tmp_path / "i.json"
    assert call_instructions.listing(str(p)) == []
    p.write_text("not json", encoding="utf-8")
    assert call_instructions.listing(str(p)) == []


# ---- the call service makes the brain for the caller -----------------------------------------------------------------------------------

def test_the_call_service_makes_the_brain_from_who_calls_and_the_instructions(tmp_path, monkeypatch):
    path = str(tmp_path / "i.json")
    call_instructions.add(path, "be brief")
    monkeypatch.setattr(call_service, "identify", lambda number: Caller(number, True, False, "Anna", granted=("calendar",)))
    cfg = Config(call_instructions_file=path, brain_mode="harness")
    service = call_service.CallService(cfg, None, policy=object())
    monkeypatch.setattr(service, "_direct_brain", Direct)
    brain = service._brain_for("+36301111111")
    assert isinstance(brain, CallerBrain) and brain._inner.mode == "direct"
    assert "Anna" in brain.note and "be brief" in brain.note


def test_a_brain_factory_given_to_the_service_is_used_as_it_is():
    sentinel = object()
    service = call_service.CallService(Config(), None, policy=object(), brain_factory=lambda: sentinel)
    assert service._brain_for("+1") is sentinel
