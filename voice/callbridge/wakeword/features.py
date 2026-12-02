"""openWakeWord's audio features: 16 kHz audio -> 32 mel bands every 10 ms -> one 96-number embedding every 80 ms (a window of 76 mel frames,
moved by 8). The steps and the mel transform follow openWakeWord's AudioFeatures (Apache 2.0). The mel model scales each piece of audio it is
given by that piece's own loudest value, so the frames depend on how the audio is cut: training (`live`) and listening (`Stream`) both cut it
the live way, 80 ms at a time with 30 ms before it, so the network is trained on what it will hear. Only onnxruntime on the CPU, one thread each."""
from __future__ import annotations

import os

import numpy as np

RATE = 16000
CHUNK = 1280                    # 80 ms: one embedding per chunk
MEL_CONTEXT = 160 * 3           # the samples before a chunk that its mel frames need
WINDOW = 76                     # mel frames per embedding
STEP = 8                        # mel frames between embeddings
FRAMES = 16                     # embeddings the network reads (1.28 s)
DIM = 96
CLIP_SAMPLES = 33280            # 2.08 s: the shortest clip that gives FRAMES embeddings


class Features:
    """The two models, loaded from the `wake` model folder."""

    def __init__(self, folder: str):
        import onnxruntime as ort
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 1
        opts.inter_op_num_threads = 1
        cpu = ["CPUExecutionProvider"]
        self._mel = ort.InferenceSession(os.path.join(folder, "melspectrogram.onnx"), opts, providers=cpu)
        self._emb = ort.InferenceSession(os.path.join(folder, "embedding_model.onnx"), opts, providers=cpu)

    def mel(self, pcm16: np.ndarray) -> np.ndarray:
        """(frames, 32) for int16-valued samples."""
        x = np.asarray(pcm16, dtype=np.float32).reshape(1, -1)
        spec = np.squeeze(self._mel.run(None, {"input": x})[0])
        return (spec / 10 + 2).reshape(-1, 32)

    def embed(self, mel: np.ndarray) -> np.ndarray:
        """(n, 96): one embedding per window of WINDOW mel frames, every STEP frames."""
        starts = range(0, mel.shape[0] - WINDOW + 1, STEP)
        if not len(starts):
            return np.zeros((0, DIM), np.float32)
        batch = np.stack([mel[i:i + WINDOW] for i in starts])[..., None].astype(np.float32)
        return self._emb.run(None, {"input_1": batch})[0].reshape(-1, DIM)

    def live(self, audio: np.ndarray) -> np.ndarray:
        """(n, 96): the embeddings the live stream gives for `audio` (float, -1..1, 16 kHz), one per whole 80 ms after the first second and a half."""
        pcm = to_pcm16(audio)
        mels = [self.mel(pcm[i - MEL_CONTEXT:i + CHUNK])[-STEP:] for i in range(MEL_CONTEXT, len(pcm) - CHUNK + 1, CHUNK)]
        if not mels:
            return np.zeros((0, DIM), np.float32)
        mel = np.concatenate(mels)
        if mel.shape[0] < WINDOW:
            return np.zeros((0, DIM), np.float32)
        extra = (mel.shape[0] - WINDOW) % STEP
        return self.embed(mel[extra:])

    def tail(self, audio: np.ndarray, n: int = FRAMES) -> np.ndarray:
        """The last `n` live embeddings of `audio`; fewer when it is short."""
        return self.live(audio)[-n:]


def to_pcm16(audio: np.ndarray) -> np.ndarray:
    return np.clip(np.asarray(audio, dtype=np.float32) * 32767, -32768, 32767)


class Stream:
    """The live features: chunks of 80 ms in, the last FRAMES embeddings out. `prime` rebuilds them from audio already heard, so a phrase that
    began before the voice detector opened is still whole."""

    def __init__(self, features: Features):
        self.f = features
        self.raw = np.zeros(0, np.float32)          # int16-valued samples kept for the mel context
        self.mel = np.zeros((0, 32), np.float32)
        self.emb = np.zeros((0, DIM), np.float32)

    def prime(self, audio: np.ndarray) -> None:
        pcm = to_pcm16(audio)
        usable = MEL_CONTEXT + ((len(pcm) - MEL_CONTEXT) // CHUNK) * CHUNK
        pcm = pcm[len(pcm) - usable:]
        self.raw = pcm[-(CHUNK + MEL_CONTEXT):]
        mels = [self.f.mel(pcm[i - MEL_CONTEXT:i + CHUNK])[-STEP:] for i in range(MEL_CONTEXT, len(pcm) - CHUNK + 1, CHUNK)]
        self.mel = np.concatenate(mels)[-(WINDOW + STEP * (FRAMES - 1)):] if mels else np.zeros((0, 32), np.float32)
        self.emb = self.f.embed(self.mel)[-FRAMES:]

    def push(self, chunk: np.ndarray) -> None:
        pcm = to_pcm16(chunk)
        self.raw = np.concatenate([self.raw, pcm])[-(CHUNK + MEL_CONTEXT):]
        if len(self.raw) < CHUNK + MEL_CONTEXT:
            return
        self.mel = np.concatenate([self.mel, self.f.mel(self.raw)[-STEP:]])[-(WINDOW + STEP * (FRAMES - 1)):]
        if self.mel.shape[0] >= WINDOW:
            new = self.f.embed(self.mel[-WINDOW:])
            self.emb = np.concatenate([self.emb, new])[-FRAMES:]

    def ready(self) -> bool:
        return self.emb.shape[0] == FRAMES

    def window(self) -> np.ndarray:
        return self.emb
