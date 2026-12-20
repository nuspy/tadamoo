"""The models on this PC that load when a prompt comes and unload by themselves when idle: the settings of a provider, the idle pass, the wake of a vLLM,
the `ttl` of LM Studio, the load of Basalt before a fall-back and the standby that a prompt ends. Nothing real is started or closed."""
import json
import sys
import threading
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from serve import local_power
from serve.engine.errors import EngineStarting
from serve.llm_api import LlmApi, LlmError
from serve.service import Service
from tadamoo.llm import client as llm_client, power
from tadamoo.llm.client import RoutedClient
from tadamoo.llm.credentials import FileCredentials
from tadamoo.llm.store import Ledger, SecureRegistry
from test_llm_client import MSG, Cloud, Local
from test_llm_primary import Loader


class Wakes(Loader):
    """A loader that can load: what a prompt asks of the Loader when the engine is off."""

    def ensure(self, route=None):
        self.ensured += 1
        self.loaded = True
        return "started"


class Vllm:
    """A vLLM on this PC's address: with or without the sleep endpoints, asleep or awake."""

    def __init__(self, sleep_mode=True):
        self.sleep_mode, self.asleep, self.calls = sleep_mode, False, []
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, body):
                raw = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                outer.calls.append(("GET", self.path))
                if self.path == "/health":
                    return self._send(200, {})
                if self.path == "/is_sleeping" and outer.sleep_mode:
                    return self._send(200, {"is_sleeping": outer.asleep})
                self._send(404, {})

            def do_POST(self):
                outer.calls.append(("POST", self.path))
                if not outer.sleep_mode:
                    return self._send(404, {})
                if self.path.startswith("/sleep"):
                    outer.asleep = True
                elif self.path == "/wake_up":
                    outer.asleep = False
                self._send(200, {})

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = "http://127.0.0.1:%d" % self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()


class Clock:
    def __init__(self):
        self.now = 1_800_000_000.0

    def __call__(self):
        return self.now


@pytest.fixture
def world(tmp_path):
    cloud, local = Cloud(), Local()
    reg = SecureRegistry(tmp_path / "p.json", credentials=FileCredentials(tmp_path / "c.json"))
    reg.local_hosts = ()
    clock = Clock()
    yield cloud, local, reg, Ledger(tmp_path / "u.json", clock=clock), clock
    cloud.close()


def test_the_settings_of_the_unload_are_kept_for_the_models_on_this_pc_only(world):
    cloud, _, reg, ledger, _ = world
    api = LlmApi(reg, ledger)
    lm = api.add_provider({"type": "lmstudio", "name": "LM", "base_url": cloud.url + "/v1", "model": "m", "auto_unload": True, "idle_minutes": 7})
    assert (lm["can_unload"], lm["auto_unload"], lm["idle_minutes"]) == (True, True, 7)
    got = api.update_provider(lm["id"], {"auto_unload": False, "idle_minutes": 20})
    assert (got["auto_unload"], got["idle_minutes"]) == (False, 20)
    vl = api.add_provider({"type": "vllm", "name": "V", "base_url": cloud.url + "/v1", "model": "m", "start_command": "start-vllm.cmd"})
    assert vl["start_command"] == "start-vllm.cmd"
    outside = api.add_provider({"type": "openai_compat", "name": "Cloud", "base_url": cloud.url + "/v1", "api_key": "k" * 12, "model": "m"})
    assert outside["can_unload"] is False
    with pytest.raises(LlmError):
        api.update_provider(outside["id"], {"auto_unload": True})
    with pytest.raises(LlmError):
        api.update_provider(lm["id"], {"idle_minutes": 0})
    with pytest.raises(LlmError):
        api.update_provider(lm["id"], {"idle_minutes": "soon"})


def test_the_time_a_provider_was_last_asked_survives_the_trimming_of_the_days(world):
    _, _, _, ledger, clock = world
    assert ledger.last_used("p") == 0
    ledger.touch("p")
    ledger.record("p", 10)
    assert ledger.last_used("p") == clock.now and ledger.used("p") == 10


