"""Our own copy of a program a knowledge feature runs (MinIO for the images, PostgreSQL for the database), one per programs folder: kept while it is
used, stopped by a background sweep once nothing has used it for `idle_s`, and stopped with the server."""
from __future__ import annotations

import threading
import time
from typing import Callable, Dict


class IdleServices:
    def __init__(self, thread_name: str, idle_s: float, sweep_s: float) -> None:
        self.thread_name, self.idle_s, self.sweep_s = thread_name, idle_s, sweep_s
        self.shared: Dict[str, object] = {}         # the copy of each programs folder: an API is made again at each request, the process it started is not
        self.last_used: Dict[str, float] = {}
        self._started = False
        self._lock = threading.Lock()

    def stop_all(self) -> None:
        """Stops the processes this server started (called when the server ends)."""
        for service in list(self.shared.values()):
            try:
                service.stop()
            except Exception:                                   # a process that is already gone is stopped
                pass
        self.shared.clear()

    def touch(self, key: str, clock: Callable[[], float] = time.time) -> None:
        self.last_used[key] = clock()

    def sweep(self, clock: Callable[[], float] = time.time) -> None:
        """Stops a running copy of ours that went unused for `idle_s`: called by the background sweeper, and directly by tests."""
        now = clock()
        for key, service in list(self.shared.items()):
            try:
                if service.running() and now - self.last_used.get(key, now) > self.idle_s:
                    service.stop()
            except Exception:                                    # a process already gone, or one that refuses to stop, is not this sweep's problem
                pass

    def ensure_sweeper(self) -> None:
        with self._lock:
            if self._started:
                return
            self._started = True

            def loop() -> None:
                while True:
                    time.sleep(self.sweep_s)
                    self.sweep()
            threading.Thread(target=loop, daemon=True, name=self.thread_name).start()
