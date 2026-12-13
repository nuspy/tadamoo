"""bumble_phone without a radio: the SCO audio stream and the voice session's view of it, the call state from the Hands-Free indicators, the choice
of the dedicated radio, and the call control on a phone that is not connected. The radio itself is exercised by running the module against the device."""
import asyncio
import threading
import time

import numpy as np
import pytest

from callbridge import bumble_phone
from callbridge.bumble_phone import (SCO_RATE, BumbleAudioIO, BumblePhone, PhoneError, ScoStream, choose_radio, phone_state, radio_kind)


# ---- the stream ------------------------------------------------------------------------------------------------------------------------

def test_read_waits_for_a_block_and_then_gives_silence_when_the_phone_sent_nothing():
    s = ScoStream()
    t0 = time.monotonic()
    out = s.read(8, timeout=0.2)
    assert out.shape == (8,) and out.dtype == np.float32 and np.all(out == 0)
    assert 0.15 < time.monotonic() - t0 < 1.0


def test_received_pcm_comes_out_as_float32_in_blocks():
    s = ScoStream()
    s.on_rx(np.array([32767, -32768, 0, 16384, 100, 200], dtype="<i2"))
    first = s.read(4, timeout=0.1)
    assert abs(first[0] - 1.0) < 1e-3 and abs(first[1] + 1.0) < 1e-3 and first[2] == 0.0 and abs(first[3] - 0.5) < 1e-3
    second = s.read(4, timeout=0.05)
    assert abs(second[0] - 100 / 32768) < 1e-4 and abs(second[1] - 200 / 32768) < 1e-4 and second[2] == 0.0      # the rest, then silence


def test_read_wakes_when_the_audio_arrives_from_another_thread():
    s = ScoStream()
    threading.Timer(0.05, lambda: s.on_rx(np.full(8, 1000, dtype="<i2"))).start()
    out = s.read(8, timeout=2.0)
    assert np.all(out > 0.02)


def test_written_audio_is_taken_as_int16_and_silence_when_empty():
    s = ScoStream()
    s.write(np.array([1.0, -1.0, 0.0, 0.5], dtype=np.float32))
    tx = s.take_tx(2)
    assert tx.dtype == np.dtype("<i2") and tx[0] == 32767 and tx[1] == -32767
    tx2 = s.take_tx(4)                      # 2 left, then silence
    assert tx2[0] == 0 and abs(tx2[1] - 16383) <= 1 and tx2[2] == 0 and tx2[3] == 0
    assert np.all(s.take_tx(3) == 0)


