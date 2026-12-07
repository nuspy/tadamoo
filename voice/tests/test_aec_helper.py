"""The echo canceller's helper in its own venv (aec-venv, AEC3 of WebRTC): the speakers' audio arrives in pieces of any length and must not
make it fall; with the microphone hearing the speakers late and quieter, what is left after it is far below what came in; a session that
chose full duplex for it goes on in half duplex when it falls. Skipped where the venv is not installed."""
import numpy as np
import pytest

from callbridge import aec_client
from callbridge.config import Config
from callbridge.streaming import StreamingSession

RATE = aec_client.RATE

needs_venv = pytest.mark.skipif(not aec_client.disponibile(), reason="aec-venv is not installed")


def voice_like(seconds: float, seed: int = 1) -> np.ndarray:
    """A signal with the spectrum and the gaps of speech: noise shaped by a few formants, switched on and off."""
    rng = np.random.default_rng(seed)
    n = int(seconds * RATE)
    t = np.arange(n) / RATE
    x = sum(np.sin(2 * np.pi * f * t + rng.uniform(0, 6)) * a for f, a in ((220, 0.5), (660, 0.3), (1300, 0.2), (2500, 0.1)))
    x = x * (1 + 0.3 * rng.standard_normal(n))
    gate = (np.sin(2 * np.pi * 2.5 * t) > -0.3).astype(np.float32)
    return (0.3 * x * gate).astype(np.float32)


@needs_venv
def test_pieces_of_any_length_do_not_make_it_fall_and_the_echo_goes_away():
    aec = aec_client.CancellatoreEco(ritardo_ms=40)
    assert aec.avvia()
    try:
        ref = voice_like(12.0)
        delay = int(0.040 * RATE)
        mic = np.concatenate([np.zeros(delay, np.float32), 0.4 * ref])[:len(ref)]
        sizes = [137, 480, 1601, 333, 2400, 99]                 # what the speakers' writes look like: never whole 10 ms blocks
        block = aec_client.BLOCCO
        cleaned, r, i, k = [], 0, 0, 0                          # r: speakers' audio declared so far, i: microphone cleaned so far
        while r < len(ref):
            n = sizes[k % len(sizes)]
            aec.riferimento(ref[r:r + n], RATE)
            r = min(len(ref), r + n)
            whole = (r - i) // block * block                    # the microphone in whole blocks, up to what was declared
            if whole:
                cleaned.append(aec.pulisci_float(mic[i:i + whole], RATE))
                i += whole
            k += 1
        assert aec.attivo, "the helper fell"
        out = np.concatenate(cleaned)
        start = 2 * len(out) // 3                               # AEC3 learns the room in the first seconds of voice
        tail_in, tail_out = mic[start:len(out)], out[start:]
        rms = lambda x: float(np.sqrt(np.mean(np.square(x, dtype=np.float64))))
        assert rms(tail_out) < 0.1 * rms(tail_in), (rms(tail_out), rms(tail_in))       # at least 20 dB of the echo removed once it has learnt
    finally:
        aec.ferma()


@needs_venv
def test_one_canceller_serves_every_session_and_a_fallen_one_is_replaced():
    a = aec_client.condiviso(40)
    try:
        assert a is not None and aec_client.condiviso(40) is a                  # the next session gets the one that already learnt
        a.attivo = False
        b = aec_client.condiviso(40)
        assert b is not None and b is not a and b.attivo
    finally:
        for c in {a, aec_client._condiviso}:
            if c is not None:
                c.ferma()
        aec_client._condiviso = None


def test_a_session_that_chose_full_duplex_for_the_canceller_goes_half_duplex_when_it_falls():
    s = StreamingSession(Config(), object(), None, None, 16000, "if_sara", "it", half_duplex=False)
    s.half_if_no_aec = True

    class Canceller:
        attivo = True

    class Audio:
        _aec = Canceller()

    audio = Audio()
    s._half_if_canceller_fell(audio)
    assert s.half_duplex is False
    audio._aec.attivo = False
    s._duck.abbassa()
    s._half_if_canceller_fell(audio)
    assert s.half_duplex is True and not s._duck.abbassato


