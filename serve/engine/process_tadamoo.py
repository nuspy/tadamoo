"""What TaDaMoo adds to Service: the standby, the request log, the technical session's slot, the heavy hold and the limits it reads from its options."""
from __future__ import annotations

import threading

from serve.engine.process_batch import SLOT_MARGIN


class EngineTadamoo:

    def _pick(self, meet, size, session, pin_session, turns, side, prefer=None):
        """pick_slot, naming the technical session's lane only when it is asked for (pick_slot keeps upstream's arguments)."""
        if side:
            return self.pick_slot(meet, size, session, pin_session, turns, side=True)
        return self.pick_slot(meet, size, session, pin_session, turns, prefer)

    side_slot = None                     # INFO side_slot: the technical session's slot, among the batch slots, if the engine has one

    slot_ctx: tuple = ()                 # INFO slot_contexts: each batch slot's context

    side_queued = 0                      # side-routed requests waiting for the side slot

    def main_slots(self) -> list[int]:
        """The slots ordinary requests run in: every batch slot but the technical session's."""
        return [b for b in range(self.batch) if b != self.side_slot]

    def slot_context(self, slot: int) -> int:
        """The tokens a prompt and its answer may take in `slot`."""
        if 0 <= slot < len(self.slot_ctx):
            return self.slot_ctx[slot]
        return int((getattr(self, "info", None) or {}).get("slot_context") or 0) or self.max_context

    def side_context(self) -> int:
        """The technical session's context; 0 when the engine has none."""
        return self.slot_context(self.side_slot) if self.side_slot is not None else 0

    def served_slot(self) -> str | None:
        """Which kind of slot served this thread's last request: "side", "main", or None before one."""
        return getattr(self.__dict__.setdefault("_stl", threading.local()), "served", None)

    def _route_side(self, ids, max_new: int, sampling: dict | None, clip: bool) -> tuple[bool, int]:
        """(whether a request asking for the technical session goes there, its max_new). It stays out of it, for the
        ordinary slots, when the engine has none or the prompt and the answer do not fit its context."""
        asked = (sampling or {}).get("cache_slot") == "side"
        room = self.side_context() - SLOT_MARGIN - len(ids)
        if not asked or self.side_slot is None or room < 1 or not (clip or max_new <= room):
            return False, max_new
        return True, min(max_new, room)

