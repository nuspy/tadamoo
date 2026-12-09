"""The VAD and Smart Turn run on one onnxruntime thread without spinning: they are tiny and run every few milliseconds, and onnxruntime's
default pool (a thread per core, spinning between runs) kept every core busy while the microphone was listened to."""
import onnxruntime as ort

from callbridge.engines import whisper_stt


def test_the_vad_session_has_one_thread_and_does_not_spin(monkeypatch):
    seen = {}

    class Session:
        def __init__(self, path, opts=None, providers=None):
            seen["opts"] = opts

    monkeypatch.setattr(ort, "InferenceSession", Session)
    whisper_stt.SileroVad("x.onnx")
    opts = seen["opts"]
    assert opts is not None and opts.intra_op_num_threads == 1 and opts.inter_op_num_threads == 1
    assert opts.get_session_config_entry("session.intra_op.allow_spinning") == "0"
