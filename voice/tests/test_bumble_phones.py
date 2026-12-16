"""The phones a radio knows: the ones paired with it (its keys file), the one on the line, the names they gave, and which one it calls when none has connected.
No radio and no phone: the class is built without being started."""
import json

from callbridge.bumble_phone import BumblePhone

A, B, C = "C4:77:64:98:A9:0C", "AA:BB:CC:DD:EE:01", "AA:BB:CC:DD:EE:02"


def radio(tmp_path, bonded=(A,), peer="", names=None):
    keys = tmp_path / "bluetooth" / "keys.json"
    keys.parent.mkdir(parents=True)
    keys.write_text(json.dumps({"tadamoo": {f"{a}/P": {"link_key": {}} for a in bonded}}), encoding="utf-8")
    if names:
        (keys.parent / "phones.json").write_text(json.dumps(names), encoding="utf-8")
    return BumblePhone("usb:0bda:8771", "realtek", "", str(keys), "TaDaMoo", peer)


def test_the_paired_phones_are_read_from_the_keys_file(tmp_path):
    assert radio(tmp_path, (A, B)).bonded() == [A, B]


def test_no_keys_file_means_no_phones(tmp_path):
    r = BumblePhone("usb:0bda:8771", "realtek", "", str(tmp_path / "nothing" / "keys.json"))
    assert r.bonded() == [] and r.phones() == [] and r._targets() == []
    assert BumblePhone("usb:0bda:8771", "realtek").bonded() == []


def test_an_automatic_radio_calls_the_paired_phones_the_last_one_first(tmp_path):
    r = radio(tmp_path, (A, B, C))
    assert r._targets() == [A, B, C]
    r._last = C
    assert r._targets() == [C, A, B]
    r._last = "FF:FF:FF:FF:FF:FF"                                      # a phone that is no longer paired is not called
    assert r._targets() == [A, B, C]


def test_a_chosen_phone_is_the_only_one_called(tmp_path):
    r = radio(tmp_path, (A, B), peer=B.lower())
    assert r._targets() == [B]


def test_the_list_has_the_phone_on_the_line_first_with_the_names_known(tmp_path):
    r = radio(tmp_path, (A, B), names={A: "Galaxy di Andrea"})
    r.phone, r._slc_up = {"address": B, "name": "Pixel nuovo"}, True
    r.peer_address = A
    got = r.phones()
    assert [p["address"] for p in got] == [B, A]
    assert got[0] == {"address": B, "name": "Pixel nuovo", "connected": True, "paired": True, "chosen": False}
    assert got[1] == {"address": A, "name": "Galaxy di Andrea", "connected": False, "paired": True, "chosen": True}
    assert r.phone_info()["address"] == B and r.phone_info()["chosen"] == A


def test_a_phone_that_connected_without_being_paired_here_is_listed_too(tmp_path):
    r = radio(tmp_path, (A,))
    r.phone, r._slc_up = {"address": C, "name": ""}, True
    assert [(p["address"], p["paired"], p["connected"]) for p in r.phones()] == [(C, False, True), (A, True, False)]


def test_a_name_a_phone_gave_is_kept_for_when_it_is_away(tmp_path):
    r = radio(tmp_path, (A,))
    r._remember_name(A, "Galaxy di Andrea")
    assert r.phones()[0]["name"] == "Galaxy di Andrea" and r.phones()[0]["connected"] is False
    r._remember_name(B, "Pixel")
    assert json.loads((tmp_path / "bluetooth" / "phones.json").read_text(encoding="utf-8")) == {A: "Galaxy di Andrea", B: "Pixel"}
    assert not list((tmp_path / "bluetooth").glob("*.tmp"))


def test_a_line_without_a_radio_has_no_phones(tmp_path, monkeypatch):
    from callbridge import orchestrator
    from callbridge.config import Config
    monkeypatch.setattr(orchestrator, "make_phone", lambda cfg: object())
    b = orchestrator.CallBridge(Config(), brain=None)
    assert b.phone_info() == {"radio": "", "connected": False, "address": "", "name": "", "chosen": "", "phones": []}


def test_the_phone_chosen_in_the_settings_is_read_while_the_radio_runs(tmp_path):
    r = radio(tmp_path, (A, B))
    chosen = {"v": ""}
    r.peer_source = lambda: chosen["v"]
    assert r._targets() == [A, B]
    chosen["v"] = B.lower()
    assert r._targets() == [B] and r.peer_address == B.lower()


