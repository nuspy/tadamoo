"""A voice sample to clone a voice from, for the engines that keep the sample (XTTS v2, Qwen3-TTS): `POST /api/voice/clone-sample` with
multipart/form-data (`file`, `name`, and `transcript` when the person wrote what is said), passed through to the voice service's
/voices/clone/upload in pieces, unread (serve/voice_avatar.py's relay), up to SAMPLE_MAX. A voice of that name is replaced, which is also how a
voice is made again. This PC only. The list and the removal of voices are JSON and go through voice_proxy.py."""
from __future__ import annotations

from serve import voice_avatar

PATH = "/api/voice/clone-sample"
SAMPLE_MAX = 25 << 20


def post(handler) -> None:
    if handler.remote_listener or not voice_avatar.settings.is_loopback(handler.client_address[0]):
        handler._discard_body()
        return voice_avatar._refuse(handler, 403, "forbidden", "Voices are cloned only on the PC the server runs on.")
    voice_avatar.relay_upload(handler, SAMPLE_MAX, "/voices/clone/upload")
