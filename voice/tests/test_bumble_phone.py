"""The SCO audio bridge of bumble_phone: float32 <-> int16 PCM, blocks, pacing, no hardware. The radio bring-up and HFP need the real
device and are exercised by running the module standalone (see its docstring)."""
import numpy as np

from callbridge.bumble_phone import SCO_RATE, _ScoBridge


def test_read_zero_fills_when_the_phone_has_sent_nothing():
    b = _ScoBridge(block_frames=8)
    out = b.read()
    assert out.shape == (8,) and out.dtype == np.float32 and np.all(out == 0)


def test_received_pcm_comes_out_as_float32_in_blocks():
    b = _ScoBridge(block_frames=4)
    b.on_rx(np.array([32767, -32768, 0, 16384, 100, 200], dtype="<i2"))
    first = b.read()
    assert first.shape == (4,)
    assert abs(first[0] - 1.0) < 1e-3 and abs(first[1] + 1.0) < 1e-3 and first[2] == 0.0 and abs(first[3] - 0.5) < 1e-3
    second = b.read()
    assert abs(second[0] - 100 / 32768) < 1e-4 and abs(second[1] - 200 / 32768) < 1e-4 and second[2] == 0.0  # the rest, then silence


def test_written_audio_is_paced_out_as_int16_and_silence_when_empty():
    b = _ScoBridge(block_frames=4)
    b.write(np.array([1.0, -1.0, 0.0, 0.5], dtype=np.float32))
    tx = b.take_tx(2)
    assert tx.dtype == np.dtype("<i2") and tx[0] == 32767 and tx[1] == -32767
    tx2 = b.take_tx(4)                      # 2 left, then silence
    assert tx2[0] == 0 and abs(tx2[1] - 16383) <= 1 and tx2[2] == 0 and tx2[3] == 0
    assert np.all(b.take_tx(3) == 0)        # nothing queued


def test_pending_seconds_tracks_the_outgoing_queue():
    b = _ScoBridge(block_frames=4)
    assert b.pending_s() == 0.0
    b.write(np.zeros(SCO_RATE, dtype=np.float32))     # one second
    assert abs(b.pending_s() - 1.0) < 1e-6
    b.take_tx(SCO_RATE // 2)
    assert abs(b.pending_s() - 0.5) < 1e-6
