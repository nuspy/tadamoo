"""The speech recognizer of a cloud provider, in the shape the voice sessions read a recognizer (callbridge/engines/whisper_stt.NativeSttClient): a session whose
speech recognition is the cloud's is given this in place of the shared Whisper process. The recognition itself is callbridge/cloud_speech.py."""
from __future__ import annotations

import logging

from .. import cloud_speech

log = logging.getLogger("callbridge.engines.cloud_stt")


class CloudSttEngine:
    """Same calls as WhisperSttEngine and SharedSttEngine that a session makes; nothing to load or keep in memory."""

    def __init__(self, cfg, adapter=None) -> None:
        self._cfg = cfg
        self._adapter = adapter if adapter is not None else cloud_speech.adapter(getattr(cfg, "cloud_stt_provider", ""), "stt")
        self.model_name = "cloud"
        self.device = "cloud"

    @property
    def loaded(self) -> bool:
        return self._adapter is not None

    pid = None

    def load(self) -> None:
        if self._adapter is None:
            raise cloud_speech.SpeechError("the cloud speech recognition is not set up: choose a provider with a key")

    def reconfigure(self, cfg) -> None:
        self._cfg = cfg
        self._adapter = cloud_speech.adapter(getattr(cfg, "cloud_stt_provider", ""), "stt")

    def controlla(self) -> str:
        return "" if self._adapter is not None else "no cloud provider"

    def runtime_info(self) -> dict:
        return {"model": self.model_name, "device": "cloud", "loaded": self.loaded}

    def chiudi(self) -> None:
        pass

    def transcribe_detailed(self, audio_f32_16k, lang=None, word_timestamps: bool = False, detect: bool = False, allowed=None, prompt: str = "") -> dict:
        """{text, language, language_prob, segments}: the language the person asked for, else the one the words show, kept to the enabled ones."""
        self.load()
        out = self._adapter.transcribe(audio_f32_16k, lang, prompt)
        if allowed and out.get("language") and out["language"] not in allowed:
            out = {**out, "language": "", "language_prob": 0.0}
        return {**out, "segments": []}

    def transcribe(self, audio_f32_16k, lang=None, prompt: str = "") -> str:
        return self.transcribe_detailed(audio_f32_16k, lang, prompt=prompt)["text"]
