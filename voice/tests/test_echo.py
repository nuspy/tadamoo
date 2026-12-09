"""The echo canceller in the voice service's process (WebRTC AEC3 through livekit, callbridge/echo.py), driven through the audio callbacks
the way the device drives them: 10 ms blocks out and in, the speakers' audio given as it plays, the delay from the device's timing. Once
it has learnt the room the echo goes away, the person's voice said over the avatar stays above the transcription's gate, and a failure
lets the microphone through as it is."""
import types

import numpy as np

from callbridge import echo
from callbridge.audio_hfp import HfpAudioIO
from callbridge.config import Config
from callbridge.streaming import StreamingSession

RATE = 16000


def voice_like(seconds: float, seed: int = 1) -> np.ndarray:
    """A signal with the spectrum and the gaps of speech: noise shaped by a few formants, switched on and off."""
    rng = np.random.default_rng(seed)
    n = int(seconds * RATE)
    t = np.arange(n) / RATE
    x = sum(np.sin(2 * np.pi * f * t + rng.uniform(0, 6)) * a for f, a in ((220, 0.5), (660, 0.3), (1300, 0.2), (2500, 0.1)))
    x = x * (1 + 0.3 * rng.standard_normal(n))
    gate = (np.sin(2 * np.pi * 2.5 * t) > -0.3).astype(np.float32)
    return (0.3 * x * gate).astype(np.float32)


def person(seconds: float, f0: float = 140.0) -> np.ndarray:
    """Another voice than the avatar's: voiced, with its own pitch and harmonics (the canceller rightly takes a copy of what it plays
    for echo)."""
    t = np.arange(int(seconds * RATE)) / RATE
    phase = 2 * np.pi * np.cumsum(f0 * (1 + 0.08 * np.sin(2 * np.pi * 0.7 * t))) / RATE
    x = sum(np.sin(k * phase) / k for k in range(1, 16))
    return (x * np.clip(np.sin(2 * np.pi * 3 * t) * 1.5 + 0.5, 0, 1)).astype(np.float32)


def rms(x) -> float:
    return float(np.sqrt(np.mean(np.square(np.asarray(x, dtype=np.float64)))))


def timing(dac: float = 0.0, adc: float = 0.0, now: float = 0.0):
    return types.SimpleNamespace(outputBufferDacTime=dac, inputBufferAdcTime=adc, currentTime=now)


