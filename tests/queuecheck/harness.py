"""What the queue tests share: a test server on its own data folder under D:/TMP/queue_tests, a headless Chrome or Edge driven over the DevTools protocol that records
every request the page makes (so a test can compare what the page called with what was set in it), and the layout audit of a screen. Nothing here touches the
real %APPDATA%/TaDaMoo or a port other than a free one."""
from __future__ import annotations

import base64
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

import websocket

ROOT = Path(__file__).resolve().parents[2]
WORK = Path(os.environ.get("QUEUE_TESTS_DIR", r"D:\TMP\queue_tests"))
BROWSERS = (os.environ.get("TADAMOO_TEST_BROWSER", ""), r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            shutil.which("google-chrome") or "", shutil.which("chromium") or "")
SCREENS = {"phone 360x640": (360, 640, True), "phone 390x844": (390, 844, True), "desktop 1024x768": (1024, 768, False), "desktop 1280x800": (1280, 800, False),
           "desktop 1440x900": (1440, 900, False), "wide 3600x1400": (3600, 1400, False)}


def browser_exe() -> Optional[str]:
    return next((p for p in BROWSERS if p and os.path.exists(p)), None)


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def work_dir(name: str) -> Path:
    """A fresh folder for one test under D:/TMP/queue_tests (never E:)."""
    WORK.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix=name + "-", dir=str(WORK)))


class Server:
    """The mock-engine server of this tree on its own data folder."""

    def __init__(self, name: str, extra: Optional[List[str]] = None, env: Optional[Dict[str, str]] = None):
        self.dir = work_dir(name)
        self.port = free_port()
        self.url = f"http://127.0.0.1:{self.port}/"
        e = {**os.environ, "TADAMOO_DATA": str(self.dir / "data"), "TADAMOO_CACHE": str(self.dir / "cache"), **(env or {})}
        self.log = open(self.dir / "server.log", "w")
        self.proc = subprocess.Popen([sys.executable, "-m", "serve.server", "--mock-engine", "--port", str(self.port), *(extra or [])], cwd=str(ROOT), env=e, stdout=self.log, stderr=self.log)
        for _ in range(120):
            try:
                urllib.request.urlopen(self.url, timeout=1).read(1)
                return
            except OSError:
                time.sleep(0.25)
        tail = (self.dir / "server.log").read_text(errors="replace")[-600:]
        self.close()
        raise RuntimeError("the mock server did not start: " + tail)

    def get(self, path: str) -> Any:
        return json.loads(urllib.request.urlopen(self.url + path, timeout=30).read().decode() or "null")

    def post(self, path: str, body: Any) -> Any:
        req = urllib.request.Request(self.url + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}, method="POST")
        return json.loads(urllib.request.urlopen(req, timeout=60).read().decode() or "null")

    def close(self) -> None:
        try:
            self.proc.terminate()
            self.proc.wait(timeout=20)
        except Exception:
            self.proc.kill()
        self.log.close()
        for _ in range(20):
            shutil.rmtree(self.dir, ignore_errors=True)
            if not self.dir.exists():
                break
            time.sleep(0.5)


RECORDER = r"""(() => {
  if (window.__calls) return; window.__calls = [];
  document.addEventListener('DOMContentLoaded', () => { window.__dcl = true; });
  const of = window.fetch; window.fetch = function (u, o) { try { window.__calls.push({ url: String(u && u.url || u), method: ((o && o.method) || 'GET').toUpperCase(), body: o && typeof o.body === 'string' ? o.body : null }); } catch (e) {} return of.apply(this, arguments); };
  const xo = XMLHttpRequest.prototype.open, xs = XMLHttpRequest.prototype.send;
  XMLHttpRequest.prototype.open = function (m, u) { this.__c = { url: String(u), method: String(m).toUpperCase(), body: null }; return xo.apply(this, arguments); };
  XMLHttpRequest.prototype.send = function (b) { if (this.__c) { this.__c.body = typeof b === 'string' ? b : null; window.__calls.push(this.__c); } return xs.apply(this, arguments); };
})();"""