def test_lm_studio_is_told_the_idle_seconds_with_every_request(world):
    cloud, local, reg, ledger, _ = world
    pid = reg.add({"type": "lmstudio", "name": "LM", "base_url": cloud.url + "/v1", "model": "m"})["id"]
    reg.assign_checked("chat", pid)
    RoutedClient("chat", reg, local, ledger, loader=Loader(loaded=True)).chat_completion(MSG)
    assert "ttl" not in cloud.requests[-1]["body"] and power.lmstudio_ttl(reg._find(reg.load(), pid)) is None
    reg.set_idle(pid, auto_unload=True, minutes=5)
    RoutedClient("chat", reg, local, ledger, loader=Loader(loaded=True)).chat_completion(MSG)
    assert cloud.requests[-1]["body"]["ttl"] == 300
    assert ledger.last_used(pid) > 0                                          # the call counts as use


def test_a_vllm_that_was_put_to_sleep_wakes_when_a_call_comes(world):
    _, _, reg, ledger, _ = world
    fake = Vllm()
    try:
        pid = reg.add({"type": "vllm", "name": "V", "base_url": fake.url + "/v1", "model": "m"})["id"]
        reg.set_idle(pid, auto_unload=True, minutes=5)
        fake.asleep = True
        power.before_call(reg._find(reg.load(), pid), ledger)
        assert fake.asleep is False and ("POST", "/wake_up") in fake.calls
    finally:
        fake.close()


def test_the_idle_pass_puts_a_vllm_to_sleep_or_closes_it_when_it_has_no_sleep_mode(world, monkeypatch):
    _, _, reg, ledger, clock = world
    ended = []
    monkeypatch.setattr(power, "close_listener", lambda port, name_has="vllm": ended.append(port) or [123])
    for sleep_mode in (True, False):
        fake = Vllm(sleep_mode)
        try:
            pid = reg.add({"type": "vllm", "name": f"V{sleep_mode}", "base_url": fake.url + "/v1", "model": "m"})["id"]
            reg.set_idle(pid, auto_unload=True, minutes=5)
            watch = local_power.Power(reg, ledger, types.SimpleNamespace(unload=lambda idle_for=None: "not loaded"), clock=clock, log=lambda text: None)
            ledger.touch(pid)
            clock.now += 4 * 60
            assert watch.check() == []                                           # not idle long enough
            clock.now += 2 * 60
            done = watch.check()
            assert done == (["vllm:asleep"] if sleep_mode else ["vllm:closed"])
            assert fake.asleep is sleep_mode and (ended == [] if sleep_mode else len(ended) == 1)
            reg.remove(pid)
        finally:
            fake.close()


def test_the_idle_pass_unloads_basalt_and_stops_llama_cpp_and_leaves_the_others(world):
    cloud, _, reg, ledger, clock = world
    seen = {}
    svc = types.SimpleNamespace(unload=lambda idle_for=None: seen.setdefault("idle_for", idle_for) and "unloaded")
    basalt = reg.add({"type": "basalt", "name": "Here"})["id"]
    llama = reg.add({"type": "llamacpp", "name": "Llama", "base_url": cloud.url + "/v1", "model": "m"})["id"]
    quiet = reg.add({"type": "lmstudio", "name": "LM", "base_url": cloud.url + "/v1", "model": "m"})["id"]
    for pid in (basalt, llama):
        reg.set_idle(pid, auto_unload=True, minutes=3)
    stopped = []
    mgr = types.SimpleNamespace(_alive=lambda: True, stop=lambda: stopped.append(1))
    watch = local_power.Power(reg, ledger, svc, llama=lambda: mgr, clock=clock, log=lambda text: None)
    ledger.touch(llama)
    clock.now += 2 * 60
    assert watch.check() == ["basalt:unloaded"] and stopped == [] and seen["idle_for"] == 180
    clock.now += 2 * 60
    assert "llamacpp:stopped" in watch.check() and stopped == [1]
    assert quiet not in [p["id"] for p in reg.load()["providers"] if p.get("auto_unload")]


