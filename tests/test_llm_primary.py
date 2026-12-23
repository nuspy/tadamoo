"""The Primary model, what happens when no model is loaded, and the provider form's list of models and test request."""
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from serve.llm_api import LlmApi, LlmError
from tadamoo.client import TadamooError
from tadamoo.llm.client import USE, RoutedClient
from tadamoo.llm.credentials import FileCredentials
from tadamoo.llm.store import PRIMARY, Ledger, SecureRegistry
from tadamoo.llm.usage import UsageLog
from test_llm_client import MSG, Cloud, Local, asking


class Loader:
    """What `QwenLoader` says about the local engine: loaded or not."""

    def __init__(self, loaded):
        self.loaded, self.ensured = loaded, 0

    def status(self):
        return {"loaded": self.loaded, "loading": False}

    def ensure(self, route=None):
        self.ensured += 1
        if not self.loaded:
            raise TadamooError(409, "the model did not finish loading in time")
        return "loaded"


class Listing:
    """A provider's address on this PC: it lists models like OpenAI or Anthropic and answers one minimal chat request."""

    def __init__(self):
        self.seen, self.fail = [], 0
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, body):
                raw = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                outer.seen.append(("GET", self.path, {k.lower(): v for k, v in self.headers.items()}, None))
                if outer.fail:
                    return self._send(outer.fail, {"error": {"message": "bad key sk-secret-123456"}})
                if self.path.startswith("/anthropic/v1/models"):
                    return self._send(200, {"data": [{"id": "claude-a", "display_name": "Claude A"}]})
                self._send(200, {"data": [{"id": "model-b"}, {"id": "model-a"}]})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                outer.seen.append(("POST", self.path, {k.lower(): v for k, v in self.headers.items()}, body))
                if outer.fail:
                    return self._send(outer.fail, {"error": {"message": "model not found"}})
                self._send(200, {"choices": [{"message": {"content": "OK"}}], "content": [{"type": "text", "text": "OK"}]})

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = "http://127.0.0.1:%d" % self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


@pytest.fixture
def world(tmp_path):
    cloud, local = Cloud(), Local()
    reg = SecureRegistry(tmp_path / "p.json", credentials=FileCredentials(tmp_path / "c.json"))
    reg.local_hosts = ()
    yield cloud, local, reg, Ledger(tmp_path / "u.json")
    cloud.close()


@pytest.fixture
def listing():
    fake = Listing()
    yield fake
    fake.close()


def provider(reg, cloud, name, model="m"):
    pid = reg.add({"type": "openai_compat", "name": name, "base_url": cloud.url + "/v1", "api_key": "k" * 12, "model": model})["id"]
    return pid


# -- the Primary model ---------------------------------------------------------------------------------------

def test_a_function_on_the_primary_model_follows_it_at_the_moment_of_the_call(world):
    cloud, local, reg, ledger = world
    pid = provider(reg, cloud, "Subscription")
    reg.assign_checked("relevance", PRIMARY)
    client = RoutedClient("relevance", reg, local, ledger)
    client.chat_completion(MSG)
    assert len(local.calls) == 1 and cloud.requests == []                    # the Primary model is the local engine: it answers
    reg.set_primary(pid)                                                      # nothing else changes
    out = client.chat_completion(MSG)
    assert out["choices"][0]["message"]["content"] == "Ciao dal cloud" and len(local.calls) == 1 and len(cloud.requests) == 1
    reg.set_primary("")
    client.chat_completion(MSG)
    assert len(local.calls) == 2 and len(cloud.requests) == 1
    assert reg.chosen("relevance") == PRIMARY                                 # the choice itself was never rewritten


def test_a_function_on_the_primary_model_goes_to_the_provider_it_follows_with_nothing_else_asked(world):
    cloud, local, reg, ledger = world
    pid = reg.add({"type": "openai_compat", "base_url": cloud.url + "/v1", "api_key": "k" * 12, "model": "m"})["id"]
    reg.assign_checked("executor", PRIMARY)
    reg.set_primary(pid)
    assert reg.check("executor", PRIMARY) == (True, "")
    RoutedClient("executor", reg, local, ledger).chat_completion(MSG)
    assert len(cloud.requests) == 1 and local.calls == []


def test_removing_the_primary_provider_puts_the_primary_model_back_on_the_local_engine(world):
    cloud, local, reg, ledger = world
    pid = provider(reg, cloud, "Gone soon")
    reg.set_primary(pid)
    assert reg.primary() == pid
    reg.remove(pid)
    assert reg.primary() == ""
    with pytest.raises(KeyError):
        reg.set_primary("ghost")