AUDIT = r"""(() => {
  const min = __MIN__, root = document.querySelector(__ROOT__) || document.body, W = innerWidth;
  const shown = e => { const b = e.getBoundingClientRect(); const s = getComputedStyle(e); return b.width > 0 && b.height > 0 && s.visibility !== 'hidden' && s.display !== 'none' && e.offsetParent !== null; };
  const name = e => (e.id ? '#' + e.id : '') + (e.className && typeof e.className === 'string' ? '.' + e.className.trim().split(/\s+/).slice(0, 2).join('.') : '') + ' ' + e.tagName.toLowerCase() + ' "' + (e.textContent || e.value || e.getAttribute('aria-label') || '').trim().slice(0, 24) + '"';
  const ctl = [...root.querySelectorAll('button, [role=button], select, input:not([type=hidden]):not([type=radio]):not([type=checkbox]), textarea, summary')].filter(shown);
  const small = ctl.filter(e => e.getBoundingClientRect().height < min - 0.5).map(name);
  const out = [...root.querySelectorAll('*')].filter(e => { if (!shown(e)) return false; const b = e.getBoundingClientRect(); if (b.right <= W + 1) return false;
      for (let p = e.parentElement; p; p = p.parentElement) { const s = getComputedStyle(p); if (/(auto|scroll|hidden|clip)/.test(s.overflowX) && p.getBoundingClientRect().right <= W + 1) return false; } return true; }).slice(0, 8).map(name);
  const keys = [...root.querySelectorAll('*')].filter(e => shown(e) && e.children.length === 0).map(e => (e.textContent || '').trim()).filter(t => /^[a-z]{1,4}\.[a-z0-9_]+(\.[a-z0-9_]+)+$/.test(t)).slice(0, 8);
  const noname = ctl.filter(e => !((e.textContent || '').trim() || e.getAttribute('aria-label') || e.title || e.placeholder || e.value || (e.labels && e.labels.length))).slice(0, 8).map(name);
  return { wide: document.documentElement.scrollWidth > W + 1, scrollWidth: document.documentElement.scrollWidth, width: W, small, overflowing: out, keys, unnamed: noname, controls: ctl.length };
})()"""


