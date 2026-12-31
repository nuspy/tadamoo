"""What TaDaMoo adds to Service: the standby, the request log, the technical session's slot, the heavy hold and the limits it reads from its options."""
from __future__ import annotations

from serve.util.logbuf import LogBuffer


VISION_START = "<|vision_start|>"


REPEAT_NGRAM = (12, 4, 2000)


STANDBY_MESSAGE = ("no model is loaded yet: choose one in the Loader (the web page's Loader tab, or the desktop app) "
                   "and press Load")


def voice_first(svc) -> None:
    """Before any start of the model's engine: the voice functions that load at the Load load first (serve/voice_loader.py). A mock engine has
    nothing to start, so it leaves the voice service alone."""
    if hasattr(svc.engine, "restart"):
        from serve import voice_loader
        voice_loader.ensure_first(svc)


class ServiceTadamoo:

    @property
    def logs(self) -> LogBuffer:
        return self._logs

    @logs.setter
    def logs(self, buffer: LogBuffer) -> None:
        """The buffer behind GET /api/logs; every line added to it is copied to the request log."""
        self._logs = buffer
        if buffer is not None:
            buffer.sink = self.log_line

    def log_line(self, src: str, lvl: str, msg: str) -> None:
        """A server or engine line, for the request log (no request: it is the server's own doing)."""
        self.reqlog.add(None, "engine" if src == "eng" else "server", {"level": lvl}, msg)

    def hardware_now(self) -> dict | None:
        """The hardware figures the sampler last read (cards, RAM, CPU), or None when there are none."""
        tel = getattr(self, "telemetry", None)
        if tel is None:
            return None
        snap = tel.snapshot()
        now = snap.get("now") or {}
        names = {g.get("index"): g.get("name") for g in (snap.get("static") or {}).get("gpus") or []}

        def mib(v):
            return round(v / 2 ** 20) if isinstance(v, (int, float)) else None
        gpus = []
        for g in now.get("gpus") or []:
            card = {"index": g.get("index"), "name": names.get(g.get("index")), "used_mib": mib(g.get("mem_used")),
                    "total_mib": mib(g.get("mem_total")), "util_pct": g.get("util"), "temp_c": g.get("temp"),
                    "power_w": g.get("power")}
            gpus.append({k: v for k, v in card.items() if v is not None})
        out = {}
        if gpus:
            out["gpus"] = gpus
        if isinstance(now.get("ram_used"), (int, float)) and isinstance(now.get("ram_total"), (int, float)):
            out["ram"] = {"used_mib": mib(now["ram_used"]), "total_mib": mib(now["ram_total"])}
        if isinstance(now.get("cpu"), (int, float)):
            out["cpu_pct"] = round(now["cpu"], 1)
        return out or None

    def apply_limits(self, a) -> None:
        """The limits of the thinking and the answer from the parsed options (the start, and a reload from the Loader)."""
        if getattr(a, "answer_room", None) is not None:      # 0, "auto" or a number of tokens
            self.answer_room = a.answer_room
        self.reasoning_effort = getattr(a, "reasoning_effort", None)
        self.terse = bool(getattr(a, "terse", False))
        self.reasoning_wrap_up_mode = getattr(a, "reasoning_wrap_up", None) or "model"
        value = getattr(a, "thinking_loop_tokens", None)
        if isinstance(value, int) and not isinstance(value, bool):
            self.thinking_loop_tokens = value
        value = getattr(a, "thinking_max_codeblocks", None)
        if isinstance(value, int) and not isinstance(value, bool):
            self.thinking_max_codeblocks = value
        n, times, window = (getattr(a, "thinking_passage_loop_" + k, None) for k in ("tokens", "times", "window"))
        if all(isinstance(v, int) and not isinstance(v, bool) for v in (n, times, window)):
            self.think_ngram = (n, times, window) if n > 0 and times > 0 and window > 0 else None
        n, times, window = (getattr(a, "passage_loop_" + k, None) for k in ("tokens", "times", "window"))
        if all(isinstance(v, int) and not isinstance(v, bool) for v in (n, times, window)):
            self.repeat_ngram = (n, times, window) if n > 0 and times > 0 and window > 0 else None

    def answer_cap(self, req) -> int:
        """The request's `max_answer_tokens`: the most the answer text may take, not counting the thinking (0: none); ValueError for a
        value that is not a whole number. 0 or -1 = no limit. The reply ends as "length" when it is reached."""
        value = (req if isinstance(req, dict) else {}).get("max_answer_tokens")
        if value is None:
            return 0
        if isinstance(value, float) and value.is_integer():
            value = int(value)
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"max_answer_tokens: a whole number of tokens (0 or -1 = no limit), not {value!r}")
        return max(value, 0)

    heavy_hold: str | None = None                        # why the engine is kept asleep or unloaded (a heavy job runs); None when nothing keeps it so

    def wake_now(self):
        """Wake the engine if it sleeps, for whoever put it to sleep on purpose."""
        with self.fifo:
            if getattr(self.engine, "asleep", False) is True:
                self._wake()

    def start_telemetry(self):
        """Start the hardware sampler behind GET /metrics, including this server's speeds."""
        if getattr(self, "telemetry", None) is None:
            from serve.util.telemetry import Telemetry
            self.telemetry = Telemetry(extra=self.telemetry_extra, gpu_indices=getattr(self, "gpu_indices", None) or [0])

    def vram_explorer(self):
        """The VRAM Explorer's collectors, made at the first request."""
        if getattr(self, "_vram_explorer", None) is None:
            from serve.vram_explorer import VramExplorer
            self._vram_explorer = VramExplorer()
        return self._vram_explorer

    def _side_slot(self) -> int | None:
        """The technical session's slot among the engine's batch slots; None when it has none."""
        side = getattr(self.engine, "side_slot", None)
        return side if isinstance(side, int) and not isinstance(side, bool) else None

    def _slot_context(self, slot: int) -> int:
        """The context `slot` holds."""
        of = getattr(self.engine, "slot_context", None)
        return int(of(slot)) if callable(of) else int(self.engine.max_context)

    def _free_slot(self, taken: set, total: int) -> int | None:
        """The lowest slot no request holds, apart from the technical session's (only its own calls run there)."""
        side = self._side_slot()
        return next((i for i in range(total) if i not in taken and i != side), None)

    def _claim_side(self, st: dict) -> None:
        """A request the engine runs in the technical session holds that slot in the table."""
        served, side = getattr(self.engine, "served_slot", None), self._side_slot()
        if side is None or not callable(served):
            return
        with self.status_lock:
            if served() == "side":
                st["slot"] = side
            elif st.get("slot") == side:
                st["slot"] = None

    def _count_side(self, sampling: dict, done: dict, seconds: float) -> None:
        """One call that asked for the technical session, counted under the use it named: whether the session served it or an ordinary
        slot did, whether it ended cut off or was cancelled, and the time it took."""
        if sampling.get("cache_slot") not in ("side", "side_only") or not isinstance(sampling.get("side_use"), str):
            return
        with self.status_lock:
            row = self.side_stats.setdefault(sampling["side_use"], {"calls": 0, "main": 0, "cut": 0, "cancelled": 0, "seconds": 0.0})
            row["calls"] += 1
            row["main"] += done.get("cache_slot") != "side"
            row["cut"] += done.get("finish") == "length"
            row["cancelled"] += done.get("finish") == "cancel"
            row["seconds"] = round(row["seconds"] + seconds, 3)

    def _call_function(self, sampling: dict | None) -> str:
        """What a call of the loaded model was for, in the usage log: the function its request names, the use of the technical session, a step of a conversation
        (its calls carry the conversation's id), another job of TaDaMoo (they carry a request's), or a program that is not TaDaMoo."""
        ctx = self.request_ctx
        use = (sampling or {}).get("side_use")
        return (getattr(ctx, "function", None) or (use if isinstance(use, str) else "") or ("executor" if getattr(ctx, "session", None) else "")
                or ("harness" if getattr(ctx, "request", None) else "external"))

    def side_stats_view(self) -> dict:
        with self.status_lock:
            return {k: dict(v) for k, v in self.side_stats.items()}

    def side_slot_info(self) -> dict | None:
        """The technical session as the status routes show it: {"slot": index, "context": tokens}, or None."""
        side = self._side_slot()
        return None if side is None else {"slot": side, "context": self._slot_context(side)}