def run(io: HfpAudioIO, far_sent_later: np.ndarray | None, near: np.ndarray, seconds: float, lag_s: float = 0.07, gain: float = 0.4):
    """Plays what is queued through the output callback, makes the microphone hear it `lag_s` later plus `near`, and collects read()."""
    dev = io._dev_frames
    played, cleaned = [], []
    lag = int(lag_s * RATE)
    for k in range(int(seconds * RATE) // dev):
        if far_sent_later is not None and k == int(4 * RATE) // dev:
            io.write(far_sent_later)                               # the rest of the answer arrives later, all at once
        out = np.zeros((dev, 1), np.float32)
        io._cb_out(out, dev, timing(dac=0.03, now=0.0), None)
        played.append(out[:, 0].copy())
        spoken = np.concatenate(played)
        heard = gain * np.concatenate([np.zeros(lag, np.float32), spoken])[k * dev:(k + 1) * dev]
        io._cb_in((heard + near[k * dev:(k + 1) * dev]).astype(np.float32).reshape(-1, 1), dev, timing(adc=-0.04, now=0.0), None)
        while not io._in_q.empty():
            cleaned.append(io.read())
    return np.concatenate(cleaned) if cleaned else np.zeros(0, np.float32)


def test_pieces_of_any_length_come_back_as_long_as_they_went_in():
    c = echo.EchoCanceller(RATE)
    for n in (1, 159, 160, 161, 1600, 777):
        c.render(np.zeros(n, np.float32))
        assert c.capture(np.full(n, 0.01, np.float32)).shape == (n,)
    c.render(bytes(321 * 2))                                      # PCM int16 from a phone line
    assert c.active


def test_the_device_blocks_are_ten_milliseconds_and_read_hands_out_whole_blocks_with_the_delay_set():
    io = HfpAudioIO(0, 1, RATE, 100, aec=echo.EchoCanceller(RATE))
    assert io._dev_frames == RATE // 100 and io.block_frames == RATE // 10
    sentence = voice_like(3.0)
    io.write(sentence)
    out = run(io, None, np.zeros(3 * RATE, np.float32), 3.0)
    assert out.size == 3 * RATE and out.size % io.block_frames == 0
    assert io._aec.delay_ms == 70                                 # 30 ms output buffer + 40 ms from the microphone
    assert io.mic_rms > 0                                         # the level before the canceller, for the ducking


def test_a_sentence_queued_at_once_is_cancelled_as_it_plays():
    io = HfpAudioIO(0, 1, RATE, 100, aec=echo.EchoCanceller(RATE))
    sentence = voice_like(16.0, seed=3)
    io.write(sentence[:len(sentence) // 2])                       # the first half of the answer, queued in one go
    mic = []
    orig_cb_in = io._cb_in

    def keep(indata, *a):
        mic.append(indata[:, 0].copy())
        orig_cb_in(indata, *a)

    io._cb_in = keep
    out = run(io, sentence[len(sentence) // 2:], np.zeros(16 * RATE, np.float32), 16.0)
    heard = np.concatenate(mic)[:out.size]
    first, start = slice(0, 2 * RATE), 3 * out.size // 4
    assert rms(out[first]) < rms(heard[first]), "while it learns it must not make the echo louder"
    assert rms(out[start:]) < 0.1 * rms(heard[start:]), (rms(out[start:]), rms(heard[start:]))     # at least 20 dB once it has learnt


def test_the_persons_voice_said_over_the_avatar_comes_out_above_the_transcription_gate():
    """Double talk once the canceller has learnt, with the echo quieter than the person (the ducking's job): a desk microphone's voice
    must come out above the energy the transcription keeps (0.012), and the echo left alone well below it."""
    io = HfpAudioIO(0, 1, RATE, 100, aec=echo.EchoCanceller(RATE))
    far = voice_like(20.0, seed=3)
    io.write(far)
    near = np.zeros_like(far)
    s0, s1 = 12 * RATE, 16 * RATE
    near[s0:s1] = person(4.0) * 0.03
    out = run(io, None, near, 20.0, gain=0.1)
    from callbridge.engines.whisper_stt import _MIN_RMS, _energia_voce          # the measure and the gate of the transcription
    assert _energia_voce(out[s0 + RATE // 2:s1]) > _MIN_RMS, _energia_voce(out[s0:s1])
    assert rms(out[8 * RATE:12 * RATE]) < 0.003, rms(out[8 * RATE:12 * RATE])


def test_a_failing_canceller_lets_the_microphone_through_as_it_is():
    c = echo.EchoCanceller(RATE)

    class Broken:
        def process_stream(self, f):
            raise RuntimeError("binding gone")

        def process_reverse_stream(self, f):
            raise RuntimeError("binding gone")

        def set_stream_delay_ms(self, ms):
            raise RuntimeError("binding gone")

    c._apm = Broken()
    x = np.full(1600, 0.05, np.float32)
    assert np.array_equal(c.capture(x), x) and not c.active
    c.render(x)                                                   # nothing more is tried
    assert np.array_equal(c.capture(x), x)


def test_one_canceller_per_channel_kept_between_sessions():
    a = echo.shared(("pc", 0, 1), RATE)
    assert a is echo.shared(("pc", 0, 1), RATE)                   # the next session gets the one that already learnt
    assert a is not echo.shared(("phone", "line"), RATE)
    a.active = False
    assert echo.shared(("pc", 0, 1), RATE) is not a               # a canceller that stopped is replaced


def test_a_session_that_chose_full_duplex_for_the_canceller_goes_half_duplex_when_it_stops():
    s = StreamingSession(Config(), None, 0, 1, RATE, "if_sara", "it", half_duplex=False)
    s.half_if_no_aec = True

    class Audio:
        _aec = types.SimpleNamespace(active=False)

    s._half_if_canceller_fell(Audio())
    assert s.half_duplex is True


def test_a_recording_of_the_session_is_written_when_it_ends(tmp_path):
    """logs/aec-dump.on: the raw microphone, what went to the speakers and the cleaned microphone, as WAV files, for tuning on a real room."""
    import wave
    io = HfpAudioIO(0, 1, RATE, 100, aec=echo.EchoCanceller(RATE), dump=(str(tmp_path), 1.0))
    io.write(voice_like(2.0))
    run(io, None, np.zeros(2 * RATE, np.float32), 2.0)
    io._write_dump()
    names = sorted(p.name.split("-")[-1] for p in tmp_path.iterdir())
    assert names == ["clean.wav", "mic.wav", "speakers.wav"]
    for p in tmp_path.iterdir():
        with wave.open(str(p)) as w:
            assert w.getframerate() == RATE and w.getnframes() == RATE      # the first second only
