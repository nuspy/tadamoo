"""The Diary block of Settings > Memories: the pages, the two switches, taking a line or everything away. Only the PC the server runs on reaches it, like the memories."""
from __future__ import annotations

from typing import Any, Dict

from tadamoo.diary import Diary, DiaryError, valid_day

PAGES = 7                       # pages one answer gives


class DiaryApi:
    def __init__(self, diary: Diary, worker: Any = None) -> None:
        self.diary, self.worker = diary, worker

    def overview(self, before: str = "", query: str = "") -> Dict[str, Any]:
        rows = self.diary.pages(last=valid_day(before) if before else "", query=query, limit=PAGES + 1)
        return {"settings": self.diary.settings(), "pages": rows[:PAGES], "older": rows[PAGES]["day"] if len(rows) > PAGES else "",
                "worker": self.worker.status() if self.worker is not None else {"writing": None, "error": ""}}

    def post(self, action: str, req: Dict[str, Any]) -> Dict[str, Any]:
        if action == "settings":
            return {"settings": self.diary.set_settings(req)}
        if action == "delete":
            if not self.diary.delete_line(str(req.get("id") or "")):
                raise DiaryError("that line is not there any more")
            return {"deleted": 1}
        if action == "clear":
            if req.get("confirm") is not True:
                raise DiaryError("deleting the whole diary needs the confirmation")
            return {"deleted": self.diary.clear()}
        raise DiaryError("unknown action")