def test_pending_seconds_tracks_the_outgoing_queue():
    s = ScoStream()
    assert s.pending_s() == 0.0
    s.write(np.zeros(SCO_RATE, dtype=np.float32))
    assert abs(s.pending_s() - 1.0) < 1e-6
    s.take_tx(SCO_RATE // 2)
    assert abs(s.pending_s() - 0.5) < 1e-6


def test_paused_sends_silence_and_keeps_what_is_queued():
    s = ScoStream()
    s.write(np.full(8, 0.5, dtype=np.float32))
    s.paused = True
    assert np.all(s.take_tx(8) == 0)
    s.paused = False
    assert np.all(s.take_tx(8) > 0)


def test_clear_out_drops_what_was_queued():
    s = ScoStream()
    s.write(np.full(80, 0.5, dtype=np.float32))
    s.clear_out()
    assert s.pending_s() == 0.0 and np.all(s.take_tx(8) == 0)


# ---- what the voice session opens ----------------------------------------------------------------------------------------------------

class Duck:
    def applica(self, x, rate):
        return x * 0.5


def test_audio_io_blocks_gain_and_pause_like_the_other_audio_outputs():
    s = ScoStream()
    with BumbleAudioIO(s, SCO_RATE, block_ms=20, gain=Duck()) as io:
        assert io.block_frames == 160 and io.paused is False and io._aec is None
        io.write(np.full(160, 1.0, dtype=np.float32))
        assert abs(io.pending_s() - 0.02) < 1e-6
        assert abs(s.take_tx(1)[0] - 16383) <= 1                      # the gain was applied where the voice leaves
        io.pause()
        assert io.paused and np.all(s.take_tx(8) == 0)
        io.resume()
        assert not io.paused
        s.on_rx(np.full(160, 3277, dtype="<i2"))
        x = io.read()
        assert x.shape == (160,) and abs(io.mic_rms - 0.1) < 0.01
    assert s.pending_s() == 0.0                                        # what was left is dropped at the end of the session


def test_audio_io_refuses_a_rate_the_line_does_not_carry():
    with pytest.raises(ValueError):
        BumbleAudioIO(ScoStream(), 16000, block_ms=20)


# ---- the call state --------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("call,setup,state", [(0, 0, "IDLE"), (0, 1, "RINGING"), (0, 2, "DIALING"), (0, 3, "DIALING"), (1, 0, "OFFHOOK"), (1, 1, "OFFHOOK")])
def test_the_call_state_follows_the_indicators(call, setup, state):
    assert phone_state(call, setup) == state


class Ind:
    def __init__(self, name, value):
        class Kind:
            pass
        self.indicator = Kind()
        self.indicator.value = name
        self.current_status = value


def test_the_rings_of_an_incoming_call_are_counted_and_start_again_with_the_next_call():
    p = make_phone()
    p._on_indicator(Ind("callsetup", 1))
    assert p.status()["rings"] == 0
    for _ in range(3):
        p._on_ring()
    assert p.status()["rings"] == 3
    p._on_indicator(Ind("callsetup", 0))
    assert "rings" not in p.status()
    p._on_indicator(Ind("callsetup", 1))
    assert p.status()["rings"] == 0


def make_phone():
    return BumblePhone("usb:37ad:0600", "realtek")


def test_an_outgoing_call_goes_idle_dialing_offhook_idle_and_forgets_its_number():
    p = make_phone()
    p._direction, p._number = "OUTGOING", "+36301234567"
    p._on_indicator(Ind("callsetup", 2))
    assert p.status() == {"state": "DIALING", "direction": "OUTGOING", "number": "+36301234567"}
    p._on_indicator(Ind("callsetup", 0))
    p._on_indicator(Ind("call", 1))
    assert p.status()["state"] == "OFFHOOK"
    p._on_indicator(Ind("call", 0))
    assert p.status() == {"state": "IDLE", "direction": "", "number": ""}


def test_an_incoming_call_rings_with_the_callers_number():
    p = make_phone()
    p._on_indicator(Ind("callsetup", 1))
    p._on_caller(type("Cli", (), {"number": "+3612345678"})())
    assert p.status() == {"state": "RINGING", "direction": "INCOMING", "number": "+3612345678", "rings": 0}


def test_the_link_going_down_ends_the_call_state():
    p = make_phone()
    p._protocol, p._slc_up = object(), True
    proto = p._protocol
    p._on_indicator(Ind("call", 1))
    p._on_link_down(proto)
    assert p.status()["state"] == "IDLE" and p.health() is False


# ---- the control on a phone that is not connected --------------------------------------------------------------------------------------

def test_commands_say_the_phone_is_not_connected():
    p = make_phone()
    for action in (lambda: p.call("+36301234567"), p.answer):
        with pytest.raises(PhoneError, match="not connected"):
            action()
    assert p.hangup() == {"status": "ok"}                              # nothing to hang up


@pytest.mark.parametrize("number", ["", "abc", "+36 30; ATH", "12345;ATH"])
def test_a_number_that_is_not_one_is_not_sent_to_the_phone(number):
    with pytest.raises(PhoneError, match="not a number"):
        make_phone().call(number)


# ---- choosing the dedicated radio -------------------------------------------------------------------------------------------------------

def test_the_only_openable_radio_is_chosen_and_several_are_never_guessed():
    assert choose_radio([(0x37AD, 0x0600)]) == (0x37AD, 0x0600)
    assert choose_radio([(0x37AD, 0x0600), (0x8087, 0x0026)]) is None
    assert choose_radio([]) is None


def test_a_named_radio_is_chosen_only_if_it_is_there():
    both = [(0x37AD, 0x0600), (0x8087, 0x0026)]
    assert choose_radio(both, "37ad:0600") == (0x37AD, 0x0600)
    assert choose_radio(both, "usb:8087:0026") == (0x8087, 0x0026)
    assert choose_radio(both, "0a12:0001") is None


def test_the_firmware_loader_follows_the_vendor():
    assert radio_kind(0x8087) == "intel" and radio_kind(0x0A12) == "generic" and radio_kind(0x37AD) == "realtek" and radio_kind(0x0BDA) == "realtek"


def test_the_transport_always_selects_the_audio_interface():
    assert make_phone().transport == "usb:37ad:0600+sco=2"
    assert BumblePhone("usb:37ad:0600+sco=2", "realtek").transport == "usb:37ad:0600+sco=2"


# ---- the call's audio asked for when the phone kept it ---------------------------------------------------------------------------------

class FakeProtocol:
    def __init__(self, fail=False):
        self.sent, self.fail = [], fail

    async def execute_command(self, text, timeout=1.0):
        self.sent.append(text)
        if self.fail:
            raise RuntimeError("ERROR")


def watched(driving=True, active=False, call=1, fail=False, monkeypatch=None):
    p = make_phone()
    p._protocol, p._driving, p._ind["call"] = FakeProtocol(fail), driving, call
    p.stream.active = active
    monkeypatch.setattr(bumble_phone, "AUDIO_GRACE_S", 0.0)
    asyncio.run(p._audio_watch())
    return p


def test_a_call_this_radio_placed_without_its_audio_asks_the_phone_for_it(monkeypatch):
    assert watched(monkeypatch=monkeypatch)._protocol.sent == ["AT+BCC"]


def test_the_phone_refusing_is_not_an_error_of_the_radio(monkeypatch):
    assert watched(fail=True, monkeypatch=monkeypatch)._protocol.sent == ["AT+BCC"]


def test_nothing_is_asked_when_the_audio_is_here_the_call_is_not_ours_or_it_is_over(monkeypatch):
    assert watched(active=True, monkeypatch=monkeypatch)._protocol.sent == []
    assert watched(driving=False, monkeypatch=monkeypatch)._protocol.sent == []
    assert watched(call=0, monkeypatch=monkeypatch)._protocol.sent == []


def test_placing_or_answering_marks_the_call_as_ours_and_its_end_clears_it():
    p = make_phone()
    p._protocol, p._slc_up, p._loop = object(), True, None
    p._command = lambda text, timeout: None
    p.call("+36301234567")
    assert p._driving is True
    p._on_indicator(Ind("call", 1))
    p._on_indicator(Ind("call", 0))
    assert p._driving is False
    p.answer()
    assert p._driving is True