def test_a_function_with_no_choice_follows_the_primary_model_and_the_local_engine_stays_a_choice(world):
    cloud, local, reg, ledger = world
    pid = provider(reg, cloud, "Subscription")
    reg.set_primary(pid)
    assert reg.load()["assignments"].get("memory") == pid and reg.chosen("memory") == PRIMARY             # no choice made: follows
    reg.assign_checked("memory", None)                                        # "From Local Engine" chosen by hand
    assert reg.load()["assignments"].get("memory") is None and reg.chosen("memory") == ""
    assert reg.load()["assignments"].get("chat") == pid                       # the others still follow
    assert reg.load()["assignments"].get("relevance") is None and reg.chosen("relevance") == ""          # a function that judges has its engines: with none, the loaded model
    reg.set_primary("")
    assert reg.load()["assignments"].get("chat") is None                      # the Primary model is the local engine: so are they


# -- no model loaded ----------------------------------------------------------------------------------------

def test_with_no_model_loaded_a_function_on_the_local_engine_does_not_go_to_the_primary_provider_by_itself(world):
    cloud, local, reg, ledger = world
    first = provider(reg, cloud, "First")
    second = provider(reg, cloud, "Second")
    reg.set_primary(second)
    reg.assign_checked("relevance", None)                                     # the local engine, chosen by hand
    loader = Loader(loaded=False)
    with pytest.raises(TadamooError) as err:
        RoutedClient("relevance", reg, local, ledger, loader=loader).chat_completion(MSG)
    assert str(err.value) == "No model is loaded in the local engine" and cloud.requests == [] and local.calls == [] and loader.ensured == 0
    client = asking(RoutedClient("relevance", reg, local, ledger, loader=loader), [USE + second])
    assert client.chat_completion(MSG)["choices"][0]["message"]["content"] == "Ciao dal cloud" and len(cloud.requests) == 1
    assert [o["value"] for o in client.asked[0]["options"]][:2] == [USE + first, USE + second]      # the providers, in the order of the list
    assert reg.resolve_route("relevance") == (None, "local")                    # where it is pointed does not change


def test_the_providers_offered_are_the_ones_of_the_list(world):
    cloud, local, reg, ledger = world
    outside = reg.add({"type": "openai_compat", "name": "Outside", "base_url": cloud.url + "/v1", "api_key": "k" * 12, "model": "m"})["id"]
    reg.add({"type": "openai_compat", "name": "Second", "base_url": cloud.url + "/v1", "api_key": "k" * 12, "model": "m"})
    loader = Loader(loaded=False)
    client = asking(RoutedClient("planner", reg, local, ledger, loader=loader), [USE + outside])
    client.chat_completion(MSG)                                                # no model is loaded: the person is asked, and the provider chosen answers
    assert len(client.asked) == 1 and len(cloud.requests) == 1


def test_an_empty_local_engine_is_loaded_and_answers_and_nothing_falls_back(world):
    cloud, local, reg, ledger = world
    provider(reg, cloud, "Subscription")

    class Loads(Loader):
        def ensure(self, route=None):
            self.ensured += 1
            self.loaded = True                                               # the Machine Default, loaded for this call
            return "started"

    loader = Loads(loaded=False)
    RoutedClient("executor", reg, local, ledger, loader=loader).chat_completion(MSG)
    assert len(local.calls) == 1 and cloud.requests == [] and loader.ensured >= 1


def test_with_no_provider_at_all_the_error_says_so_in_plain_words(world):
    cloud, local, reg, ledger = world

    class Dead(Local):
        def chat_completion(self, **kw):
            raise TadamooError(0, "cannot reach the server")
    with pytest.raises(TadamooError) as err:
        RoutedClient("chat", reg, Dead(), ledger, loader=Loader(loaded=False)).chat_completion(MSG)
    assert str(err.value) == "No model is loaded in the local engine"


def test_a_model_that_is_loaded_is_used_and_nothing_falls_back(world):
    cloud, local, reg, ledger = world
    provider(reg, cloud, "Unused")
    RoutedClient("relevance", reg, local, ledger, loader=Loader(loaded=True)).chat_completion(MSG)
    assert len(local.calls) == 1 and cloud.requests == []


# -- what the page is told ---------------------------------------------------------------------------------------

