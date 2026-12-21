"""ZONOS3-Mini's clip to clone, from the Voice settings: `POST /api/voice/zonos3/clone?engine=zonos3|zonos3full&lang=<code>` with the clip as
multipart/form-data (field `file`), passed through to the voice service's /zonos3/clone in pieces, unread (serve/voice_avatar.py's relay), up
to CLIP_MAX. This PC only. The studio's other requests are JSON and go through voice_proxy.py; the engine's settings are
serve/voice_settings.py `zonos3`."""
from __future__ import annotations

import re
from urllib.parse import parse_qs, urlencode, urlsplit

from serve import voice_avatar

PATH = "/api/voice/zonos3/clone"
CLIP_MAX = 32 << 20
ENGINES = ("zonos3", "zonos3full")           # the light version clones from the speaker fingerprint, the complete one from the reference encoder
LANG = re.compile(r"[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})?")


def post(handler) -> None:
    if handler.remote_listener or not voice_avatar.settings.is_loopback(handler.client_address[0]):
        handler._discard_body()
        return voice_avatar._refuse(handler, 403, "forbidden", "Voices are cloned only on the PC the server runs on.")
    query = parse_qs(urlsplit(handler.path).query)
    engine = (query.get("engine") or [""])[0]
    lang = (query.get("lang") or [""])[0]
    if (engine and engine not in ENGINES) or (lang and not LANG.fullmatch(lang)) or set(query) - {"engine", "lang"}:
        handler._discard_body()
        return voice_avatar._refuse(handler, 400, "bad_request", "engine is zonos3 or zonos3full; lang is a language code.")
    asked = urlencode([(k, v) for k, v in (("engine", engine), ("lang", lang)) if v])
    voice_avatar.relay_upload(handler, CLIP_MAX, "/zonos3/clone" + ("?" + asked if asked else ""))