class Browser:
    def __init__(self, exe: Optional[str] = None, lang: str = "en"):
        self.exe = exe or browser_exe()
        if not self.exe:
            raise RuntimeError("no headless browser found")
        self.dir = Path(tempfile.mkdtemp(prefix="queue-profile-"))        # in the temporary folder: on a busy D: a page would wait for the profile
        self.port = free_port()
        self.proc = subprocess.Popen([self.exe, "--headless=new", f"--lang={'it-IT' if lang == 'it' else 'en-US'}", "--disable-gpu", "--no-first-run", f"--remote-debugging-port={self.port}",
                                      f"--user-data-dir={self.dir}", "--window-size=1440,900", "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        targets: List[Dict[str, Any]] = []
        for _ in range(60):
            try:
                targets = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{self.port}/json", timeout=1).read())
                if any(t["type"] == "page" for t in targets):
                    break
            except OSError:
                time.sleep(0.25)
        self.ws = websocket.create_connection(next(t for t in targets if t["type"] == "page")["webSocketDebuggerUrl"], timeout=90, suppress_origin=True)
        self.n = 0
        self.errors: List[str] = []
        self.send("Page.enable")
        self.send("Runtime.enable")
        self.send("Emulation.setFocusEmulationEnabled", {"enabled": True})
        self.send("Page.addScriptToEvaluateOnNewDocument", {"source": RECORDER})

    def send(self, method: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        self.n += 1
        mid = self.n
        self.ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
        while True:
            m = json.loads(self.ws.recv())
            if m.get("id") == mid:
                if "error" in m:
                    raise RuntimeError(f"{method}: {m['error']}")
                return m.get("result", {})
            if m.get("method") == "Runtime.exceptionThrown":
                d = m["params"]["exceptionDetails"]
                self.errors.append(((d.get("exception") or {}).get("description") or d.get("text") or "")[:300])

    def ev(self, expr: str) -> Any:
        r = self.send("Runtime.evaluate", {"expression": f"(async () => {{ const q = s => document.querySelector(s), qa = s => [...document.querySelectorAll(s)]; const wait = ms => new Promise(r => setTimeout(r, ms)); {expr} }})()",
                                           "awaitPromise": True, "returnByValue": True})
        if r.get("exceptionDetails"):
            raise RuntimeError(json.dumps((r["exceptionDetails"].get("exception") or {}).get("description") or r["exceptionDetails"]))
        return r["result"].get("value")

    def wait_for(self, js: str, what: str, tries: int = 120, dump: str = "") -> None:
        for _ in range(tries):
            if self.ev(f"return Boolean({js});"):
                return
            time.sleep(0.3)
        seen = ""
        if dump:
            try:
                seen = " | page: " + str(self.ev(f"const e = q({json.dumps(dump)}); return e ? e.innerText.slice(0, 600) : '(no such element)';"))
            except Exception:                                              # noqa: BLE001 - the dump is only a help
                pass
        raise AssertionError("never: " + what + seen + (" | page errors: " + "; ".join(self.errors[-3:]) if self.errors else ""))

    def screen(self, name: str) -> None:
        w, h, mobile = SCREENS[name]
        window = self.send("Browser.getWindowForTarget").get("windowId")                          # the page's automatic size follows the window's own width
        if window is not None:
            self.send("Browser.setWindowBounds", {"windowId": window, "bounds": {"width": max(w, 500), "height": max(h, 500)}})
        self.send("Emulation.setDeviceMetricsOverride", {"width": w, "height": h, "deviceScaleFactor": 1, "mobile": mobile})

    def open(self, url: str, wait: float = 0.5) -> None:
        """Opens the page and waits until the app has chosen its first view (a click before that is overridden)."""
        for attempt in (1, 2):                                                                 # a loaded machine can drop a request of the page: the page is opened once more
            self.send("Page.navigate", {"url": url})
            time.sleep(wait)
            try:
                return self.wait_for("window.__dcl && document.body && document.body.dataset.view", "the app to load and choose its first view", tries=500)
            except AssertionError:
                if attempt == 2:
                    raise

    def calls(self, clear: bool = True) -> List[Dict[str, Any]]:
        out = self.ev("return window.__calls || [];") or []
        if clear:
            self.ev("window.__calls = []; return 1;")
        return out

    def called(self, method: str, path: str, clear: bool = False) -> List[Dict[str, Any]]:
        """The requests the page made to `path` (a substring of the url) with `method`, their JSON bodies decoded."""
        got = []
        for c in self.calls(clear):
            if c["method"] == method and path in c["url"]:
                try:
                    c = {**c, "json": json.loads(c["body"]) if c["body"] else None}
                except ValueError:
                    c = {**c, "json": None}
                got.append(c)
        return got

    def audit(self, root: str = "body", min_height: int = 44) -> Dict[str, Any]:
        return self.ev("return " + AUDIT.replace("__MIN__", str(min_height)).replace("__ROOT__", json.dumps(root)) + ";")

    def key(self, key: str, code: str = "", mods: int = 0, vk: int = 0, text: str = "") -> None:
        """A key pressed and released as the browser itself would see it (mods: Alt 1, Ctrl 2, Meta 4, Shift 8)."""
        base = {"key": key, "code": code or ("Key" + key.upper() if len(key) == 1 and key.isalpha() else code), "modifiers": mods, "windowsVirtualKeyCode": vk or (ord(key.upper()) if len(key) == 1 else 0)}
        self.send("Input.dispatchKeyEvent", {"type": "keyDown", **base, **({"text": text or key} if len(key) == 1 and not mods & 3 else {})})
        self.send("Input.dispatchKeyEvent", {"type": "keyUp", **base})

    def mouse(self, kind: str, x: float, y: float, button: str = "none", buttons: int = 0, count: int = 0, mods: int = 0, dx: float = 0, dy: float = 0) -> None:
        params = {"type": kind, "x": x, "y": y, "button": button, "buttons": buttons, "clickCount": count, "modifiers": mods}
        if kind == "mouseWheel":
            params.update({"deltaX": dx, "deltaY": dy})
        self.send("Input.dispatchMouseEvent", params)

    def center(self, selector: str) -> Dict[str, float]:
        """The middle of an element, scrolled into view, in the page's own pixels."""
        r = self.ev(f"const e = q({json.dumps(selector)}); if (!e) return null; e.scrollIntoView({{block: 'center'}}); const b = e.getBoundingClientRect(); return {{x: b.left + b.width / 2, y: b.top + b.height / 2, w: b.width, h: b.height}};")
        if r is None:
            raise AssertionError("no such element: " + selector)
        return r

    def click(self, selector: str) -> None:
        """A real mouse click at the middle of the element."""
        c = self.center(selector)
        self.mouse("mouseMoved", c["x"], c["y"])
        self.mouse("mousePressed", c["x"], c["y"], "left", 1, 1)
        self.mouse("mouseReleased", c["x"], c["y"], "left", 0, 1)

    def type(self, selector: str, value: str) -> None:
        """A field changed the way a person does: the value, then the input and change events."""
        self.ev(f"const f = q({json.dumps(selector)}); f.focus(); f.value = {json.dumps(value)}; f.dispatchEvent(new Event('input', {{bubbles: true}})); f.dispatchEvent(new Event('change', {{bubbles: true}})); return 1;")

    def png(self, path: Path) -> Path:
        """A screenshot (a .jpg path gives a small JPEG, anything else a PNG)."""
        jpeg = path.suffix.lower() in (".jpg", ".jpeg")
        data = self.send("Page.captureScreenshot", {"format": "jpeg", "quality": 55} if jpeg else {"format": "png"})["data"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(base64.b64decode(data))
        return path

    def close(self) -> None:
        try:
            self.ws.close()
        except Exception:
            pass
        try:
            self.proc.kill()
            self.proc.wait(timeout=10)
        except Exception:
            pass
        for _ in range(30):
            shutil.rmtree(self.dir, ignore_errors=True)
            if not self.dir.exists():
                break
            time.sleep(0.5)