def test_a_device_that_connected_but_is_not_paired_is_listed_with_its_name(tmp_path):
    r = radio(tmp_path, (A,), names={B: "Pixel nuovo"})
    r._seen = {B: ""}
    got = {p["address"]: p for p in r.phones()}
    assert got[B] == {"address": B, "name": "Pixel nuovo", "connected": False, "paired": False, "chosen": False}
    assert list(got) == [A, B] and got[A]["paired"] is True


class Protocol:
    def __init__(self):
        self.asked = []

    async def execute_command(self, command, timeout=0):
        self.asked.append(command)


def running_loop():
    import asyncio
    import threading
    loop = asyncio.new_event_loop()
    threading.Thread(target=loop.run_forever, daemon=True).start()
    return loop


def call_up(tmp_path, monkeypatch):
    from callbridge import bumble_phone
    monkeypatch.setattr(bumble_phone, "AUDIO_RETRY_S", 0.01)
    monkeypatch.setattr(bumble_phone, "AUDIO_GRACE_S", 0.01)
    r = radio(tmp_path, (A,))
    r._loop, r._protocol, r._driving, r._sco_handle = running_loop(), Protocol(), True, 5
    r._ind.update(call=1, callsetup=0)
    return r


def settle(r, n):
    import time
    for _ in range(100):
        if len(r._protocol.asked) >= n:
            break
        time.sleep(0.02)
    time.sleep(0.1)


def test_a_phone_that_closes_the_audio_of_a_call_that_goes_on_is_asked_for_it_again(tmp_path, monkeypatch):
    r = call_up(tmp_path, monkeypatch)
    r._on_disconnection(5, 0x13)
    settle(r, 1)
    assert r._protocol.asked == ["AT+BCC"]


def test_the_phone_is_asked_a_few_times_per_call_and_the_count_starts_again_with_the_next_call(tmp_path, monkeypatch):
    r = call_up(tmp_path, monkeypatch)
    for i in range(5):
        r._sco_handle = 5
        r._on_disconnection(5, 0x13)
        settle(r, min(i + 1, 3))
    assert r._protocol.asked == ["AT+BCC"] * 3
    r._ind.update(call=0, callsetup=0)
    r._on_indicator(type("S", (), {"indicator": type("I", (), {"value": "CALL"})(), "current_status": 0})())
    assert r._audio_asks == 0


def test_no_one_is_asked_when_the_audio_ends_with_the_call_or_the_call_is_not_ours(tmp_path, monkeypatch):
    r = call_up(tmp_path, monkeypatch)
    r._ind.update(call=0, callsetup=0)
    r._on_disconnection(5, 0x16)
    settle(r, 1)
    assert r._protocol.asked == []
    r = call_up(tmp_path / "second", monkeypatch)
    r._driving = False
    r._on_disconnection(5, 0x13)
    settle(r, 1)
    assert r._protocol.asked == []


def test_only_the_chosen_phone_may_take_the_line_and_with_none_chosen_any_may(tmp_path):
    r = radio(tmp_path, (A, B))
    assert r._wanted(A) and r._wanted(B)
    r.peer_address = B
    assert r._wanted(B.lower()) and not r._wanted(A)


class FakeLink:
    def __init__(self, address):
        self.peer_address, self.closed = address + "/P", False

    async def disconnect(self):
        self.closed = True


class FakeDlc:
    def __init__(self, link):
        self.multiplexer = type("M", (), {"l2cap_channel": type("C", (), {"connection": link})()})()


def test_a_phone_that_is_not_the_chosen_one_is_let_go_and_so_is_a_second_phone(tmp_path):
    import time
    r = radio(tmp_path, (A, B))
    r._loop = running_loop()
    r.peer_address = B
    link = FakeLink(A)
    r._on_hfp(None, FakeDlc(link))                                         # not the chosen one: let go before anything is built on it
    time.sleep(0.2)
    assert link.closed and r._protocol is None
    r.peer_address = ""
    r._protocol = object()                                                 # a phone is already on the line
    other = FakeLink(B)
    r._on_hfp(None, FakeDlc(other))
    time.sleep(0.2)
    assert other.closed
