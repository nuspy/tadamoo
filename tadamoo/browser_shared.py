"""The browser of the person's own desktop that every conversation shares: one Chrome with a profile of TaDaMoo's, which keeps its sign-ins, and in it a window for each
conversation. The windows stay minimized while the agent works (`minimized`), or in view (`shown`), as chosen in Settings > Wallet; a minimized one comes to the front only
when the person is needed (`show`) and goes back after (`hide`). A page works at full speed there (`tab keep live`, tadamoo/browser_ab.py).

Conversations do not touch each other's pages: each has the pages it opened and the ones those open."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import urlparse

PORT = 9223
WINDOWS = ("minimized", "shown", "hidden")               # hidden: no window at all, a browser of the conversation's own (headless)


def default_window() -> str:
    """Minimized where the PC has a desktop; hidden on a server without one."""
    return "hidden" if sys.platform.startswith("linux") and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")) else "minimized"


def port_for(root: Path) -> int:
    """The debugging port of the browser of this data folder: another data folder (a test server) has another browser."""
    from serve.userdata import default_dir
    usual = default_dir(os.name, sys.platform, {k: v for k, v in os.environ.items() if k != "TADAMOO_DATA"}, str(Path.home()))
    if os.path.normcase(os.path.abspath(root)) == os.path.normcase(os.path.abspath(usual)):
        return PORT
    return PORT + 1 + int(hashlib.sha256(str(root).lower().encode("utf-8")).hexdigest(), 16) % 700


class SharedBrowser:
    def __init__(self, root: Path, minimized: bool = True, port: Optional[int] = None) -> None:
        self.root, self.minimized, self.port = Path(root), minimized, port or port_for(Path(root))
        self.url = f"http://127.0.0.1:{self.port}"
        self.profile = self.root / "browser-visible"      # its sign-ins
        self.mine: List[str] = []                         # the pages of this conversation, the first one opened by it
        self.shown = False                                # in front for the person now
        self._pid = 0

    # -- the browser -------------------------------------------------------------------------------------------------------------

    def answers(self) -> bool:
        try:
            with urllib.request.urlopen(self.url + "/json/version", timeout=2):
                return True
        except OSError:
            return False

    def start(self, executable: str, wait: float = 15.0) -> bool:
        """Whether the browser answers: started in the person's session when it is not running yet."""
        if self.answers():
            return True
        command = [executable, f"--remote-debugging-port={self.port}", f"--user-data-dir={self.profile}", "--no-first-run", "--no-default-browser-check",
                   "--disable-backgrounding-occluded-windows", "--disable-renderer-backgrounding", *(["--start-minimized"] if self.minimized else []), "--new-window", "about:blank"]
        try:
            from tadamoo.desktop import outside_desktop
            if outside_desktop():
                from tadamoo.desktop.bridge import call
                call("run_visible", {"command": command, "minimized": self.minimized})
            else:
                subprocess.Popen(command, **minimized_start(self.minimized))
        except Exception:
            return False
        end = time.monotonic() + wait
        while time.monotonic() < end:
            if self.answers():
                return True
            time.sleep(0.3)
        return False

    def end(self, wait: float = 10.0) -> None:
        """Closes the browser, with the pages of every conversation."""
        self._quietly(lambda: self.ask("Browser.close"))
        stop = time.monotonic() + wait
        while self.answers() and time.monotonic() < stop:
            time.sleep(0.2)
        time.sleep(0.5)                                   # it lets go of its files

    def ask(self, method: str, params: Optional[Dict[str, Any]] = None, timeout: float = 10.0) -> Dict[str, Any]:
        """One call to the browser itself, not to a page."""
        from tadamoo.browser import Cdp, WebSocket
        with urllib.request.urlopen(self.url + "/json/version", timeout=5) as r:
            path = urlparse(json.loads(r.read())["webSocketDebuggerUrl"]).path
        cdp = Cdp(WebSocket("127.0.0.1", self.port, path))
        try:
            return cdp.call(method, params or {}, timeout=timeout)
        finally:
            cdp.ws.close()

    # -- this conversation's pages ------------------------------------------------------------------------------------------------

    def new_page(self) -> str:
        """A page in a window of its own, minimized without taking the focus; its target id."""
        page = str(self.ask("Target.createTarget", {"url": "about:blank", "newWindow": True, **({"windowState": "minimized", "focus": False} if self.minimized else {})})["targetId"])
        self.mine.append(page)
        return page

    def pages(self) -> List[str]:
        """The pages of this conversation that are open now, the ones its pages opened included, oldest first."""
        open_now = [t for t in self.ask("Target.getTargets")["targetInfos"] if t.get("type") == "page"]
        known = set(self.mine)
        grown = True
        while grown:
            grown = False
            for t in open_now:
                if t["targetId"] not in known and t.get("openerId") in known:
                    self.mine.append(t["targetId"])
                    known.add(t["targetId"])
                    grown = True
        there = {t["targetId"] for t in open_now}
        return [p for p in self.mine if p in there]

    def leave(self, page: str) -> None:
        """Closes an empty page that nobody works on."""
        there = {t["targetId"]: t for t in (self._quietly(lambda: self.ask("Target.getTargets")) or {}).get("targetInfos", [])}
        if page not in self.mine and str((there.get(page) or {}).get("url")) == "about:blank":
            self._quietly(lambda: self.ask("Target.closeTarget", {"targetId": page}))

    def close(self) -> None:
        for page in self._quietly(self.pages) or []:
            self._quietly(lambda p=page: self.ask("Target.closeTarget", {"targetId": p}))
        self.mine.clear()

    @staticmethod
    def _quietly(fn: Callable[[], Any]) -> Any:
        try:
            return fn()
        except Exception:
            return None

    # -- its window ---------------------------------------------------------------------------------------------------------------

    def _window(self, page: str, state: str) -> None:
        window = self.ask("Browser.getWindowForTarget", {"targetId": page})
        if window["bounds"].get("windowState") != state:
            self.ask("Browser.setWindowBounds", {"windowId": window["windowId"], "bounds": {"windowState": state}})

    def show(self) -> None:
        """Puts the page the agent works on in front of the person."""
        pages = self._quietly(self.pages) or []
        if pages:
            self.shown = True
            self._quietly(lambda: self._window(pages[-1], "normal"))
            self._quietly(lambda: self.ask("Target.activateTarget", {"targetId": pages[-1]}))

    def hide(self) -> None:
        """Back to the taskbar, unless the person chose to see it work."""
        self.shown = False
        self.settle()

    def settle(self) -> None:
        """Minimizes the windows of this conversation that came up by themselves (a page that opens another brings its window up)."""
        if self.minimized and not self.shown:
            for page in self._quietly(self.pages) or []:
                self._quietly(lambda p=page: self._window(p, "minimized"))

    def picture(self, take: Callable[[], bytes], title: str = "") -> bytes:
        """`take` with the window painted, though it is minimized: transparent and behind the others for that moment."""
        if not self.minimized or self.shown:
            return take()
        parked = self._park("park", title)
        if not parked:                                          # no way to do it here: the window is opened for that moment
            pages = self.pages()
            if pages:
                self._window(pages[-1], "normal")
        try:
            time.sleep(0.15)
            return take()
        finally:
            if parked:
                self._park("unpark", title)
            else:
                self.settle()

    def _park(self, state: str, title: str) -> int:
        try:
            if not self._pid:
                self._pid = next(int(p["id"]) for p in self.ask("SystemInfo.getProcessInfo")["processInfo"] if p["type"] == "browser")
            from tadamoo.desktop import outside_desktop, window
            if outside_desktop():
                from tadamoo.desktop.bridge import call
                return int(call("browser_window", {"pid": self._pid, "state": state, "title": title}) or 0)
            return window.set_state(self._pid, state, title)
        except Exception:
            return 0


def minimized_start(minimized: bool) -> Dict[str, Any]:
    """The arguments of subprocess.Popen that start a Windows program in the taskbar without taking the focus."""
    if not minimized or sys.platform != "win32":
        return {}
    info = subprocess.STARTUPINFO()
    info.dwFlags, info.wShowWindow = subprocess.STARTF_USESHOWWINDOW, 7
    return {"startupinfo": info}
