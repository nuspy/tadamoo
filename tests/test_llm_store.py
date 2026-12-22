"""TaDaMoo's registry of providers: keys apart from the file, consent for the cloud, a copy of another registry, daily caps."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from tadamoo.llm.credentials import FileCredentials
from tadamoo.llm.store import Ledger, SecureRegistry, is_local


@pytest.fixture
def reg(tmp_path):
    return SecureRegistry(tmp_path / "llm_providers.json", credentials=FileCredentials(tmp_path / "creds.json"))


def test_a_key_is_kept_in_the_credential_store_and_never_in_the_registry_file(reg, tmp_path):
    prov = reg.add({"type": "openai", "api_key": "sk-secret-123456", "model": "gpt-x"})
    text = (tmp_path / "llm_providers.json").read_text(encoding="utf-8")
    assert "sk-secret-123456" not in text and "key_ref" in text
    assert reg.load()["providers"][0]["api_key"] == "sk-secret-123456"               # it comes back for the one who calls
    assert reg.public()["providers"][0]["has_key"] is True and "sk-secret" not in json.dumps(reg.public())
    reg.update(prov["id"], {"api_key": "sk-rotated-999999"})
    assert "sk-rotated" not in (tmp_path / "llm_providers.json").read_text(encoding="utf-8")
    assert reg.endpoint_for("chat") is None                                            # not assigned yet
    reg.assign("chat", prov["id"])
    assert reg.endpoint_for("chat", carica=False)[1] == "sk-rotated-999999"
    ref = f"{prov['id']}/api_key"
    assert reg.credentials.read(ref) == "sk-rotated-999999"
    reg.remove(prov["id"])
    assert reg.credentials.read(ref) == ""                                             # the secret went with the provider


def test_the_oauth_tokens_are_kept_apart_too(reg, tmp_path):
    prov = reg.add({"type": "openai"})
    data = reg.load()
    data["providers"][0]["oauth"] = {"access_token": "tok-aaa", "refresh_token": "tok-bbb", "account": "me@example.com"}
    reg.save(data)
    text = (tmp_path / "llm_providers.json").read_text(encoding="utf-8")
    assert "tok-aaa" not in text and "tok-bbb" not in text and "me@example.com" in text
    assert reg.load()["providers"][0]["oauth"]["refresh_token"] == "tok-bbb"


def test_personal_data_does_not_go_to_a_cloud_provider_without_a_yes_for_that_function(reg):
    cloud = reg.add({"type": "openai", "api_key": "k" * 20})["id"]
    ok, why = reg.check("executor", cloud)
    assert not ok and "outside this PC" in why and "Executor" in why
    with pytest.raises(ValueError, match="say yes"):
        reg.assign_checked("executor", cloud)
    assert reg.assign_checked("relevance", cloud)["relevance"] == cloud                 # not personal data: fine
    reg.set_consent("executor", True)
    assert reg.assign_checked("executor", cloud)["executor"] == cloud
    reg.set_consent("executor", False)
    assert not reg.check("executor", cloud)[0]                                         # the yes can be taken back
    local = reg.add({"type": "lmstudio"})["id"]
    assert reg.check("executor", local)[0] and reg.check("executor", None)[0]


def test_the_two_models_of_a_self_proposed_change_are_functions_with_their_own_route(reg):
    author = reg.add({"type": "openai", "api_key": "k" * 20, "model": "writer"})["id"]
    judge = reg.add({"type": "openai", "api_key": "j" * 20, "model": "checker"})["id"]
    for function in ("self_author", "self_judge"):
        assert reg.check(function, None)[0]                                             # with no choice: the model of this PC
        assert "say yes" in reg.check(function, author)[1]                              # what a conversation met is personal data
        reg.set_consent(function, True)
    reg.assign_checked("self_author", author)
    reg.assign_checked("self_judge", judge)
    assert reg.endpoint_for("self_author", carica=False)[1] == "k" * 20 and reg.endpoint_for("self_judge", carica=False)[1] == "j" * 20
    assert reg.chosen("self_author") != reg.chosen("self_judge")
    cli = reg.add({"type": "claude_cli"})["id"]
    assert "cannot hold a conversation" in reg.check("self_author", cli)[1]            # the author reads the code with tools
    assert reg.check("self_judge", cli)[0]                                              # the judge only writes its verdict


def test_what_a_provider_cannot_do_is_said_before_it_is_chosen(reg):
    jev = reg.add({"type": "jev", "api_key": "k" * 20})["id"]
    cli = reg.add({"type": "claude_cli"})["id"]
    reg.set_consent("router", True)
    assert "cannot hold a conversation" in reg.check("chat", jev)[1]
    assert "cannot hold a conversation" in reg.check("executor", cli)[1]               # a command-line agent has no tool loop
    assert "say yes" in reg.check("compaction", cli)[1]                                  # text work is fine for it, once the person agrees
    reg.set_consent("compaction", True)
    assert reg.check("compaction", cli)[0]
    assert reg.check("router", jev)[0] and reg.check("relevance", jev)[0]               # Jev judges
    assert not reg.check("router", "missing")[0]


def test_a_failing_cloud_route_falls_back_only_to_a_route_that_is_as_local_or_more(reg):
    cloud = reg.add({"type": "openai", "api_key": "k" * 20})["id"]
    local = reg.add({"type": "basalt"})["id"]
    reg.set_consent("chat", True)
    reg.assign_checked("chat", cloud)
    assert reg.fallback_chain("chat") == [cloud, None]                                  # then the loaded model
    reg.assign_checked("chat", local)
    assert reg.fallback_chain("chat") == [local]
    assert reg.fallback_chain("eval") == [None]


def test_another_registry_is_copied_once_and_nothing_stays_linked(reg, tmp_path):
    other = tmp_path / "shared" / "llm_providers.json"
    other.parent.mkdir()
    other.write_text(json.dumps({"providers": [{"id": "zai", "type": "zai_coding", "name": "Z.AI", "api_key": "zz-key-123456", "model": "glm"},
                                               {"id": "weird", "type": "no_such_type"}],
                                 "assignments": {"chat": "zai", "copilot": "zai"}}), encoding="utf-8")
    assert reg.import_shared(other) == {"imported": 1, "already": False}
    assert reg.import_shared(other) == {"imported": 0, "already": True}                # once
    loaded = reg.load()
    assert [p["id"] for p in loaded["providers"]] == ["zai"] and loaded["assignments"] == {"chat": "zai"}   # a consumer TaDaMoo has not is left out
    assert "zz-key" not in (tmp_path / "llm_providers.json").read_text(encoding="utf-8")               # the copied key went to the store
    other.write_text("{}", encoding="utf-8")
    assert reg.load()["providers"][0]["api_key"] == "zz-key-123456"                    # the source can change or go


def test_the_daily_cap_counts_tokens_and_starts_again_tomorrow(reg, tmp_path):
    now = [1_800_000_000.0]
    ledger = Ledger(tmp_path / "usage.json", clock=lambda: now[0])
    pid = reg.add({"type": "openai", "api_key": "k" * 20})["id"]
    reg.set_cap(pid, 1000)
    prov = reg.load()["providers"][0]
    assert ledger.over_cap(prov) is None
    ledger.record(pid, 600)
    ledger.record(pid, 400)
    assert "1000 tokens" in ledger.over_cap(prov) and ledger.used(pid) == 1000
    now[0] += 86400
    assert ledger.over_cap(prov) is None
    reg.set_cap(pid, 0)
    assert "daily_token_cap" not in reg.load()["providers"][0]


def test_what_is_on_this_pc_is_known():
    assert is_local(None) and is_local({"type": "lmstudio"}) and is_local({"type": "basalt"})
    assert is_local({"type": "openai_compat", "base_url": "http://127.0.0.1:9000/v1"})
    assert not is_local({"type": "openai"}) and not is_local({"type": "openai_compat", "base_url": "https://llm.example.com/v1"})


def test_a_swap_sends_the_functions_of_the_loaded_model_to_one_provider_and_is_never_saved(reg, tmp_path):
    here = reg.add({"type": "basalt"})
    cloud = reg.add({"type": "zai_coding", "api_key": "zk-123456789012"})
    other = reg.add({"type": "openai", "api_key": "sk-123456789012"})
    reg.assign("executor", here["id"])
    reg.assign("planner", other["id"])
    reg.begin_swap(cloud["id"])
    got = reg.load()["assignments"]
    assert got.get("chat") == cloud["id"] and got.get("executor") == cloud["id"] and got.get("council:critic") == cloud["id"]   # none, or the loaded model
    assert got.get("planner") == other["id"] and got.get("not-a-function") is None                                              # a chosen provider stays
    assert reg.fallback_chain("chat")[0] == cloud["id"] and reg.provider_for("chat")["id"] == cloud["id"]
    reg.assign("chat", None)                                                                                                       # a save during the swap
    assert cloud["id"] not in (tmp_path / "llm_providers.json").read_text(encoding="utf-8").split('"assignments"')[1]
    reg.end_swap()
    assert reg.load()["assignments"].get("chat") is None and reg.load()["assignments"].get("executor") == here["id"] and reg.swap() is None


def test_a_swap_needs_a_provider_that_exists_and_can_chat(reg):
    judge = reg.add({"type": "jev", "api_key": "jk-123456789012"})
    with pytest.raises(ValueError, match="no provider"):
        reg.begin_swap("nope")
    with pytest.raises(ValueError, match="cannot hold a conversation"):
        reg.begin_swap(judge["id"])
    assert reg.swap() is None


def test_a_swap_is_seen_by_another_process_and_lapses_when_it_is_not_renewed(reg, tmp_path):
    cloud = reg.add({"type": "zai_coding", "api_key": "zk-123456789012"})
    session = SecureRegistry(tmp_path / "llm_providers.json", credentials=FileCredentials(tmp_path / "creds.json"))      # an agent session reads the same files
    now = [1000.0]
    reg.clock = session.clock = lambda: now[0]
    reg.begin_swap(cloud["id"])
    assert session.load()["assignments"].get("chat") == cloud["id"] and session.swap()["name"]
    now[0] += reg.SWAP_HOLD_S - 1
    assert reg.touch_swap() and session.load()["assignments"].get("chat") == cloud["id"]
    now[0] += reg.SWAP_HOLD_S + 1
    assert session.load()["assignments"].get("chat") is None and session.swap() is None and reg.touch_swap() is False


def test_while_a_swap_lasts_its_provider_is_allowed_for_every_function_without_the_consent_and_not_after(reg):
    cloud = reg.add({"type": "zai_coding", "api_key": "zk-123456789012"})
    ok, why = reg.check("executor", cloud["id"])
    assert not ok and "say yes" in why
    reg.begin_swap(cloud["id"])
    assert reg.check("executor", cloud["id"]) == (True, "") and reg.check("chat", cloud["id"]) == (True, "")
    reg.end_swap()
    assert not reg.check("executor", cloud["id"])[0]


def test_a_swap_reaches_the_callers_even_when_nothing_was_assigned(reg):
    cloud = reg.add({"type": "zai_coding", "api_key": "zk-123456789012"})
    reg.begin_swap(cloud["id"])
    data = reg.load()
    assert (data.get("assignments") or {}).get("executor") == cloud["id"] and reg.fallback_chain("executor")[0] == cloud["id"]
    assert reg.endpoint_for("executor", carica=False) is not None


def test_the_providers_are_put_in_the_order_given_and_only_exactly_as_they_are(reg):
    a = reg.add({"type": "openai_compat", "name": "A", "base_url": "https://a.example/v1", "api_key": "k" * 12, "model": "m"})["id"]
    b = reg.add({"type": "openai_compat", "name": "B", "base_url": "https://b.example/v1", "api_key": "k" * 12, "model": "m"})["id"]
    c = reg.add({"type": "openai_compat", "name": "C", "base_url": "https://c.example/v1", "api_key": "k" * 12, "model": "m"})["id"]
    assert [p["id"] for p in reg.load()["providers"]] == [a, b, c]
    reg.reorder([c, a, b])
    assert [p["id"] for p in reg.load()["providers"]] == [c, a, b]
    for bad in ([a, b], [a, b, c, c], [a, b, "nope"], "abc", [a, b, 3], None):
        with pytest.raises(ValueError):
            reg.reorder(bad)
    assert [p["id"] for p in reg.load()["providers"]] == [c, a, b]               # a refused order changes nothing
    assert reg.failover_chain("executor") == [None, c, a, b]                     # the loaded model, then the providers in the list's order
    reg.assign_checked("eval", a)
    assert reg.failover_chain("eval")[:2] == [a, None] and reg.failover_chain("eval")[2:] == [c, b]


def test_a_usage_write_the_system_refuses_for_a_moment_is_tried_again_and_each_writer_has_its_own_temporary_file(tmp_path, monkeypatch):
    import json as _json
    import os as _os
    import threading as _threading
    from tadamoo.llm.store import Ledger
    real, refused = _os.replace, []

    def flaky(src, dst):
        if len(refused) < 2:
            refused.append(src)
            raise PermissionError(5, "Access is denied")
        return real(src, dst)
    monkeypatch.setattr(_os, "replace", flaky)
    Ledger(tmp_path / "llm_usage.json").record("p", 5)
    assert len(refused) == 2 and _json.loads((tmp_path / "llm_usage.json").read_text(encoding="utf-8"))
    monkeypatch.setattr(_os, "replace", real)
    errors = []

    def writer(n):
        try:
            for _ in range(40):
                Ledger(tmp_path / "llm_usage.json").touch(f"p{n}")                # a Ledger of its own each, as programs have
        except Exception as e:                                                       # noqa: BLE001
            errors.append(e)
    threads = [_threading.Thread(target=writer, args=(n,)) for n in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == [] and isinstance(_json.loads((tmp_path / "llm_usage.json").read_text(encoding="utf-8")), dict)
    assert [p.name for p in tmp_path.iterdir()] == ["llm_usage.json"]               # no temporary file left behind
