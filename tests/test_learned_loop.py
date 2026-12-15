"""Learned capabilities on the real agent loop: what a request leaves in the library, and that a call made for the person through
`AgentLoop.call_tool` (the only way a recipe will ever reach a tool) is judged exactly as the same call made by the model."""
import copy
import itertools
import json

import pytest

from tadamoo.agent_loop import AgentLoop, FINAL
from tadamoo.learned import kinds
from tadamoo.learned.capture import for_agent
from tadamoo.learned.store import Library
from tadamoo.permissions import PermissionLevel, PermissionManager
from tadamoo.tools import create_standard_tool_registry
from tadamoo.tools.registry import EffectClass, ToolRegistry


class ScriptedClient:
    """Plays back canned assistant messages."""

    def __init__(self, *steps):
        self.steps = list(steps)
        self.sent = []

    def chat_completion(self, messages, tools=None, **kwargs):
        self.sent.append(copy.deepcopy(messages))
        return self.steps.pop(0)


def say(text):
    return {"choices": [{"message": {"role": "assistant", "content": text}}]}


def call(name, args, call_id="call_1"):
    return {"choices": [{"message": {"role": "assistant", "content": "", "tool_calls": [
        {"id": call_id, "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}}]}


REQUEST = "scrivi il verbale in verbale.txt e la copia in copia.txt"


def writing_agent(tmp_path, *more):
    ws = tmp_path / "ws"
    ws.mkdir(exist_ok=True)
    client = ScriptedClient(call("write_file", {"path": "verbale.txt", "content": "testo del verbale"}, "call_1"),
                            call("write_file", {"path": "copia.txt", "content": "testo del verbale"}, "call_2"), say("fatto"), *more)
    registry, _ = create_standard_tool_registry(ws)
    agent = AgentLoop(client=client, tool_registry=registry)
    agent.capture = for_agent(agent, tmp_path / "learned", ws)
    return agent, agent.capture.library


def test_a_request_done_by_the_real_loop_leaves_its_trace(tmp_path):
    agent, library = writing_agent(tmp_path)
    library.set(enabled=True)
    agent.run(REQUEST)
    assert agent.stop_reason == FINAL
    kept = library.traces(kinds.signature(REQUEST))
    assert len(kept) == 1 and kept[0]["turns"] == 3 and kept[0]["result"] == "done" and kept[0]["proof"]["kind"] == "file"
    first, second = kept[0]["steps"]
    assert first["arguments"] == {"path": "verbale.txt", "content": "testo del verbale"} and first["effect"] == "reversible" and first["tool"]
    assert second["file"]["exists"] and second["file"]["fresh"] and second["turn"] == 2
    assert library.tally() == {"taught": 1} and library.worth(kept[0]["signature"])["card"]["measures"]["saved_direct"] == 2


def test_nothing_is_recorded_while_the_feature_is_off(tmp_path):
    agent, library = writing_agent(tmp_path)
    agent.run(REQUEST)
    assert agent.stop_reason == FINAL and (tmp_path / "ws" / "copia.txt").exists()
    assert not (tmp_path / "learned").exists()


def test_the_persons_correction_takes_the_trace_back(tmp_path):
    agent, library = writing_agent(tmp_path, say("mi dispiace, rifaccio"))
    library.set(enabled=True)
    agent.run(REQUEST)
    signature = kinds.signature(REQUEST)
    assert len(library.traces(signature)) == 1
    agent.run("no, non quello: era sbagliato")
    assert library.traces(signature) == [] and library.worth(signature)["seen"] == []


def test_a_request_that_goes_on_uncorrected_settles_the_trace(tmp_path):
    agent, library = writing_agent(tmp_path, say("prego"))
    library.set(enabled=True)
    agent.run(REQUEST)
    agent.run("grazie, adesso dimmi che ore sono")
    assert [t["settled"] for t in library.traces(kinds.signature(REQUEST))] == [True]


# -- the same gate for a recipe's call as for the model's --------------------------------------------------------

TOOLS = {"phone_call": (EffectClass.IRREVERSIBLE, False), "meeting_join": (EffectClass.IRREVERSIBLE, False), "send_out": (EffectClass.IRREVERSIBLE, True),
         "note_down": (EffectClass.REVERSIBLE, False), "look_up": (EffectClass.PURE, False)}
ARGS = {"what": "the thing"}
GRID = list(itertools.product(TOOLS, PermissionLevel, (False, True), (None, "deny", "allow"), (False, True), (False, True), (False, True)))


def gated_agent(client, tool, level, plan, rule, outside, private, answer):
    """An agent with the five tools, and the log of everything its permission manager was asked, said and let run."""
    log = []
    registry = ToolRegistry()
    for name, (effect, outward) in TOOLS.items():
        registry.register(name, "a tool of the test", {"type": "object", "properties": {"what": {"type": "string"}}}, effect,
                          lambda what="", _n=name: log.append(("ran", _n, what)) or f"{_n} done", outward=outward)
    perms = PermissionManager(level=level, plan_mode=plan, sensitive_data=private, confirm_callback=lambda t, a: log.append(("asked", t, dict(a))) or answer)
    if rule:
        perms.add_rule(tool, rule)
    if outside:
        perms.note_untrusted_input("a page")
    judge = perms.evaluate

    def judged(tool_name, effect, arguments, outward=False):
        allowed, reason = judge(tool_name, effect, arguments, outward)
        log.append(("judged", tool_name, effect.value, dict(arguments), outward, allowed, reason))
        return allowed, reason

    perms.evaluate = judged
    return AgentLoop(client=client, tool_registry=registry, permissions=perms), log


@pytest.mark.parametrize("tool,level,plan,rule,outside,private,answer", GRID)
def test_a_call_made_for_the_person_is_judged_as_the_models_own(tool, level, plan, rule, outside, private, answer):
    config = (tool, level, plan, rule, outside, private, answer)
    by_model, model_log = gated_agent(ScriptedClient(call(tool, ARGS), say("ok")), *config)
    by_model.run("do the thing for me now")
    by_recipe, recipe_log = gated_agent(ScriptedClient(), *config)
    by_recipe.add_user_message("do the thing for me now")
    worked, _ = by_recipe.call_tool(tool, dict(ARGS))
    assert recipe_log == model_log                                           # the same questions, the same decisions with the same reasons, the same runs
    assert worked == (("ran", tool, "the thing") in model_log)


def test_the_grid_holds_refusals_questions_and_runs():
    """The comparison above means something only if the grid reaches every kind of outcome."""
    seen = set()
    for config in GRID:
        agent, log = gated_agent(ScriptedClient(), *config)
        agent.add_user_message("do the thing for me now")
        agent.call_tool(config[0], dict(ARGS))
        kinds_seen = {entry[0] for entry in log}
        seen.add(("asked" in kinds_seen, "ran" in kinds_seen))
    assert seen == {(False, False), (False, True), (True, False), (True, True)}


def test_the_stack_gives_a_conversation_its_library_next_to_the_global_lessons(tmp_path):
    from tadamoo.stack import AgentConfig, build_agent
    ws = tmp_path / "ws"
    ws.mkdir()
    base = dict(workspace=str(ws), data_dir=str(tmp_path / "data"), use_memory=False, use_checkpoints=False)
    assert build_agent(AgentConfig(**base), client=object()).agent.capture is None
    assert build_agent(AgentConfig(lessons_dir="", **base), client=object()).agent.capture is None          # only the project's own lessons: no user data folder to keep a library in
    on = build_agent(AgentConfig(lessons_dir=str(tmp_path / "user" / "lessons"), **base), client=object()).agent
    assert on.capture.library.root == tmp_path / "user" / "learned" and on.capture.library.enabled() is False
    assert on.capture.begin("scrivi il verbale in verbale.txt") is None and not (tmp_path / "user" / "learned").exists()