def test_the_page_is_told_where_every_function_is_pointed_and_an_empty_engine_changes_nothing(world):
    cloud, local, reg, ledger = world
    pid = provider(reg, cloud, "Subscription", model="big-1")
    api = LlmApi(reg, ledger)
    state = {"loaded": True, "model": "Qwen-X"}
    api.local_status = lambda: dict(state)
    view = api.overview()
    assert view["primary"]["id"] == "" and view["primary"]["options"] == [{"id": pid, "label": "Subscription: big-1", "type": "openai_compat"}]
    assert next(f for f in view["functions"] if f["id"] == "chat")["now"]["label"] == "Qwen-X" and "fallbacks" not in view
    api.set_primary({"primary": pid})
    api.registry.assign_checked("relevance", PRIMARY)
    view = api.overview()
    row = next(f for f in view["functions"] if f["id"] == "relevance")
    assert row["provider"] == PRIMARY and row["now"] == {"provider": pid, "via": "primary", "label": "Subscription: big-1", "local_loaded": True}
    state["loaded"] = False
    chat = next(f for f in api.overview()["functions"] if f["id"] == "chat")["now"]
    assert (chat["provider"], chat["via"], chat["local_loaded"]) == (pid, "primary", False)    # no choice made: it follows the Primary model, loaded or not
    assert api.answering()["chat"] == chat and "fallbacks" not in api.answering()
    api.registry.assign_checked("relevance", None)
    chat = next(f for f in api.overview()["functions"] if f["id"] == "relevance")["now"]
    assert (chat["provider"], chat["via"], chat["local_loaded"]) == ("", "local", False)      # on the local engine by choice, empty now: no other model is shown in its place
    with pytest.raises(LlmError):
        api.set_primary({"primary": "ghost"})


def test_with_the_local_engine_as_main_model_an_empty_engine_is_still_what_answers(world):
    cloud, local, reg, ledger = world
    provider(reg, cloud, "Subscription", model="big-1")
    api = LlmApi(reg, ledger)
    api.local_status = lambda: {"loaded": False, "model": ""}
    assert api.answering()["chat"]["provider"] == "" and api.answering()["chat"]["via"] == "local"      # the call loads the Machine Default


def test_the_bar_is_told_who_really_answered_the_last_call_of_a_conversation(world, tmp_path):
    cloud, local, reg, ledger = world
    chosen, other = provider(reg, cloud, "Chosen", model="c-1"), provider(reg, cloud, "Other", model="o-1")
    reg.set_primary(chosen)
    now = [round(reg.path.stat().st_mtime) + 10.0]
    api, log = LlmApi(reg, ledger), UsageLog(tmp_path / "usage.jsonl", clock=lambda: now[0])
    api.local_status = lambda: {"loaded": False, "model": ""}
    assert api.answering()["last"] is None                                     # a test, or a server with no log: nothing is said
    api.usage = log
    assert api.answering()["last"] is None                                     # nothing recorded yet
    log.record(chosen, "Chosen", "c-1", "executor", 10, 2)
    assert api.answering()["chat"]["label"] == "Chosen: c-1" and api.answering()["last"] is None      # the chosen route answered: the bar already names it
    now[0] += 1
    log.record(other, "Other", "o-1", "executor", 10, 2)                       # the person said yes to another provider, and it answered
    assert api.answering()["last"] == {"provider": other, "label": "Other: o-1", "t": now[0], "function": "executor"}
    now[0] += 1
    log.record(other, "Other", "o-1", "memory", 10, 2)                         # a side job is not the conversation's model
    assert api.answering()["last"]["label"] == "Other: o-1" and api.answering()["last"]["function"] == "executor"
    now[0] += 1
    log.record("local", "Local engine", "Qwen-X", "", 10, 2)                   # a job of the server itself on the local engine says nothing about the conversations
    assert api.answering()["last"]["label"] == "Other: o-1"
    now[0] += 1
    log.record("local", "Local engine", "Qwen-X", "", 10, 2, session="s1")     # the local engine answered a conversation after it: recorded without its function
    assert api.answering()["last"] is None
    now[0] += 1
    log.record(other, "Other", "o-1", "executor", 10, 2)
    assert api.answering()["last"]["label"] == "Other: o-1"
    os.utime(reg.path, (now[0] + 5, now[0] + 5))                               # the choices were saved after that answer: the bar shows the choice alone
    assert api.answering()["chat"]["label"] == "Chosen: c-1" and api.answering()["last"] is None


# -- the list of models and the test request ------------------------------------------------------------------------

