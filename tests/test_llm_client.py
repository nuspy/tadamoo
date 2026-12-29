"""A function's client: it speaks the dialect of the provider it is pointed at, and holds back what must not leave this PC."""
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from tadamoo.client import TadamooError
from tadamoo.llm.client import LATER, LOCAL_ROUTE, MANUAL, RETRY, STOP, USE, RoutedClient, from_anthropic, handover, to_anthropic
from tadamoo.llm.credentials import FileCredentials
from tadamoo.llm.store import Ledger, SecureRegistry
from tadamoo.llmswitch import reasoning


class Cloud:
    """A provider's endpoint on this PC: it records every request and answers as OpenAI or Anthropic would."""

    def __init__(self):
        self.requests, self.status = [], 200
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                outer.requests.append({"path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()}, "body": body})
                if outer.status != 200:
                    raw = json.dumps({"error": {"message": "provider says no"}}).encode()
                    self.send_response(outer.status)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                    return
                if self.path.endswith("/messages"):
                    raw = json.dumps({"content": [{"type": "text", "text": "Ciao da Claude"},
                                                  {"type": "tool_use", "id": "tu1", "name": "plan_list", "input": {"archived": False}}],
                                      "stop_reason": "tool_use", "usage": {"input_tokens": 11, "output_tokens": 7}}).encode()
                    ctype = "application/json"
                elif body.get("stream"):
                    chunks = [{"choices": [{"delta": {"content": "Ciao "}}]}, {"choices": [{"delta": {"content": "dal cloud"}}]},
                              {"choices": [{"delta": {}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 5, "completion_tokens": 3, "total_tokens": 8}}]
                    raw = ("".join("data: " + json.dumps(c) + "\n\n" for c in chunks) + "data: [DONE]\n\n").encode()
                    ctype = "text/event-stream"
                else:
                    raw = json.dumps({"choices": [{"message": {"role": "assistant", "content": "Ciao dal cloud"}, "finish_reason": "stop"}],
                                      "usage": {"prompt_tokens": 5, "completion_tokens": 3, "total_tokens": 8}}).encode()
                    ctype = "application/json"
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = "http://127.0.0.1:%d" % self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


class Local:
    """The loaded model of this TaDaMoo: what a function without a provider uses."""

    def __init__(self):
        self.calls = []

    def chat_completion(self, **kw):
        self.calls.append(kw)
        if kw.get("on_delta"):
            kw["on_delta"]("content", "dal modello locale")
        return {"choices": [{"message": {"role": "assistant", "content": "dal modello locale"}, "finish_reason": "stop"}], "usage": {}}


@pytest.fixture
def world(tmp_path):
    cloud, local = Cloud(), Local()
    reg = SecureRegistry(tmp_path / "p.json", credentials=FileCredentials(tmp_path / "c.json"))
    reg.local_hosts = ()                                   # the fake cloud is on this PC for the test, and counts as outside it
    ledger = Ledger(tmp_path / "u.json")
    yield cloud, local, reg, ledger
    cloud.close()


MSG = [{"role": "system", "content": "Sei TaDaMoo."}, {"role": "user", "content": "ciao"}]


def test_with_nothing_assigned_the_loaded_model_answers(world):
    cloud, local, reg, ledger = world
    out = RoutedClient("executor", reg, local, ledger).chat_completion(MSG)
    assert out["choices"][0]["message"]["content"] == "dal modello locale" and len(local.calls) == 1 and cloud.requests == []


def test_an_openai_compatible_provider_gets_the_key_the_model_and_the_reasoning_in_its_own_words(world):
    cloud, local, reg, ledger = world
    pid = reg.add({"type": "openai_compat", "base_url": cloud.url + "/v1", "api_key": "sk-test-abcdef", "model": "gpt-test"})["id"]
    reg.update(pid, {"reasoning_level": "high"})
    reg.assign_checked("relevance", pid)
    out = RoutedClient("relevance", reg, local, ledger).chat_completion(MSG, temperature=0.2, max_tokens=50)
    req = cloud.requests[0]
    assert out["choices"][0]["message"]["content"] == "Ciao dal cloud" and req["path"] == "/v1/chat/completions"
    assert req["headers"]["authorization"] == "Bearer sk-test-abcdef"
    assert req["body"]["model"] == "gpt-test" and req["body"]["messages"] == MSG and req["body"]["temperature"] == 0.2
    assert req["body"]["reasoning_effort"] == "high" and req["body"]["max_tokens"] > 50       # the level's room is added to the visible cap
    assert local.calls == [] and ledger.used(pid) == 8


def test_the_technical_function_always_asks_for_no_reasoning_even_from_a_provider_that_inherits(world):
    from tadamoo.llm import client_for
    cloud, local, reg, ledger = world
    pid = reg.add({"type": "openai_compat", "base_url": cloud.url + "/v1", "api_key": "sk-test-abcdef", "model": "gpt-test"})["id"]
    reg.assign_checked("technical", pid)
    assert reg.load()["providers"][0]["reasoning_level"] == "inherit"
    made = client_for("technical", local, reg=reg, level="high")
    assert made.level == "none" and client_for("memory", local, reg=reg).level == "inherit"
    RoutedClient("technical", reg, local, ledger, level=made.level).chat_completion(MSG, max_tokens=50)
    assert cloud.requests[0]["body"]["reasoning_effort"] == "none" and cloud.requests[0]["body"]["max_tokens"] == 50


def test_the_level_a_caller_asks_for_reaches_a_provider_that_inherits_and_a_fixed_level_wins(world):
    cloud, local, reg, ledger = world
    pid = reg.add({"type": "openai_compat", "base_url": cloud.url + "/v1", "api_key": "sk-test-abcdef", "model": "gpt-test"})["id"]
    for name in ("executor", "technical"):
        reg.assign_checked(name, pid)
    RoutedClient("executor", reg, local, ledger).chat_completion(MSG, extra={"reasoning_effort": "medium"})
    RoutedClient("executor", reg, local, ledger).chat_completion(MSG, extra={"reasoning_effort": "auto"})                      # not a level: the provider's own
    RoutedClient("technical", reg, local, ledger, level="none").chat_completion(MSG, extra={"reasoning_effort": "high"})      # a function that never thinks stays so
    asked = [r["body"].get("reasoning_effort") for r in cloud.requests]
    assert asked == ["medium", None, "none"]


def test_a_level_the_model_does_not_offer_goes_to_the_nearest_one_it_offers_and_a_tie_goes_up(world):
    cloud, local, reg, ledger = world
    pid = reg.add({"type": "openai_compat", "base_url": cloud.url + "/v1", "api_key": "sk-test-abcdef", "model": "gpt-test"})["id"]
    reg.update(pid, {"reasoning_levels": ["none", "low", "high"]})
    reg.assign_checked("executor", pid)
    for asked in ("xhigh", "medium", "low", "none"):
        RoutedClient("executor", reg, local, ledger).chat_completion(MSG, extra={"reasoning_effort": asked})
    assert [r["body"]["reasoning_effort"] for r in cloud.requests] == ["high", "high", "low", "none"]            # medium: low and high are as far, the higher
    shown = reg.public()["providers"][0]
    assert shown["reasoning_levels"] == ["none", "low", "high"] and shown["reasoning_level"] == "inherit"
    assert reg.reasoning_for("executor", "max")["requested"] == "max" and reg.reasoning_for("executor", "max")["level"] == "high"
    reg.update(pid, {"reasoning_levels": []})                                                                    # empty: every level again
    assert reg.public()["providers"][0]["reasoning_levels"] == list(reasoning.LEVELS) and reg.reasoning_for("executor", "xhigh")["level"] == "xhigh"


def test_a_setting_for_this_server_only_is_not_sent_to_a_cloud_provider(world):
    cloud, local, reg, ledger = world
    pid = reg.add({"type": "openai_compat", "base_url": cloud.url + "/v1", "api_key": "k" * 12, "model": "m"})["id"]
    reg.assign_checked("eval", pid)
    RoutedClient("eval", reg, local, ledger).chat_completion(MSG, extra={"seed": 3, "end_turn_bias": -2})
    assert cloud.requests[0]["body"]["seed"] == 3 and "end_turn_bias" not in cloud.requests[0]["body"]
    RoutedClient("chat", reg, local, ledger).chat_completion(MSG, extra={"end_turn_bias": -2})
    assert local.calls[-1]["extra"] == {"end_turn_bias": -2}                                       # the loaded model does get it


def test_the_text_arrives_in_pieces_from_a_cloud_provider_too(world):
    cloud, local, reg, ledger = world
    pid = reg.add({"type": "openai_compat", "base_url": cloud.url + "/v1", "api_key": "k" * 12, "model": "m"})["id"]
    reg.assign_checked("eval", pid)
    pieces = []
    out = RoutedClient("eval", reg, local, ledger).chat_completion(MSG, on_delta=lambda k, t: pieces.append((k, t)))
    assert pieces == [("content", "Ciao "), ("content", "dal cloud")] and out["choices"][0]["message"]["content"] == "Ciao dal cloud"
    assert cloud.requests[0]["body"]["stream"] is True


def test_anthropic_gets_its_own_shape_and_answers_come_back_in_the_openai_one(world):
    cloud, local, reg, ledger = world
    pid = reg.add({"type": "claude", "base_url": cloud.url + "/v1", "api_key": "sk-ant-abcdef", "model": "claude-test"})["id"]
    reg.assign_checked("eval", pid)
    tools = [{"type": "function", "function": {"name": "plan_list", "description": "lists", "parameters": {"type": "object", "properties": {}}}}]
    history = [*MSG, {"role": "assistant", "content": "", "tool_calls": [{"id": "c0", "type": "function", "function": {"name": "plan_list", "arguments": "{}"}}]},
               {"role": "tool", "tool_call_id": "c0", "name": "plan_list", "content": "nessun piano"}]
    out = RoutedClient("eval", reg, local, ledger).chat_completion(history, tools=tools, max_tokens=100)
    req = cloud.requests[0]
    assert req["path"] == "/v1/messages" and req["headers"]["x-api-key"] == "sk-ant-abcdef" and "anthropic-version" in req["headers"]
    assert req["body"]["system"] == [{"type": "text", "text": "Sei TaDaMoo.", "cache_control": {"type": "ephemeral"}}]       # the stable start is marked for the cache
    assert req["body"]["tools"][0]["input_schema"] == {"type": "object", "properties": {}} and req["body"]["tools"][-1]["cache_control"] == {"type": "ephemeral"}
    assert req["body"]["messages"][-1] == {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "c0", "content": "nessun piano"}]}
    assert req["body"]["messages"][1]["content"][0]["type"] == "tool_use"
    msg = out["choices"][0]["message"]
    assert msg["content"] == "Ciao da Claude" and msg["tool_calls"][0]["function"] == {"name": "plan_list", "arguments": '{"archived": false}'}
    assert out["choices"][0]["finish_reason"] == "tool_calls" and out["usage"]["total_tokens"] == 18


def test_a_function_pointed_at_a_provider_outside_this_pc_calls_it_with_nothing_else_asked(world):
    cloud, local, reg, ledger = world
    pid = reg.add({"type": "openai_compat", "base_url": cloud.url + "/v1", "api_key": "k" * 12, "model": "m"})["id"]
    reg.assign_checked("executor", pid)                    # the choice is the permission
    client = RoutedClient("executor", reg, local, ledger)
    client.chat_completion(MSG)
    assert len(cloud.requests) == 1 and client.last_provider == pid and local.calls == []


def test_when_the_cloud_fails_the_loaded_model_answers_only_once_the_person_picks_it_and_what_was_written_is_not_repeated(world):
    cloud, local, reg, ledger = world
    pid = reg.add({"type": "openai_compat", "base_url": cloud.url + "/v1", "api_key": "k" * 12, "model": "m"})["id"]
    reg.assign_checked("chat", pid)
    cloud.status = 503
    client = RoutedClient("chat", reg, local, ledger)
    with pytest.raises(TadamooError) as err:
        client.chat_completion(MSG)
    assert err.value.status == 503 and local.calls == []   # nobody to ask: the loaded model does not take the call by itself
    asking(client, [USE + LOCAL_ROUTE])
    assert client.chat_completion(MSG)["choices"][0]["message"]["content"] == "dal modello locale" and client.last_provider is None
    pieces = []
    client.chat_completion(MSG, on_delta=lambda k, t: pieces.append(t))
    assert pieces == ["dal modello locale"] and len(client.asked) == 1      # one voice, not two; and the model picked holds for the conversation


def test_a_local_provider_that_fails_says_why_there_is_no_other_route(tmp_path, world):
    cloud, local, reg, ledger = world
    reg2 = SecureRegistry(tmp_path / "p2.json", credentials=FileCredentials(tmp_path / "c2.json"))      # here the address is this PC's
    pid = reg2.add({"type": "lmstudio", "base_url": cloud.url + "/v1", "model": "m"})["id"]
    reg2.assign_checked("executor", pid)
    cloud.status = 401
    with pytest.raises(TadamooError) as err:
        RoutedClient("executor", reg2, local, Ledger(tmp_path / "u2.json")).chat_completion(MSG)
    assert err.value.status == 401 and "provider says no" in str(err.value)


def test_the_daily_cap_stops_a_provider(world):
    cloud, local, reg, ledger = world
    pid = reg.add({"type": "openai_compat", "base_url": cloud.url + "/v1", "api_key": "k" * 12, "model": "m"})["id"]
    reg.assign_checked("relevance", pid)
    reg.set_cap(pid, 10)
    client = RoutedClient("relevance", reg, local, ledger)
    client.chat_completion(MSG)                            # 8 tokens
    client.chat_completion(MSG)                            # 16: now over
    n = len(cloud.requests)
    with pytest.raises(TadamooError) as err:
        client.chat_completion(MSG)
    assert len(cloud.requests) == n and local.calls == [] and err.value.status == 400      # over the cap: not called, and no other model by itself
    out = asking(client, [USE + LOCAL_ROUTE]).chat_completion(MSG)
    assert len(cloud.requests) == n and out["choices"][0]["message"]["content"] == "dal modello locale"


def test_this_server_as_a_provider_is_the_loaded_model(world):
    cloud, local, reg, ledger = world
    pid = reg.add({"type": "basalt"})["id"]
    reg.assign_checked("executor", pid)
    RoutedClient("executor", reg, local, ledger).chat_completion(MSG)
    assert len(local.calls) == 1 and cloud.requests == []


def test_the_anthropic_translation_alone():
    body = to_anthropic([{"role": "system", "content": "a"}, {"role": "system", "content": "b"}, {"role": "user", "content": "x"}, {"role": "user", "content": "y"}], None)
    assert body["system"] == "a\n\nb" and body["messages"] == [{"role": "user", "content": "x\n\ny"}] and "tools" not in body
    assert from_anthropic({"content": [{"type": "text", "text": "ok"}], "stop_reason": "max_tokens"})["choices"][0]["finish_reason"] == "length"


def test_this_server_takes_every_reasoning_level_llmswitch_offers():
    from tadamoo.llmswitch import reasoning
    from serve.frontend import effort_kwargs
    shown = {level: effort_kwargs(level) for level in reasoning.LEVELS}
    assert shown["none"] == {"enable_thinking": False} and shown["minimal"] == {"reasoning_effort": "minimal"}      # the dialect says what a template takes for minimal
    assert shown["low"] == {"reasoning_effort": "low"} and shown["medium"] == {"reasoning_effort": "medium"} and shown["high"] == {"reasoning_effort": "high"}
    assert shown["xhigh"] == shown["max"] == {"reasoning_effort": "max"}


def asking(client, answers):
    """The client with a person who gives these answers, in order, when a model did not answer; what they were asked is kept in `client.asked`."""
    client.asked, left = [], list(answers)

    def ask(payload):
        client.asked.append(payload)
        return left.pop(0)
    client.ask_handover = ask
    return client


def choices(question):
    return [o["value"] for o in question["options"]]


def two_providers(reg, cloud, other):
    """Provider A is where the executor is pointed and answers 403; B is next in the list and answers."""
    a, b = [reg.add({"type": "openai_compat", "name": n, "base_url": c.url + "/v1", "api_key": "k" * 12, "model": "m-" + n})["id"] for n, c in (("A", cloud), ("B", other))]
    reg.assign_checked("executor", a)
    reg.assign_checked("compaction", a)
    cloud.status = 403
    return a, b


class NothingLoaded:
    """The local engine with no model in it, and none that can be loaded."""

    def status(self):
        return {"loaded": False, "loading": False}

    def ensure(self, prov):
        raise TadamooError(503, "the model cannot be loaded")


def test_no_other_model_takes_a_call_by_itself_the_person_is_told_and_chooses(world):
    cloud, local, reg, ledger = world
    other = Cloud()
    try:
        a, b = two_providers(reg, cloud, other)
        with pytest.raises(TadamooError) as err:                                # nobody to ask (the server's own jobs, a run nobody watches): it stays where it was pointed
            RoutedClient("executor", reg, local, ledger, loader=NothingLoaded()).chat_completion(MSG)
        assert err.value.status == 403 and "provider says no" in str(err.value) and other.requests == [] and local.calls == []
        client = asking(RoutedClient("executor", reg, local, ledger, loader=NothingLoaded()), [STOP, MANUAL, LATER, LATER])
        with pytest.raises(TadamooError) as err:
            client.chat_completion(MSG)
        assert err.value.status == 400 and "you chose not to use another model: this request was not done" in str(err.value) and other.requests == []
        q = client.asked[0]
        assert q["mode"] == "confirm" and q["kind"] == "llm_handover" and choices(q) == [USE + b, RETRY, LATER, STOP, MANUAL]      # one button for each model that could take over, then the same model again
        assert q["options"][0]["name"] == "B: m-B"
        assert q["facts"] == {"from": "A: m-A", "why": "provider says no", "why_code": "", "function": "executor", "routes": [{"value": USE + b, "name": "B: m-B"}]}
        with pytest.raises(TadamooError) as err:                                # "I change it by hand": the task stops and says where
            client.chat_completion(MSG)
        assert err.value.status == 400 and "Models > Cloud & Local" in str(err.value) and len(client.asked) == 2
        now = [1000.0]
        reg.clock = lambda: now[0]
        with pytest.raises(TadamooError) as err:                                # "not now": the chosen model's own error, and no question for a while
            client.chat_completion(MSG)
        assert err.value.status == 403 and len(client.asked) == 3
        with pytest.raises(TadamooError):
            client.chat_completion(MSG)
        assert len(client.asked) == 3 and other.requests == []
        now[0] += 601
        with pytest.raises(TadamooError):
            client.chat_completion(MSG)
        assert len(client.asked) == 4                                           # later, it is asked again
    finally:
        other.close()


def test_the_person_can_ask_the_same_model_again_and_is_asked_again_when_it_fails_again(world):
    cloud, local, reg, ledger = world
    other = Cloud()
    try:
        a, b = two_providers(reg, cloud, other)
        client = asking(RoutedClient("executor", reg, local, ledger, loader=NothingLoaded()), [RETRY, RETRY])
        said = client.ask_handover

        def heal_after_the_second_answer(payload):
            answer = said(payload)
            if len(client.asked) == 2:
                cloud.status = 200                                              # the provider is back
            return answer
        client.ask_handover = heal_after_the_second_answer
        assert client.chat_completion(MSG)["choices"][0]["message"]["content"] == "Ciao dal cloud" and client.last_provider == a
        assert len(cloud.requests) == 3 and other.requests == []                # the same model was asked twice more, no other model was used
        assert len(client.asked) == 2 and RETRY in choices(client.asked[1]) and USE + b in choices(client.asked[1])
        client.chat_completion(MSG)
        assert len(client.asked) == 2                                           # it answered: nobody is asked again
    finally:
        other.close()


def test_the_model_picked_holds_for_the_conversation_and_its_side_jobs_and_the_chat_is_told_who_answers(world):
    cloud, local, reg, ledger = world
    other = Cloud()
    try:
        a, b = two_providers(reg, cloud, other)
        client, told = asking(RoutedClient("executor", reg, local, ledger, loader=NothingLoaded()), [USE + b]), []
        client.on_route = told.append
        assert client.chat_completion(MSG)["choices"][0]["message"]["content"] == "Ciao dal cloud" and client.last_provider == b
        client.chat_completion(MSG)
        assert len(client.asked) == 1 and len(other.requests) == 2 and len(cloud.requests) == 2      # the chosen provider is tried first each time
        assert told == [{"provider": b, "label": "B: m-B", "chosen": "A: m-A", "back": False, "why": "provider says no", "why_code": ""}]      # said once, not at every call
        RoutedClient("compaction", reg, local, ledger, loader=NothingLoaded()).chat_completion(MSG)   # a side job of the same conversation asks nobody and follows the choice
        assert len(other.requests) == 3
        cloud.status = 200                                                      # the chosen provider answers again
        client.chat_completion(MSG)
        assert told[-1] == {"provider": a, "label": "A: m-A", "chosen": "A: m-A", "back": True, "why": "", "why_code": ""} and len(told) == 2
        handover.reset()                                                        # another conversation: nothing is kept from this one
        with pytest.raises(TadamooError):
            cloud.status = 403
            RoutedClient("executor", reg, local, ledger, loader=NothingLoaded()).chat_completion(MSG)
        assert len(other.requests) == 3
    finally:
        other.close()


def test_the_others_are_offered_in_the_order_of_the_list_and_when_the_one_picked_fails_too_the_person_is_asked_again(world):
    cloud, local, reg, ledger = world
    second, third = Cloud(), Cloud()
    try:
        ids = [reg.add({"type": "openai_compat", "name": n, "base_url": c.url + "/v1", "api_key": "k" * 12, "model": "m"})["id"] for n, c in (("A", cloud), ("B", second), ("C", third))]

        def down(**kw):
            raise TadamooError(0, "the engine is down")
        local.chat_completion = down                                           # the executor is on the loaded model and it fails
        cloud.status = second.status = 500                                      # so do the first two providers
        client, seen = asking(RoutedClient("executor", reg, local, ledger), [USE + ids[0], USE + ids[2]]), []
        client.on_route = lambda info: seen.append(("route", info["label"], info["why_code"]))
        out = client.chat_completion(MSG, on_delta=lambda kind, text: seen.append((kind, text)))
        assert out["choices"][0]["message"]["content"] and (len(cloud.requests), len(second.requests), len(third.requests)) == (1, 0, 1)
        assert choices(client.asked[0]) == [USE + i for i in ids] + [RETRY, LATER, STOP, MANUAL] and client.asked[0]["facts"]["why_code"] == "unreachable"
        assert choices(client.asked[1]) == [USE + ids[1], USE + ids[2], RETRY, LATER, STOP, MANUAL]      # the one that failed is not offered as another model; it can be asked again
        assert seen[0] == ("route", "C: m", "unreachable") and seen[1][0] == "content" and [x[0] for x in seen].count("route") == 1      # who answers is said before its first words
        RoutedClient("executor", reg, local, ledger).chat_completion(MSG)       # the model picked holds in this process: nobody is asked
        assert (len(cloud.requests), len(second.requests), len(third.requests)) == (1, 0, 2)
        third.status = 500                                                      # it fails too and nobody can be asked: the chosen model's own error is raised
        with pytest.raises(TadamooError) as err:
            RoutedClient("executor", reg, local, ledger).chat_completion(MSG)
        assert err.value.status == 0 and "the engine is down" in str(err.value) and len(second.requests) == 0
    finally:
        second.close()
        third.close()


def test_the_loaded_model_is_one_of_the_choices_and_a_choice_that_is_not_offered_changes_nothing(world):
    cloud, local, reg, ledger = world
    other = Cloud()
    try:
        a, b = two_providers(reg, cloud, other)
        client = asking(RoutedClient("executor", reg, local, ledger), ["use:someone-else", USE + LOCAL_ROUTE])
        with pytest.raises(TadamooError) as err:
            client.chat_completion(MSG)
        assert err.value.status == 403 and local.calls == [] and other.requests == []      # an answer that is none of the buttons: nothing changes
        assert choices(client.asked[0]) == [USE + LOCAL_ROUTE, USE + b, RETRY, LATER, STOP, MANUAL] and client.asked[0]["options"][0]["name"] == ""
        assert client.chat_completion(MSG)["choices"][0]["message"]["content"] == "dal modello locale" and other.requests == []
        reg.set_primary(b)                                                      # the Primary model is a choice like the others, not a route taken by itself
        handover.reset()
        with pytest.raises(TadamooError):
            RoutedClient("executor", reg, local, ledger, loader=NothingLoaded()).chat_completion(MSG)
        assert other.requests == []
    finally:
        other.close()


def test_a_quick_job_goes_outside_this_pc_only_while_the_switch_for_that_is_on_whatever_the_conversation_picked(world):
    from tadamoo import side_uses
    cloud, local, reg, ledger = world
    pid = reg.add({"type": "openai_compat", "name": "A", "base_url": cloud.url + "/v1", "api_key": "k" * 12, "model": "m-A"})["id"]
    asking(RoutedClient("executor", reg, local, ledger, loader=NothingLoaded()), [USE + pid]).chat_completion(MSG)      # nothing is loaded here: the person picked A for the conversation
    quick = RoutedClient("technical", reg, local, ledger, loader=NothingLoaded())
    assert not side_uses.external_on() and len(cloud.requests) == 1
    with pytest.raises(TadamooError):
        quick.chat_completion(MSG)
    assert len(cloud.requests) == 1                                             # the quick job did not leave this PC
    side_uses.set_external(True)
    try:
        assert quick.chat_completion(MSG)["choices"][0]["message"]["content"] == "Ciao dal cloud" and len(cloud.requests) == 2
    finally:
        side_uses.set_external(False)


def test_with_no_model_loaded_the_person_is_told_so_and_offered_the_providers(world):
    cloud, local, reg, ledger = world
    pid = reg.add({"type": "openai_compat", "name": "A", "base_url": cloud.url + "/v1", "api_key": "k" * 12, "model": "m-A"})["id"]
    with pytest.raises(TadamooError) as err:
        RoutedClient("executor", reg, local, ledger, loader=NothingLoaded()).chat_completion(MSG)
    assert str(err.value) == "No model is loaded in the local engine" and cloud.requests == [] and local.calls == []
    client = asking(RoutedClient("executor", reg, local, ledger, loader=NothingLoaded()), [USE + pid])
    assert client.chat_completion(MSG)["choices"][0]["message"]["content"] == "Ciao dal cloud" and client.last_provider == pid
    assert client.asked[0]["facts"] == {"from": "", "why": "no model is loaded in it", "why_code": "no_model", "function": "executor", "routes": [{"value": USE + pid, "name": "A: m-A"}]}
    assert client.asked[0]["question"].startswith("The local engine did not answer: no model is loaded in it.")