def test_the_engine_unloads_by_itself_when_no_provider_of_this_server_is_in_the_list(world):
    _, _, reg, ledger, clock = world
    seen = []
    svc = types.SimpleNamespace(unload=lambda idle_for=None: seen.append(idle_for) or "unloaded")
    watch = local_power.Power(reg, ledger, svc, clock=clock, log=lambda text: None)
    assert watch.check() == ["basalt:unloaded"] and seen == [local_power.IDLE_DEFAULT_MINUTES * 60.0]
    here = reg.add({"type": "basalt", "name": "Here"})["id"]               # a provider of this server with the box off: its choice wins
    seen.clear()
    assert watch.check() == [] and seen == []
    reg.set_idle(here, auto_unload=True, minutes=3)
    assert watch.check() == ["basalt:unloaded"] and seen == [180.0]


def test_a_prompt_loads_basalt_when_it_is_the_primary_and_goes_to_the_cloud_when_it_is_not(world):
    cloud, local, reg, ledger, _ = world
    loader = Wakes(loaded=False)
    out = RoutedClient("relevance", reg, local, ledger, loader=loader).chat_completion(MSG)
    assert loader.ensured >= 1 and len(local.calls) == 1 and cloud.requests == []        # Basalt is the Primary model: it is loaded and answers
    other = Wakes(loaded=False)
    pid = reg.add({"type": "openai_compat", "name": "Cloud", "base_url": cloud.url + "/v1", "api_key": "k" * 12, "model": "m"})["id"]
    reg.set_primary(pid, default_for_new=True)                                           # the functions with no choice of their own follow it
    RoutedClient("relevance", reg, local, ledger, loader=other).chat_completion(MSG)
    assert other.ensured == 0 and len(cloud.requests) == 1                               # a provider outside the PC is the Primary model: the GPU stays free
    assert out["choices"][0]["message"]["content"]


def test_a_prompt_in_standby_loads_the_machine_default_only_for_a_local_chat(world, monkeypatch):
    _, _, reg, _, _ = world
    from serve import engine_host, loader_api
    svc = types.SimpleNamespace(standby=True, loaded=lambda: not svc.standby)
    steps = []
    monkeypatch.setattr(engine_host.HOST, "stop", lambda: steps.append("stop"))
    monkeypatch.setattr(loader_api, "sup_of", lambda s: types.SimpleNamespace(busy=lambda: False))
    monkeypatch.setattr(loader_api, "autoload", lambda s: steps.append("autoload") or setattr(svc, "standby", False) or {"status": "saved"})
    assert local_power.wake_default(svc, reg, wait_s=5, sleep=lambda s: None) is True and steps == ["stop", "autoload"]
    svc.standby, steps[:] = True, []
    pid = reg.add({"type": "openai_compat", "name": "Cloud", "base_url": "http://127.0.0.1:1/v1", "api_key": "k" * 12, "model": "m"})["id"]
    reg.set_primary(pid)
    assert local_power.wake_default(svc, reg, wait_s=5, sleep=lambda s: None) is False and steps == []         # the Primary model is outside: nothing loads


def test_the_service_in_standby_answers_a_request_only_when_the_wake_loaded_the_model():
    def service(wake, loaded):
        return types.SimpleNamespace(last_request_at=0, standby=True, standby_wake=wake, loaded=lambda: loaded, _vision_down=lambda: False, external_sleep=False,
                                     engine=types.SimpleNamespace(asleep=False), fifo=threading.Lock(), ensure_loaded=lambda: None)
    Service.load(service(lambda: True, True))
    with pytest.raises(EngineStarting):
        Service.load(service(lambda: False, False))
    with pytest.raises(EngineStarting):
        Service.load(service(None, False))
