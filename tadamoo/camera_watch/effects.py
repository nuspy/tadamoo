"""The real effects of the alarm: the calls through the voice service, the siren and the voice on this PC, the notice and the question in the app.

The call is driven here line by line (`/external/*` of the voice service, origin `alarm`): the greeting says who calls and why, each thing the other
side says is answered with the same short line (the address again), and after a few turns the farewell closes it."""
from __future__ import annotations

import json
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, Optional

from tadamoo.integrations.call_api_client import CallAPICallClient, build_greeting, language_code

from .siren import Siren, Volume

REPLIES = 4                 # how many times the other side is answered before the farewell
LISTEN_S = 25.0
END_WAIT_S = 45.0


class RealEffects:
    def __init__(self, folder: Path | str, server: str = "http://127.0.0.1:7242", client: Optional[CallAPICallClient] = None, on_behalf_of: str = "") -> None:
        self.folder, self.server = Path(folder), server.rstrip("/")
        self.client = client or CallAPICallClient.from_environment()
        self.who = on_behalf_of
        self.siren = Siren(self.folder)
        self.volume = Volume()
        self._saved: Optional[tuple] = None
        self.logs: list = []

    # -- the app -----------------------------------------------------------------------------------------------
    def _post(self, path: str, body: Dict[str, Any], timeout: float = 10.0) -> Dict[str, Any]:
        req = urllib.request.Request(self.server + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read() or b"{}")

    def _get(self, path: str, timeout: float = 10.0) -> Dict[str, Any]:
        with urllib.request.urlopen(self.server + path, timeout=timeout) as r:
            return json.loads(r.read() or b"{}")

    def notify(self, title: str, text: str) -> None:
        self._post("/api/alerts", {"title": title, "text": text, "kind": "info"})

    def confirm(self, question: str, timeout_s: float) -> Optional[bool]:
        alert = self._post("/api/alerts", {"title": question, "text": "", "kind": "confirm",
                                            "options": [{"value": "yes", "label": "Sì, chiama", "label_en": "Yes, call"},
                                                        {"value": "no", "label": "No", "label_en": "No"}]})
        end = time.time() + timeout_s
        while time.time() < end:
            state = self._get(f"/api/alerts/{alert['id']}")
            if state.get("answer"):
                return state["answer"] == "yes"
            time.sleep(1.0)
        return None

    # -- the calls ---------------------------------------------------------------------------------------------
    def call(self, number: str, language: str, lines: Dict[str, str]) -> Dict[str, Any]:
        code = language_code(language)
        greeting = build_greeting(self.who, lines["alert"], "", "ai_behalf" if self.who else "ai", code)
        placed = self.client.place_call(number, greeting, lang=code or None, origin="alarm")
        if placed.get("status") != "calling" or not placed.get("call_id"):
            return {"status": "failed", "error": placed.get("error") or placed.get("reason") or placed.get("status")}
        cid = placed["call_id"]
        index, answered = -1, 0
        while answered < REPLIES:
            heard = self.client.heard(cid, after=index, timeout_s=LISTEN_S)
            if heard is None or heard.get("status") == "ended":
                return {"status": "ended", "call_id": cid}
            if heard.get("text"):
                index = int(heard.get("index", index))
                self.client.say(cid, lines["repeat"], reply_to=index)
                answered += 1
        self.client.say(cid, lines["bye"], final=True)
        end = time.time() + END_WAIT_S
        while time.time() < end:
            state = self.client.state(cid)
            if state is None or state.get("status") == "ended":
                return {"status": "ended", "call_id": cid}
            time.sleep(1.0)
        self.client.hangup(cid)
        return {"status": "ended", "call_id": cid}

    # -- the sound ---------------------------------------------------------------------------------------------
    def speak(self, text: str, language: str) -> None:
        from tadamoo.voice_tools import ServiceLink
        code, answer = ServiceLink().call("POST", "/brain/say", {"text": text, "lang": language}, 120.0)
        if code != 200:
            raise RuntimeError(f"the voice service did not speak: {answer.get('error') or code}")

    def siren_on(self, max_volume: bool) -> None:
        if max_volume and self._saved is None:
            self._saved = self.volume.get()
            self.volume.set(1.0, False)
        self.siren.start(loop=True)

    def siren_off(self) -> None:
        self.siren.stop()

    def restore_volume(self) -> None:
        if self._saved is not None:
            level, muted = self._saved
            self._saved = None
            self.volume.set(level, muted)

    def log(self, text: str) -> None:
        self.logs.append((time.time(), text))
        del self.logs[:-200]