def test_the_models_are_listed_with_the_address_and_key_of_the_form_or_the_saved_key(tmp_path, listing):
    reg = SecureRegistry(tmp_path / "p.json", credentials=FileCredentials(tmp_path / "c.json"))
    api = LlmApi(reg, Ledger(tmp_path / "u.json"))
    out = api.models({"type": "openai_compat", "base_url": listing.url + "/v1", "api_key": "sk-form-123456"})
    assert [m["id"] for m in out["models"]] == ["model-b", "model-a"]
    method, path, headers, _ = listing.seen[-1]
    assert (method, path) == ("GET", "/v1/models") and headers["authorization"] == "Bearer sk-form-123456"
    assert reg.load()["providers"] == []                                       # nothing was saved
    saved = reg.add({"type": "openai_compat", "base_url": listing.url + "/v1", "api_key": "sk-saved-123456", "model": "m"})["id"]
    api.models({"type": "openai_compat", "id": saved, "api_key": ""})           # the key field left empty: the saved key is used
    assert listing.seen[-1][2]["authorization"] == "Bearer sk-saved-123456"
    out = api.models({"type": "claude", "base_url": listing.url + "/anthropic/v1", "api_key": "sk-ant-123456"})
    assert out["models"] == [{"id": "claude-a", "label": "Claude A"}] and listing.seen[-1][2]["x-api-key"] == "sk-ant-123456"


def test_a_failed_listing_says_why_and_never_repeats_the_key(tmp_path, listing):
    api = LlmApi(SecureRegistry(tmp_path / "p.json", credentials=FileCredentials(tmp_path / "c.json")), Ledger(tmp_path / "u.json"))
    listing.fail = 401
    with pytest.raises(LlmError) as err:
        api.models({"type": "openai_compat", "base_url": listing.url + "/v1", "api_key": "sk-secret-123456"})
    assert "HTTP 401" in str(err.value) and "sk-secret-123456" not in str(err.value) and "***" in str(err.value)
    with pytest.raises(LlmError):
        api.models({"type": "not_a_kind"})


def test_the_form_test_sends_one_small_request_with_the_form_values_and_saves_nothing(tmp_path, listing):
    reg = SecureRegistry(tmp_path / "p.json", credentials=FileCredentials(tmp_path / "c.json"))
    api = LlmApi(reg, Ledger(tmp_path / "u.json"))
    out = api.try_form({"type": "openai_compat", "base_url": listing.url + "/v1", "api_key": "sk-form-123456", "model": "model-a"})
    method, path, headers, body = listing.seen[-1]
    assert out["ok"] is True and isinstance(out["ms"], int)
    assert (method, path) == ("POST", "/v1/chat/completions") and body["model"] == "model-a" and body["max_tokens"] <= 16
    assert headers["authorization"] == "Bearer sk-form-123456" and reg.load()["providers"] == []
    listing.fail = 404
    bad = api.try_form({"type": "openai_compat", "base_url": listing.url + "/v1", "api_key": "sk-form-123456", "model": "nope"})
    assert bad["ok"] is False and bad["error"] == "HTTP 404: model not found"
    anth = api.try_form({"type": "claude", "base_url": listing.url + "/anthropic/v1", "api_key": "sk-ant-123456", "model": "claude-a"})
    assert anth["ok"] is False                                                  # (the fake answers 404 now) the provider's own words come back
    listing.fail = 0
    assert api.try_form({"type": "claude", "base_url": listing.url + "/anthropic/v1", "api_key": "sk-ant-123456", "model": "claude-a"})["ok"] is True
    assert listing.seen[-1][1] == "/anthropic/v1/messages" and listing.seen[-1][2]["x-api-key"] == "sk-ant-123456"


def test_the_primary_model_and_the_order_survive_a_new_registry_on_the_same_file(tmp_path):
    """The choice is written to the file at once, so a later start of the server (or any other session) reads the same Primary and order."""
    cred = FileCredentials(tmp_path / "c.json")
    reg = SecureRegistry(tmp_path / "p.json", credentials=cred)
    ids = [reg.add({"type": "openai_compat", "name": n, "base_url": "http://127.0.0.1:9/v1", "api_key": "k" * 12, "model": "m"})["id"] for n in ("A", "B", "C")]
    reg.set_primary(ids[1])
    reg.reorder([ids[2], ids[0], ids[1]])
    again = SecureRegistry(tmp_path / "p.json", credentials=cred)
    assert again.primary() == ids[1]
    assert [p["id"] for p in again.load()["providers"]] == [ids[2], ids[0], ids[1]]
    again.reorder([ids[0], ids[1], ids[2]])
    assert again.primary() == ids[1]                                        # a new order does not move the Primary


def test_a_function_with_no_choice_goes_to_the_primary_provider_and_nobody_is_asked(world):
    cloud, local, reg, ledger = world
    pid = provider(reg, cloud, "DeepSeek")
    reg.set_primary(pid)                                                       # nothing else is set: no local engine, nothing loaded
    client = RoutedClient("chat", reg, local, ledger)
    client.chat_completion(MSG)
    assert len(cloud.requests) == 1 and local.calls == [] and client.last_provider == pid
