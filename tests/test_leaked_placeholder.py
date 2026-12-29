"""An answer that holds a template placeholder the model copied from a prompt it was trained on (`${AskUserQuestion.tool_use_counter ↔ 0}$`): the model meant to call a tool
and wrote the call as text, so the person saw a question with no choices. The loop sends it back once, with the way to ask, and leaves code alone."""
from test_agent_loop import ScriptedClient, make, say
from tadamoo.tools.registry import EffectClass

LEAK = "Cosa vuoi che includa nella ricerca?\n\n${AskUserQuestion.tool_use_counter \u2194 0}$"


def notes(client, call=1):
    return [m["content"] for m in client.sent[call] if m.get("role") == "user" and str(m.get("content")).startswith("[harness] Your answer holds")]


def test_an_answer_with_a_placeholder_is_sent_back_once_and_the_placeholder_is_not_kept(tmp_path):
    client = ScriptedClient(say(LEAK), say("Quali fonti preferisci?"))
    agent, _ = make(tmp_path, client)
    agent.tools.register("ask_user", "Asks the person.", {"type": "object", "properties": {}, "required": []}, EffectClass.PURE, lambda **kw: "")
    agent.run("fai una ricerca")
    assert len(client.sent) == 2
    (note,) = notes(client)
    assert "${AskUserQuestion.tool_use_counter" in note and "call the tool `ask_user`" in note and "never written in the answer" in note
    assert not any("${AskUserQuestion" in str(m.get("content")) and m.get("role") == "assistant" for m in agent.messages)
    assert agent.messages[-1]["content"] == "Quali fonti preferisci?"


def test_it_is_sent_back_once_for_a_request_not_for_ever(tmp_path):
    client = ScriptedClient(say(LEAK), say(LEAK))
    agent, _ = make(tmp_path, client)
    agent.run("fai una ricerca")
    assert len(client.sent) == 2


def test_code_that_holds_such_text_on_purpose_is_left_alone(tmp_path):
    answer = "Nel codice scrivi `${user.name}` oppure:\n```js\nconst s = `${a.b} e ${c.d}`;\n```"
    client = ScriptedClient(say(answer))
    agent, _ = make(tmp_path, client)
    agent.run("spiega i template literal")
    assert len(client.sent) == 1 and agent.messages[-1]["content"] == answer
