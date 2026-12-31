"""Writes the pages of the diary (tadamoo/diary.py) when a day is over: one call for each conversation of that day, then the opening of the page. Like the learning of the
memories, the calls run in the technical session, or in the free moments of the model; a page that is interrupted goes on from the conversation it had reached."""
from __future__ import annotations

import threading
import time
from typing import Any, Callable, Dict, List, Optional

from tadamoo import digest, function_levels, side_uses
from tadamoo.diary import SELF, Diary, bounds, day_of, lines_from, opening_from, transcript_of
from tadamoo.side import side_context, side_extra_for

USE = "diary"
POLL_S, RETRY_S = 20.0, 600.0
SETTLE_S = 600.0                 # after midnight, before the day is taken as over
PLAIN_PART_CHARS = 24000         # what one call reads when there is no technical session to say its size


class NotNow(Exception):
    """No technical session and the model is busy."""


class DiaryWorker:
    def __init__(self, diary: Diary, client: Callable[[], Any], free: Callable[[], bool], said_between: Callable[[float, float], List[Dict[str, Any]]],
                 changes: Callable[[float, float], List[str]] = lambda a, b: [], clock: Callable[[], float] = time.time) -> None:
        self.diary, self.client, self.free, self.said_between, self.changes, self.clock = diary, client, free, said_between, changes, clock
        self.error, self.last, self.retry_at = "", 0.0, 0.0
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def _ask(self, client: Any) -> Callable[[List[Dict[str, Any]]], str]:
        def ask(prompt: List[Dict[str, Any]]) -> str:
            answer = int(side_uses.param(USE, "max_tokens"))
            side = side_extra_for(client, USE, sum(len(str(m["content"])) for m in prompt), answer)
            if not side and not self.free():
                raise NotNow
            self.last = time.time()
            reply = client.chat_completion(messages=prompt, temperature=0.0, timeout=side_uses.param(USE, "timeout_s"), response_format={"type": "json_object"},
                                           extra={**function_levels.extra(USE), **side})
            self.last = time.time()
            return reply["choices"][0]["message"].get("content") or ""
        return ask

    def step(self) -> bool:
        """One conversation of the day to write, or its opening; False when there is nothing to do now."""
        now = self.clock()
        if not self.diary.settings()["write"] or not side_uses.enabled(USE) or now < self.retry_at:
            return False
        day = self.diary.day_to_write()
        if day is None or (day == day_of(now - 86400) and now - bounds(day)[1] < SETTLE_S):
            return False
        start, end = bounds(day)
        client = self.client()
        ask, window = self._ask(client), side_context(client, USE)
        part = digest.part_chars(window, int(side_uses.param(USE, "max_tokens"))) - 3000 if window > 0 else PLAIN_PART_CHARS
        try:
            done = set(self.diary.read_already(day))
            for c in self.said_between(start, end):
                if c["id"] in done:
                    continue
                text = transcript_of(c["messages"])
                lines = lines_from(ask, day, c["title"], text, max(4000, part)) if text else []
                if any(x["id"] == c["id"] for x in self.said_between(start, end)):        # not deleted or made private while it was read
                    self.diary.add_lines(day, c["id"], c["title"], lines)
                return True
            if SELF not in done:
                self.diary.add_lines(day, SELF, "", [{"section": "self", "text": t} for t in self.changes(start, end)])
            page = next(iter(self.diary.pages(day, day)), None)
            opening, closed = opening_from(ask, day, page["lines"], self.diary.open_before(day)) if page else ("", [])
            self.diary.finish(day, opening, closed)
            self.error = ""
            return True
        except NotNow:
            return False
        except Exception as exc:                              # the model is busy, unloaded or gone, or its answer is no page: the day waits
            self.error, self.retry_at = f"{type(exc).__name__}: {exc}"[:200], now + RETRY_S
            return False

    def start(self) -> None:
        if self._thread is None or not self._thread.is_alive():
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, name="diary-worker", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                did = self.step()
            except Exception as exc:                          # a damaged file stops one round, not the server
                did, self.error = False, f"{type(exc).__name__}: {exc}"[:200]
            self._stop.wait(0.5 if did else POLL_S)

    def status(self) -> Dict[str, Any]:
        return {"writing": self.diary.day_to_write() if self.diary.settings()["write"] else None, "error": self.error}
