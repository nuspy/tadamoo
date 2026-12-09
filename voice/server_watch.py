"""The voice of the personality and the avatar live only while TaDaMoo's server runs: without it nothing writes what they would say. When the
server has not answered for a while and no voice conversation is open, they are unloaded; the next load comes, as always, from TaDaMoo. The speech
to text stays: dictation needs no server."""
from __future__ import annotations

import logging
import threading
import urllib.request
from typing import Callable

log = logging.getLogger("voice.server_watch")

CHECK_S = 15.0              # how often the server is asked
DOWN_CHECKS = 2             # how many unanswered checks in a row mean it is off
WAITING = ("tts", "avatar")


def server_up(base_url: str, timeout: float = 3.0) -> bool:
    try:
        with urllib.request.urlopen(base_url.rstrip("/") + "/health", timeout=timeout) as r:
            return 200 <= r.status < 500
    except Exception:  # noqa: BLE001 (any failure to answer is "not up")
        return False


def run(functions, base_url: Callable[[], str], talking: Callable[[], bool], stop: threading.Event,
        up: Callable[[str], bool] = server_up, every: float = CHECK_S) -> None:
    """Until `stop`: count the unanswered checks; at DOWN_CHECKS, with no conversation open, the voice and the avatar are released once."""
    down = 0
    while not stop.wait(every):
        if up(base_url()):
            down = 0
            continue
        down += 1
        if down == DOWN_CHECKS:
            if talking():
                down -= 1                                      # a conversation is open: ask again at the next check
                continue
            gone = functions.release(WAITING)
            if gone:
                log.info("TaDaMoo is off: %s unloaded until it is on again", ", ".join(gone))
