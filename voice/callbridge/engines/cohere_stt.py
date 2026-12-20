"""Cohere Transcribe 2 (2B and Nano) as an STT engine with the interface of `WhisperSttEngine`: what `dictation_stt_helper` calls.

It runs in the helper process of its own Python environment (transformers 5.27 or newer, Python 3.11 or newer), not in the bridge. The weights are read from
`<models folder>/stt/<model id>/`; nothing is downloaded here. The model knows fourteen languages; a language it does not know is an error that names it, never a
silent guess."""
from __future__ import annotations

import logging
import threading
import time

import numpy as np

from .. import models_store

log = logging.getLogger("callbridge.engines.cohere_stt")

#: variant -> model id of the models store
MODEL_IDS = {"2b": "cohere-transcribe-2", "nano": "cohere-transcribe-2-nano"}
#: the languages of the model card
LANGUAGES = ("en", "fr", "de", "it", "es", "pt", "el", "nl", "pl", "zh", "ja", "ko", "vi", "ar")
SAMPLE_RATE = 16000
#: a reply never needs more tokens than this for the audio the bridge sends (a turn of speech, not a lecture)
MAX_NEW_TOKENS = 1024


class UnsupportedLanguage(ValueError):
    pass


def _torch_device(device: str) -> str:
    import torch
    return "cuda" if device == "cuda" and torch.cuda.is_available() else "cpu"


class CohereSttEngine:
    """The model loaded once and shared by the sessions."""

    def __init__(self, variant: str = "2b", device: str = "cuda", gpu_memory: str = "shared", compute_type: str = "auto",
                 mode: str = "clean") -> None:
        if variant not in MODEL_IDS:
            raise ValueError(f"unknown Transcribe 2 variant {variant!r}: 2b or nano")
        self.variant = variant
        self.model_name = MODEL_IDS[variant]
        self.gpu_memory = gpu_memory
        self.compute_type = compute_type
        self.mode = mode
        self.device = device
        self._model = None
        self._processor = None
        self._loaded_on: str | None = None
        self._half = False
        self._lock = threading.Lock()
        self._infer_lock = threading.Lock()

    @property
    def precision(self) -> str:
        if self._model is not None:
            return "float16" if self._half else "float32"
        return "float16" if self.device == "cuda" and self.compute_type in ("auto", "float16") else "float32"

    def load(self) -> None:
        with self._lock:
            if self._model is not None:
                return
            import torch
            from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor
            path = models_store.require(self.model_name)
            t0 = time.perf_counter()
            where = _torch_device(self.device)
            self._half = where == "cuda" and self.compute_type in ("auto", "float16")
            dtype = torch.float16 if self._half else torch.float32
            self._processor = AutoProcessor.from_pretrained(path)
            self._model = AutoModelForSpeechSeq2Seq.from_pretrained(path, dtype=dtype).to(where).eval()
            self._loaded_on = where
            self.device = where
            log.info("STT: Cohere Transcribe 2 '%s' ready on %s (%.1fs)", self.variant, where, time.perf_counter() - t0)

    def runtime_info(self) -> dict:
        return {"configured": f"{self.device}/{self.gpu_memory}", "would_load_on": self.device, "loaded": self._model is not None,
                "running_on": self._loaded_on, "model": self.model_name, "precision": self.precision}

    @staticmethod
    def check_language(lang: str | None) -> str | None:
        """`lang` as the model takes it (a two-letter code), None for the model's own detection; a language it does not know raises."""
        code = (lang or "").strip().lower().split("-")[0]
        if not code:
            return None
        if code not in LANGUAGES:
            raise UnsupportedLanguage(f"Cohere Transcribe 2 does not know the language '{code}' (it knows {', '.join(LANGUAGES)}): use Whisper for it")
        return code

    def transcribe(self, audio_f32_16k: np.ndarray, lang: str | None = None, prompt: str = "") -> str:
        return self.transcribe_detailed(audio_f32_16k, lang, prompt=prompt)["text"]

    def transcribe_detailed(self, audio_f32_16k: np.ndarray, lang: str | None = None, word_timestamps: bool = False, detect: bool = False,
                            allowed=None, prompt: str = "") -> dict:
        """`{text, segments}`: one segment spanning the audio (the model gives no segment times); with `detect` the language is the one asked for,
        else "" (the model detects but does not say which). Words with their times are not produced here."""
        code = self.check_language(lang)
        self.load()
        pcm = np.ascontiguousarray(audio_f32_16k, dtype=np.float32)
        with self._infer_lock:
            import torch
            inputs = self._processor.apply_transcription_request(pcm, language=code)
            inputs = inputs.to(self._model.device, dtype=self._model.dtype)
            with torch.inference_mode():
                out = self._model.generate(**inputs, max_new_tokens=MAX_NEW_TOKENS)
            text = self._processor.decode(out, skip_special_tokens=True, audio_chunk_index=inputs["audio_chunk_index"])[0]
            if self._loaded_on == "cuda":
                torch.cuda.empty_cache()
        text = (text or "").strip()
        result = {"text": text, "segments": [{"start_s": 0.0, "end_s": len(pcm) / SAMPLE_RATE, "text": text}] if text else []}
        if detect:
            result["language"] = code or ""
            result["language_prob"] = 1.0 if code else 0.0
        return result

    def chiudi(self) -> None:
        with self._lock:
            self._model = self._processor = None
            self._loaded_on = None
        try:
            import torch
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:                                              # noqa: BLE001 (no torch in this process: nothing to free)
            pass
