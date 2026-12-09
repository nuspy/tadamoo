"""The sound card's own underflows and overflows, which PortAudio reports in the callbacks' status, are counted and said in the log with the
times of their bursts: the audio handed to the card can be whole and still crackle there."""
import logging
import types

import numpy as np

from callbridge.audio_hfp import SPEAKING_LEVEL, HfpAudioIO


def flags(**kw):
    return types.SimpleNamespace(**{"output_underflow": False, "input_overflow": False, **{k: True for k in kw}}) if kw else None


def io():
    return HfpAudioIO(0, 1, 16000, 100)


def test_an_underflow_while_the_voice_plays_is_counted_and_logged_with_its_time(caplog):
    a = io()
    out = np.zeros((160, 1), dtype=np.float32)
    a.out_level = SPEAKING_LEVEL * 10
    for _ in range(3):
        a._cb_out(out, 160, None, flags(output_underflow=1))
    a._cb_in(np.zeros((160, 1), dtype=np.float32), 160, None, flags(input_overflow=1))
    with caplog.at_level(logging.WARNING, logger="callbridge.audio"):
        a._log_glitches()
    assert "3 output underflow while the voice played, 1 bursts:" in caplog.text
    assert "1 input overflow" in caplog.text


def test_an_underflow_in_the_silence_between_answers_and_a_clean_session_say_nothing(caplog):
    a = io()
    a.out_level = 0.0
    a._cb_out(np.zeros((160, 1), dtype=np.float32), 160, None, flags(output_underflow=1))
    a._cb_out(np.zeros((160, 1), dtype=np.float32), 160, None, flags())
    with caplog.at_level(logging.WARNING, logger="callbridge.audio"):
        a._log_glitches()
    assert "audio device" not in caplog.text
