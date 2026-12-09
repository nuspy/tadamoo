"""The clipboard history (Ctrl+Alt+arrows) as a program of its own: no models, no server, so it can stay on while TaDaMoo and the voice are
off. The tray starts it and ends it (a job object of its own). One copy only: a second one started while the first runs leaves at once, so the
hotkeys are never taken twice. The overlay is a Tk window and its loop runs on the main thread."""
from __future__ import annotations

import argparse
import logging
import sys
import threading

import voice  # noqa: F401  (puts voice/ on sys.path so that `callbridge` imports by that name)

log = logging.getLogger("voice.clipboard")
MUTEX = "Local\\TaDaMooClipboardHistory"


def only_copy() -> object | None:
    """A handle that holds the name while this copy runs, or None when another copy has it (or the platform has no such names)."""
    if sys.platform != "win32":
        return object()
    import ctypes
    kernel = ctypes.windll.kernel32
    handle = kernel.CreateMutexW(None, False, MUTEX)
    if not handle or kernel.GetLastError() == 183:          # ERROR_ALREADY_EXISTS
        return None
    return handle


def main(argv=None) -> int:
    argparse.ArgumentParser(description=__doc__).parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s", stream=sys.stderr)
    held = only_copy()
    if held is None:
        log.info("the clipboard history already runs: this copy leaves")
        return 0
    from callbridge.clipboard_history import ClipboardHistory
    from callbridge.desktop import platform
    desktop = platform()
    usable, why = desktop.available()
    if not usable:
        log.error("no global hotkeys here: %s", why)
        return 1
    overlay = None
    try:
        overlay = desktop.new_overlay()
    except Exception as e:  # noqa: BLE001 (the history works without its card)
        log.warning("no overlay window: %s", e)
    history = ClipboardHistory(overlay=overlay, desktop=desktop)
    history.start()
    sys.stdout.write("ready\n")
    sys.stdout.flush()
    stop = threading.Event()
    try:
        if overlay is not None:
            try:
                overlay.mainloop()
                return 0                                       # the card's loop was ended: the program ends with it
            except Exception as e:  # noqa: BLE001 (no display, a Tk error: the history goes on without its card)
                log.error("overlay loop ended with an error, running without it: %s", e)
        while not stop.wait(0.5):                             # until the tray ends it (its job object)
            pass
    except KeyboardInterrupt:
        pass
    finally:
        history.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