def test_a_session_asked_full_duplex_stays_full_duplex_whatever_the_canceller_does():
    s = StreamingSession(Config(), object(), None, None, 16000, "if_sara", "it", half_duplex=False)

    class Audio:
        _aec = None

    s._half_if_canceller_fell(Audio())
    assert s.half_duplex is False                               # headphones: the person chose full duplex, no canceller needed


@needs_venv
def test_a_whole_sentence_queued_at_once_is_cancelled_as_it_plays_not_when_it_is_queued():
    """The playback path as it runs: TTS puts seconds of a sentence in the queue at once, the output callback plays it block by block,
    the microphone hears each block a little later. The canceller must take the speakers' audio when it plays: declared when queued,
    it reaches AEC3 seconds before its echo and almost nothing is removed."""
    from callbridge.audio_hfp import HfpAudioIO
    aec = aec_client.CancellatoreEco(ritardo_ms=60)
    assert aec.avvia()
    try:
        io = HfpAudioIO(0, 1, RATE, 100, aec=aec)              # local device indices: the sounddevice path, driven here by hand
        block = io.block_frames
        sentence = voice_like(16.0, seed=3)
        io.write(sentence[:len(sentence) // 2])                 # the first half of the answer, queued in one go
        played, cleaned, heard = [], [], []
        lag = int(0.07 * RATE)                                  # speakers to microphone
        for k in range(len(sentence) // block):
            if k == 40:
                io.write(sentence[len(sentence) // 2:])         # the rest arrives later, again all at once
            out = np.zeros((block, 1), np.float32)
            io._cb_out(out, block, None, None)
            played.append(out[:, 0].copy())
            spoken = np.concatenate(played)
            echo = 0.4 * np.concatenate([np.zeros(lag, np.float32), spoken])[k * block:(k + 1) * block]
            heard.append(echo)
            io._in_q.put(echo)
            cleaned.append(io.read())
        assert aec.attivo, "the helper fell"
        mic, out = np.concatenate(heard), np.concatenate(cleaned)
        rms = lambda x: float(np.sqrt(np.mean(np.square(x, dtype=np.float64))))
        first, start = slice(0, 2 * RATE), 3 * len(out) // 4
        assert rms(out[first]) < rms(mic[first]), "while it learns it must not make the echo louder"
        assert rms(out[start:]) < 0.1 * rms(mic[start:]), (rms(out[start:]), rms(mic[start:]))     # at least 20 dB removed once it has learnt
    finally:
        aec.ferma()


@needs_venv
def test_the_persons_voice_said_over_the_avatar_comes_out_above_the_transcription_energy_gate():
    """Double talk once the canceller has learnt: a desk microphone's voice (rms about 0.01) said while the avatar speaks must come out
    above the energy the transcription keeps (0.012), and the echo left alone well below it."""
    from callbridge.audio_hfp import HfpAudioIO
    aec = aec_client.CancellatoreEco(ritardo_ms=60)
    assert aec.avvia()
    try:
        io = HfpAudioIO(0, 1, RATE, 100, aec=aec)
        block = io.block_frames
        far = voice_like(20.0, seed=3)
        io.write(far)
        near = np.zeros_like(far)
        s0, s1 = 12 * RATE, 16 * RATE
        near[s0:s1] = voice_like(4.0, seed=11) * 0.1
        played, cleaned = [], []
        lag = int(0.07 * RATE)
        for k in range(len(far) // block):
            out = np.zeros((block, 1), np.float32)
            io._cb_out(out, block, None, None)
            played.append(out[:, 0].copy())
            echo = 0.4 * np.concatenate([np.zeros(lag, np.float32), np.concatenate(played)])[k * block:(k + 1) * block]
            io._in_q.put((echo + near[k * block:(k + 1) * block]).astype(np.float32))
            cleaned.append(io.read())
        out = np.concatenate(cleaned)
        rms = lambda x: float(np.sqrt(np.mean(np.square(x, dtype=np.float64))))
        assert rms(near[s0:s1]) < 0.012 < rms(out[s0:s1]), (rms(near[s0:s1]), rms(out[s0:s1]))      # below the gate as it comes in, above it after
        assert rms(out[8 * RATE:12 * RATE]) < 0.003                                                    # the echo left alone stays far below
    finally:
        aec.ferma()
