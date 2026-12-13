"""The Bluetooth radio as the phone line of CallBridge: it is the phone (call, answer, hangup, status) and the audio (no sound device to find), and the router
counts it as the Android transport. No radio: a stand-in with the same shape."""
from callbridge import bumble_phone, orchestrator, transport
from callbridge.config import Config


class FakeRadio:
    name = "TaDaMoo"
    bt_name = "TaDaMoo"

    def __init__(self, linked=True):
        self.linked = linked
        self.calls = []

    def health(self):
        return self.linked

    def status(self):
        return {"state": "IDLE", "direction": "", "number": ""}

    def call(self, number):
        self.calls.append(number)
        return {"status": "ok"}

    def hangup(self):
        return {"status": "ok"}

    def audio_io(self, rate, block_ms, gain=None):
        return ("audio", rate, block_ms)


def bridge_with(monkeypatch, radio, bt_radio="auto"):
    monkeypatch.setattr(bumble_phone, "open_configured", lambda cfg: radio)
    return orchestrator.CallBridge(Config(bt_radio=bt_radio), brain=object())


def test_with_the_radio_asked_for_the_radio_is_the_phone(monkeypatch):
    radio = FakeRadio()
    bridge = bridge_with(monkeypatch, radio)
    assert bridge.radio is radio and bridge.phone is radio


def test_the_radio_off_keeps_the_usual_phone(monkeypatch):
    monkeypatch.setattr(bumble_phone, "open_configured", lambda cfg: (_ for _ in ()).throw(AssertionError("must not open the radio")))
    bridge = orchestrator.CallBridge(Config(bt_radio=""), brain=object())
    assert bridge.radio is None and bridge.phone is not None


def test_telephony_off_does_not_open_the_radio(monkeypatch):
    monkeypatch.setattr(bumble_phone, "open_configured", lambda cfg: (_ for _ in ()).throw(AssertionError("must not open the radio")))
    bridge = orchestrator.CallBridge(Config(bt_radio="auto", call_transport="off"), brain=object())
    assert bridge.radio is None


def test_a_radio_that_does_not_come_up_leaves_the_usual_phone(monkeypatch):
    bridge = bridge_with(monkeypatch, None)
    assert bridge.radio is None and bridge.phone is not None


def test_the_radio_carries_the_audio_so_there_is_no_sound_device_to_find(monkeypatch):
    bridge = bridge_with(monkeypatch, FakeRadio())
    assert bridge._resolve_devices() == (None, None, bumble_phone.SCO_RATE)


def test_the_session_gets_the_radios_audio(monkeypatch):
    seen = {}

    class Session:
        def __init__(self, cfg, brain, in_idx, out_idx, rate, voice, lang, phone, audio_factory=None):
            seen.update(in_idx=in_idx, out_idx=out_idx, rate=rate, factory=audio_factory)

        def run(self):
            pass

    radio = FakeRadio()
    bridge = bridge_with(monkeypatch, radio)
    monkeypatch.setattr(orchestrator, "CallSession", Session)
    bridge._run_session(None, None, 8000, "v", "it", direction="OUTGOING")
    assert seen["factory"](8000, 20) == ("audio", 8000, 20) and seen["rate"] == 8000


def test_the_usual_phone_gives_the_session_no_factory(monkeypatch):
    seen = {}

    class Session:
        def __init__(self, cfg, brain, in_idx, out_idx, rate, voice, lang, phone, audio_factory=None):
            seen["factory"] = audio_factory

        def run(self):
            pass

    monkeypatch.setattr(bumble_phone, "open_configured", lambda cfg: None)
    bridge = orchestrator.CallBridge(Config(), brain=object())
    monkeypatch.setattr(orchestrator, "CallSession", Session)
    bridge._run_session(1, 2, 16000, "v", "it", direction="OUTGOING")
    assert seen["factory"] is None


def test_the_router_counts_a_linked_radio_as_a_phone_that_can_call():
    info = transport.detect_android(Config(), FakeRadio(linked=True))
    assert (info.name, info.present, info.can_call, info.detail["control"]) == ("android", True, True, "bluetooth")


def test_a_radio_without_the_phone_is_present_but_cannot_call():
    info = transport.detect_android(Config(), FakeRadio(linked=False))
    assert (info.present, info.can_call) == (True, False)


def test_select_picks_android_through_the_radio_when_there_is_no_gsm_modem():
    selected, infos = transport.select(Config(call_transport="android"), None, FakeRadio())
    assert selected == "android" and infos["android"].detail["control"] == "bluetooth"
