"""Dictation in the voice service, in the user's interactive session (the clipboard history is a program of its own: clipboard_service.py).

It needs the desktop (global hotkeys, clipboard, paste) and does not depend on the voice-function plan, so it starts with the service as soon
as the HTTP server is up; one that cannot start logs why and the service goes on. The overlay is a Tk window and its loop must run on the main
thread: `serve` calls `Features.run_ui` there. Settings read again from voice.json reach `sync`."""
from __future__ import annotations

import logging
import threading

import voice  # noqa: F401  (puts voice/ on sys.path so that `callbridge` imports by that name)

log = logging.getLogger("voice.desktop")


class Features:
    """What the service started: the overlay and the dictation manager (each None when it could not be built)."""

    def __init__(self, config, stop_event: threading.Event):
        self.config = config
        self.stop_event = stop_event
        self.overlay = None
        self.dictation = None
        self._lock = threading.Lock()
        self._wanted = None                 # (enabled, hotkey) the dictation was last started or stopped for
        self._stopped = False

    def sync(self) -> None:
        """Apply a changed dictation setting (on or off, another hotkey) without restarting the service."""
        with self._lock:
            d = self.dictation
            if d is None or self._stopped:
                return
            wanted = (bool(self.config.dictation_enabled), self.config.dictation_hotkey)
            if wanted == self._wanted:
                return
            self._wanted = wanted
            try:
                if d.active:
                    d.stop()
                d.start()
            except Exception as e:  # noqa: BLE001 (a failing hotkey change must not reach the request that read the settings)
                log.error("dictation: the new settings were not applied: %s", e)

    def run_ui(self, stop: threading.Event) -> None:
        """Hold the calling (main) thread until `stop`: the overlay loop when there is one, else a plain wait. A loop that raises or returns
        early leaves the plain wait; dictation does not depend on the overlay."""
        if self.overlay is not None:
            try:
                self.overlay.mainloop()
            except Exception as e:  # noqa: BLE001 (no display, a Tk error)
                log.error("overlay loop ended with an error, running without it: %s", e)
        while not stop.wait(0.5):
            pass

    def stop(self) -> None:
        """Unhook the hotkeys and end the overlay loop. Safe to call twice."""
        with self._lock:
            if self._stopped:
                return
            self._stopped = True
        if self.dictation is not None:
            try:
                self.dictation.stop()
            except Exception as e:  # noqa: BLE001
                log.error("dictation did not stop cleanly: %s", e)
        if self.overlay is not None:
            try:
                self.overlay.quit()
            except Exception as e:  # noqa: BLE001
                log.error("overlay did not stop cleanly: %s", e)


def start(config, stop_event: threading.Event, desktop=None) -> Features:
    """Build the overlay and start dictation (when `dictation_enabled`). `desktop` is for tests."""
    features = Features(config, stop_event)
    try:
        if desktop is None:
            from callbridge.desktop import platform
            desktop = platform()
        usable, why = desktop.available()
    except Exception as e:  # noqa: BLE001
        log.error("desktop features are off: no desktop layer (%s)", e)
        return features
    if usable:
        try:
            features.overlay = desktop.new_overlay()
        except Exception as e:  # noqa: BLE001
            log.warning("no overlay window: %s", e)
    else:
        log.warning("no overlay window and no global hotkeys: %s", why)
    try:
        from callbridge.dictation import DictationManager
        features.dictation = DictationManager(config, overlay=features.overlay, desktop=desktop)
        features._wanted = (bool(config.dictation_enabled), config.dictation_hotkey)
        features.dictation.start()
    except Exception as e:  # noqa: BLE001
        log.error("dictation is off: %s", e)
    if features.overlay is not None:
        threading.Thread(target=_quit_on_stop, args=(features.overlay, stop_event), name="voice-overlay-quit", daemon=True).start()
    return features


def _quit_on_stop(overlay, stop_event: threading.Event) -> None:
    stop_event.wait()
    overlay.quit()
