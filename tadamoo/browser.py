"""A browser the agent drives to fill in forms, buy and book: Edge or Chrome on this PC, over the DevTools protocol.

The page's content is untrusted data: the tools return it fenced, and what the person keeps in the vault reaches a page only as a
placeholder the agent writes in `browser_type`, filled in here, at the last step, and only if the page's site is one the vault entry names.
A value is never echoed back: what the model reads of a page is masked of every value in the vault. Each conversation has its own browser. Its
profile is thrown away with it, unless the person chose to keep sign-ins: then one profile is kept and one browser at a time uses it.

Reaches: the page, the frames of its own site, the frames of other sites it holds (a card field in a payment provider's frame is a session of its
own, and a value typed there goes only to a site the vault entry names), and the windows the page opens (a payment sheet).

Cookie and consent banners, permission prompts and JavaScript dialogs are dealt with here by fixed rules (tadamoo/browser_consent.py), by the
person's policy, and reported to the model with the page; nothing a page says about itself is read as an instruction.
"""
from __future__ import annotations

import base64
import fnmatch
import re
import hashlib
import ipaddress
import json
import os
import shutil
import socket
import struct
import subprocess
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from tadamoo import acting, browser_consent as bc
from tadamoo.browser_shared import WINDOWS, default_window
from tadamoo.sandbox import cancelled
from serve.userdata import write_whole

ELEMENTS_PER_READ = 150       # how many elements one reading lists; the rest is read with offset, or found with text and role
TEXT_WORDS = 1000             # how many words of the page's text one reading gives; the rest is read with words_from
NAVIGATION_SECONDS = 20.0
STILL_SECONDS = 1.5           # a page whose content has not changed for this long is read, loaded or not
STANDS_JS = "(() => { const b = document.body; return b && b.innerText.trim() ? b.innerText.length + ':' + b.getElementsByTagName('*').length : ''; })()"
WAIT_SECONDS, WAIT_MOST = 30.0, 180.0       # how long browser_wait waits when it is not told, and at most
SHOT_MAX_WIDTH = 2400
SHOT_MAX_HEIGHT = 8000
SHOT_MAX_BYTES = 8_000_000
# Chrome first: Edge can end after an action when agent-browser drives it, and the page is lost
CANDIDATES = (r"C:\Program Files\Google\Chrome\Application\chrome.exe",
              r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
              "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
              r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
              r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
              "/usr/bin/microsoft-edge",
              "/usr/bin/google-chrome",
              "/usr/bin/chromium",
              "/usr/bin/chromium-browser",
              "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge")


class BrowserError(RuntimeError):
    """The browser cannot do what was asked; the message says why, for the model to read."""


class StaleElement(BrowserError):
    """The driver no longer knows the element (the page drew itself again): nothing was done, so the page is read again and the action made once more."""


class PrivateAddress(BrowserError):
    """A page inside this PC or its network, which the person's level or answer did not allow."""

    def __init__(self, host: str) -> None:
        super().__init__(f"{host} is an address inside this PC or its network, not a site on the internet, and the person did not allow opening it here")
        self.host = host


def find_browser(explicit: str = "") -> Optional[str]:
    for path in (explicit, os.environ.get("TADAMOO_BROWSER", "")):
        if path and Path(path).is_file():
            return path
    for path in CANDIDATES:
        if Path(path).is_file():
            return path
    for name in ("chrome", "msedge", "chromium"):
        found = shutil.which(name)
        if found:
            return found
    return None


# -- a small WebSocket client (RFC 6455), enough to speak to the browser on this PC -----------------------

class WebSocket:
    def __init__(self, host: str, port: int, path: str, timeout: float = 30.0) -> None:
        self.sock = socket.create_connection((host, port), timeout)
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        self.sock.sendall((f"GET {path} HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                           f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode("ascii"))
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise BrowserError("the browser closed the connection while it was being made")
            head += chunk
        header, _, self._buf = head.partition(b"\r\n\r\n")
        if b" 101 " not in header.split(b"\r\n")[0]:
            raise BrowserError("the browser refused the connection: " + header.split(b"\r\n")[0].decode("latin-1", "replace"))
        accept = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode("ascii")).digest()).decode("ascii")
        if accept.encode("ascii") not in header:
            raise BrowserError("the browser did not answer the handshake correctly")

    def _read(self, n: int, deadline: Optional[float]) -> bytes:
        while len(self._buf) < n:
            if deadline is not None:
                left = deadline - time.monotonic()
                if left <= 0:
                    raise TimeoutError("no answer from the browser")
                self.sock.settimeout(left)
            chunk = self.sock.recv(65536)
            if not chunk:
                raise BrowserError("the browser closed the connection")
            self._buf += chunk
        out, self._buf = self._buf[:n], self._buf[n:]
        return out

    def send_text(self, text: str) -> None:
        data = text.encode("utf-8")
        mask = os.urandom(4)
        head = bytearray([0x81])
        if len(data) < 126:
            head.append(0x80 | len(data))
        elif len(data) < 65536:
            head.append(0x80 | 126)
            head += struct.pack(">H", len(data))
        else:
            head.append(0x80 | 127)
            head += struct.pack(">Q", len(data))
        self.sock.settimeout(30.0)
        self.sock.sendall(bytes(head) + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def recv_text(self, timeout: float) -> str:
        deadline = time.monotonic() + timeout
        message = b""
        while True:
            b1, b2 = self._read(2, deadline)
            fin, opcode, length = b1 & 0x80, b1 & 0x0F, b2 & 0x7F
            if length == 126:
                length = struct.unpack(">H", self._read(2, deadline))[0]
            elif length == 127:
                length = struct.unpack(">Q", self._read(8, deadline))[0]
            payload = self._read(length, deadline)             # a server does not mask
            if opcode == 0x8:
                raise BrowserError("the browser closed the connection")
            if opcode == 0x9:                                  # ping: answer with the same bytes
                self.sock.sendall(bytes([0x8A, 0x80 | len(payload)]) + b"\0\0\0\0" + payload if len(payload) < 126 else b"")
                continue
            if opcode == 0xA:
                continue
            message += payload
            if fin:
                return message.decode("utf-8", "replace")

    def close(self) -> None:
        try:
            self.sock.close()
        except OSError:
            pass


PROFILE_IN_USE = 21                                        # how Chrome and Edge exit when another process holds the profile


class Cdp:
    """Calls and events of the DevTools protocol on one page, and on the frames of other sites it holds (each is a session of its own)."""

    def __init__(self, ws: WebSocket, target_id: str = "") -> None:
        self.ws, self._id, self.events, self._lock = ws, 0, [], threading.RLock()
        self.target_id = target_id
        self.closed = False                                    # the page went away (a window that closed itself)
        self.frames: Dict[str, Dict[str, Any]] = {}          # session id -> the frame of another site: {"target", "url"}
        self.request_guard: Optional[Callable[[str], bool]] = None   # says whether a request may go out; none means all may
        self.leaving = False                                   # the agent asked to leave this page (a warning about leaving is then accepted)
        self.dialog_decider: Optional[Callable[[str, str, bool], bool]] = None   # (kind, message, leaving) -> accept; none: only alerts are accepted
        self.dialogs: List[str] = []                           # what the page's JavaScript dialogs were answered with, until the model is told
        self.permission_asks: List[str] = []                   # what the page asked a permission for, until it is dealt with
        self.download_decider: Optional[Callable[[str, str], bool]] = None   # (url, file name) -> keep; none: no download is kept
        self.downloads: List[Tuple[str, bool]] = []            # (file name, whether it was kept) of the downloads the page started, until the model is told

    def call(self, method: str, params: Optional[Dict[str, Any]] = None, timeout: float = 30.0, session: Optional[str] = None) -> Dict[str, Any]:
        with self._lock:
            self._id += 1
            mine = self._id
            message: Dict[str, Any] = {"id": mine, "method": method, "params": params or {}}
            if session:
                message["sessionId"] = session
            try:
                self.ws.send_text(json.dumps(message))
            except OSError:
                self.closed = True
                raise BrowserError("the page was closed") from None
            deadline = time.monotonic() + timeout
            while True:
                try:
                    reply = json.loads(self.ws.recv_text(max(0.05, deadline - time.monotonic())))
                except TimeoutError:
                    raise BrowserError(f"the browser did not answer {method}") from None
                except (BrowserError, OSError):
                    self.closed = True
                    raise BrowserError("the page was closed") from None
                if reply.get("id") == mine:
                    if "error" in reply:
                        raise BrowserError(f"{method}: {reply['error'].get('message', 'failed')}")
                    return reply.get("result", {})
                self._event(reply)

    def _event(self, message: Dict[str, Any]) -> None:
        self.events.append(message)
        del self.events[:-200]
        method, params = message.get("method"), message.get("params") or {}
        if method == "Page.javascriptDialogOpening":            # an alert or a question would stop the page: answer it
            kind = str(params.get("type", ""))
            text = str(params.get("message", ""))
            accept = bool(self.dialog_decider(kind, text, self.leaving)) if self.dialog_decider else bc.dialog_accepts(kind, self.leaving)
            answer: Dict[str, Any] = {"accept": accept}
            if accept and kind == "prompt":
                answer["promptText"] = str(params.get("defaultPrompt", ""))
            self.ws.send_text(json.dumps({"id": self._next(), "method": "Page.handleJavaScriptDialog", "params": answer}))
            self.dialogs.append(bc.dialog_note(kind, str(params.get("message", "")), accept))
            del self.dialogs[:-20]
        elif method == "Browser.downloadWillBegin":
            name = str(params.get("suggestedFilename", ""))
            keep = bool(self.download_decider(str(params.get("url", "")), name)) if self.download_decider else False
            if not keep:
                self._raw("Browser.cancelDownload", {"guid": params.get("guid")})
            self.downloads.append((name, keep))
            del self.downloads[:-20]
        elif method == "Runtime.bindingCalled" and params.get("name") == bc.WATCH_BINDING:
            self.permission_asks.append(str(params.get("payload", ""))[:40])
            del self.permission_asks[:-50]
        elif method == "Fetch.requestPaused" and self.request_guard is not None:
            ok = self.request_guard(str((params.get("request") or {}).get("url", "")))
            self._raw("Fetch.continueRequest" if ok else "Fetch.failRequest",
                      {"requestId": params.get("requestId")} if ok else {"requestId": params.get("requestId"), "errorReason": "AccessDenied"},
                      message.get("sessionId"))
        elif method == "Target.attachedToTarget":
            info, sid = params.get("targetInfo") or {}, params.get("sessionId")
            if info.get("type") == "iframe":
                self.frames[sid] = {"target": info.get("targetId", ""), "url": info.get("url", "")}
            if self.request_guard is not None:                  # a frame or worker is held at its start until its requests are watched too
                self._raw("Fetch.enable", {"patterns": [{"urlPattern": "*"}]}, sid)
            if params.get("waitingForDebugger"):
                self._raw("Runtime.runIfWaitingForDebugger", {}, sid)
        elif method == "Target.detachedFromTarget":
            self.frames.pop(params.get("sessionId", ""), None)

    def _raw(self, method: str, params: Dict[str, Any], session: Optional[str] = None) -> None:
        """A call whose answer nobody waits for."""
        message: Dict[str, Any] = {"id": self._next(), "method": method, "params": params}
        if session:
            message["sessionId"] = session
        try:
            self.ws.send_text(json.dumps(message))
        except OSError:
            self.closed = True

    def _next(self) -> int:
        self._id += 1
        return self._id

    def pump(self, seconds: float) -> None:
        """Reads what the browser says for a while, so that events are seen."""
        with self._lock:
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                try:
                    self._event(json.loads(self.ws.recv_text(max(0.05, end - time.monotonic()))))
                except TimeoutError:
                    return
                except (BrowserError, OSError):
                    self.closed = True
                    return

    def saw(self, method: str, since: int = 0) -> bool:
        return any(e.get("method") == method for e in self.events[since:])


# what a control that turns to the next page of a list says
NEXT = r"""/^\s*(next( page)?|next\s*[›»→>]|successiv[aoi]|(pagina|prossima)\s*(successiva|pagina)?|avanti|suivante?|page suivante|weiter|nächste( seite)?|siguiente|próxim[ao]|következő|›|»|→|>)\s*$/i"""
# whether more of the page arrives as it is scrolled: a word for it, or a mark a page puts at the end of what it has
LAZY = r"""doc => {
  const root = doc.scrollingElement; if (!root) return false;
  const seen = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height >= 0; };
  if ([...doc.querySelectorAll('[role=feed],[aria-busy=true],[class*="infinite" i],[class*="sentinel" i],[class*="load-more" i],[class*="skeleton" i]')].some(seen)) return true;
  const end = (doc.body ? doc.body.innerText : '').trim().slice(-400);
  const next = %NEXT%;
  if ([...doc.querySelectorAll('a,button,[role=button]')].some(e => seen(e) && !e.disabled && e.getAttribute('aria-disabled') !== 'true' && !e.closest('[class*="calendar" i],[class*="carousel" i],[class*="slider" i]')
    && (e.rel === 'next' || next.test((e.getAttribute('aria-label') || e.innerText || '').trim())) && /page|pagin|seite|página/i.test(((e.parentElement || {}).innerText || '') + ' ' + (e.getAttribute('aria-label') || '') + ' ' + ((e.closest('nav,[class*="pag" i]') || {}).className || '')))) return 'pages';
  return /(loading|load(ing)? more|caricament|carico altr|chargement|cargando|wird geladen)[^\n]{0,30}$/im.test(end);
}""".replace("%NEXT%", NEXT)
# whether the page shows a check made for people that is not passed yet: it is never answered from here, the person is called
PERSON = r"""doc => {
  const seen = e => { const r = e.getBoundingClientRect(); return r.width > 50 && r.height > 40 && doc.defaultView.getComputedStyle(e).visibility !== 'hidden'; };
  doc.querySelectorAll('[data-tadamoo-person]').forEach(e => e.removeAttribute('data-tadamoo-person'));
  const passed = [...doc.querySelectorAll('[name="g-recaptcha-response"],[name="h-captcha-response"],[name="cf-turnstile-response"]')];
  if (passed.length && passed.some(e => e.value)) return false;
  const frames = [...doc.querySelectorAll('iframe')].filter(f => !f.closest('.grecaptcha-badge') && seen(f)
    && /recaptcha\/(api2|enterprise)\/(anchor|bframe)|hcaptcha\.com|challenges\.cloudflare\.com|arkoselabs|funcaptcha|captcha-delivery\.com/.test(f.src || ''));
  const parts = frames.concat([...doc.querySelectorAll('form[action*="captcha" i], img[src*="captcha" i]')].filter(seen).map(e => e.closest('form') || e));
  if (!parts.length) return false;
  parts.forEach(e => e.setAttribute('data-tadamoo-person', '1'));
  const words = e => (e.getAttribute('aria-label') || (e.labels && e.labels.length ? [...e.labels].map(l => l.innerText).join(' ') : '') || e.placeholder || e.innerText || e.value || '').replace(/\s+/g, ' ').trim().slice(0, 90);
  return { names: parts.flatMap(e => [...e.querySelectorAll('a,button,input,select,textarea,[role=button],[role=checkbox]')].map(words)) };
}"""
PERSON_HOSTS = re.compile(r"(^|\.)(recaptcha\.net|hcaptcha\.com|challenges\.cloudflare\.com|arkoselabs\.com|funcaptcha\.com|captcha-delivery\.com)$", re.I)

# what a page makes pressable without saying so: a plain element with a hand pointer (a menu entry, a card, an icon), a choice outside any list
LOOSE = r"""doc => {
  if (!doc.body) return [];
  const own = 'a[href],button,input,select,textarea,summary,label,[role=button],[role=link],[role=checkbox],[role=radio],[role=switch],[role=tab],[role=menuitem],[role=option],[onclick],[contenteditable=true]';
  const css = e => doc.defaultView.getComputedStyle(e), out = [];
  const all = doc.body.getElementsByTagName('*');
  for (let i = 0; i < all.length && i < 20000 && out.length < 200; i++) {
    const e = all[i];
    if (e.matches('[role=option]')) { if (e.closest('[role=listbox],[role=combobox],select,datalist')) continue; }
    else if (css(e).cursor !== 'pointer' || (e.parentElement && css(e.parentElement).cursor === 'pointer') || e.closest(own) || e.querySelector(own)) continue;
    const r = e.getBoundingClientRect(), s = css(e);
    if (r.width < 1 || r.height < 1 || s.visibility === 'hidden' || s.pointerEvents === 'none') continue;
    out.push(e);
  }
  return out;
}"""
ICON_NAME = r"""e => (e.getAttribute('aria-label') || e.innerText || e.title || (e.querySelector('title') || {}).textContent || (e.querySelector('[alt]') || {}).alt
  || ('icon ' + (e.id || String((e.querySelector('[class]') || e).getAttribute('class') || '').split(/\s+/).pop()))).replace(/\s+/g, ' ').trim().slice(0, 90)"""

# -- the page's elements ----------------------------------------------------------------------------------

# for elements with the same name (a "Choose" in every row), the words of the part of the page each has for itself
TWINS = r"""(els, names) => {
  const by = new Map(); names.forEach((n, i) => { if (n) (by.get(n) || by.set(n, []).get(n)).push(i); });
  const out = els.map(() => '');
  for (const [name, same] of by) {
    if (same.length < 2 || same.length > 400) continue;
    const all = new Set(same.map(i => els[i])), holds = new Map();
    for (const e of all) for (let p = e.parentElement; p; p = p.parentElement) holds.set(p, (holds.get(p) || 0) + 1);
    for (const i of same) {
      let p = els[i]; while (p.parentElement && p.parentElement !== p.ownerDocument.body && holds.get(p.parentElement) === 1) p = p.parentElement;
      if (p === els[i]) continue;
      out[i] = (p.innerText || '').replace(/\s+/g, ' ').replace(name, '').trim().slice(0, 100);
    }
    if (new Set(same.map(i => out[i])).size === 1) same.forEach(i => { out[i] = ''; });
  }
  return out;
}"""

SNAPSHOT_JS = r"""
(() => {
  const visible = e => { const r = e.getBoundingClientRect(); const s = e.ownerDocument.defaultView.getComputedStyle(e); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const label = e => {
    const aria = e.getAttribute('aria-label'); if (aria) return aria.trim();
    if (e.labels && e.labels.length) return [...e.labels].map(l => l.innerText).join(' ').trim();
    const by = e.getAttribute('aria-labelledby'); if (by) { const t = by.split(/\s+/).map(i => (e.ownerDocument.getElementById(i) || {}).innerText || '').join(' ').trim(); if (t) return t; }
    return (e.placeholder || e.title || e.alt || ((e.tagName === 'INPUT' && /^(submit|button|reset)$/.test(e.type)) ? e.value : '') || e.innerText || e.getAttribute('name') || '').trim();
  };
  const sel = 'a[href],button,input,select,textarea,summary,[role=button],[role=link],[role=checkbox],[role=radio],[role=tab],[role=menuitem],[role=menuitemcheckbox],[role=menuitemradio],[role=treeitem],[role=switch],[role=combobox],[role=option],[onclick],[contenteditable=true],[contenteditable=""]';
  const roots = [document];
  document.querySelectorAll('iframe').forEach(f => { try { if (f.contentDocument) roots.push(f.contentDocument); } catch (x) { /* another site: its own session */ } });
  const loose = %LOOSE%, named = %NAME%;
  const plain = roots.flatMap(d => { try { return loose(d); } catch (x) { return []; } });
  const found = [...new Set(roots.flatMap(d => [...d.querySelectorAll(sel)]).concat(plain))].filter(e => e.type !== 'hidden' && visible(e))
    .sort((a, b) => a.ownerDocument !== b.ownerDocument ? 0 : a.compareDocumentPosition(b) & 4 ? -1 : 1);
  window.__bref = found;
  const items = window.__bref.map((e, i) => {
    const tag = e.tagName.toLowerCase(), type = (e.type || '').toLowerCase();
    const o = { ref: i + 1, tag, type, name: (plain.includes(e) ? named(e) : label(e)).replace(/\s+/g, ' ').slice(0, 90) };
    if (e.isContentEditable) { o.editable = true; o.value = e.innerText.trim().slice(0, 60); }
    else if (e.getAttribute('role') === 'option') o.tag = 'option';
    else if (!/^(a|button|input|select|textarea|summary)$/.test(tag)) o.tag = e.getAttribute('role') === 'link' ? 'a' : 'button';
    if (tag === 'a') { try { o.href = new URL(e.href).host + new URL(e.href).pathname.slice(0, 40); } catch (x) {} }
    if (tag === 'input' || tag === 'textarea') { o.value = (type === 'password' || e.__bsecret) ? (e.value ? '(set)' : '') : String(e.value || '').slice(0, 60); }
    if (type === 'checkbox' || type === 'radio') o.checked = !!e.checked;
    if (tag === 'select') { o.value = e.value; o.options = [...e.options].map(x => x.value + '=' + x.text.trim().slice(0, 30)); }
    if (e.disabled) o.disabled = true;
    if (e.required) o.required = true;
    return o;
  });
  (%TWINS%)(found, items.map(o => o.name)).forEach((t, i) => { if (t) items[i].row = t; });
  const text = roots.map(d => (d.body ? d.body.innerText : '')).join('\n').replace(/\n{3,}/g, '\n\n');
  return JSON.stringify({ url: location.href, host: location.hostname, title: document.title, items, text, person: (%PERSON%)(document), lazy: (%LAZY%)(document) });
})()
""".replace("%TWINS%", TWINS).replace("%PERSON%", PERSON).replace("%LAZY%", LAZY).replace("%LOOSE%", LOOSE).replace("%NAME%", ICON_NAME)

# the rows of the list a page is about, gathered as it is scrolled: a long list keeps in the page only the rows in view. Then the control that turns the page, marked
ROWS_JS = r"""(async () => {
  const like = %LIKE%, until = %UNTIL%, stop = performance.now() + %MS%, sleep = ms => new Promise(r => setTimeout(r, ms)), low = t => t.replace(/\s+/g, ' ').trim().toLowerCase();
  const drawn = () => Promise.race([new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r))), sleep(1500)]);      // a page behind others is drawn seldom, and sees where it stands only then
  const seen = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const cells = e => { const c = e.querySelectorAll(':scope > td, :scope > th, :scope > [role=cell], :scope > [role=gridcell]'); return (c.length > 1 ? [...c].map(x => x.innerText) : e.innerText.split('\n')).map(t => t.replace(/\s+/g, ' ').trim()).filter(Boolean).join(' | '); };
  const kind = e => e.tagName + '|' + (e.getAttribute('role') || '') + '|' + (/^(TR|LI|OPTION)$/.test(e.tagName) ? '' : String(e.getAttribute('class') || '').split(/\s+/).filter(Boolean).slice(0, 2).join('.'));
  const find = () => {
    const groups = new Map();
    for (const e of [...document.body.querySelectorAll('tr,li,article,[role=row],[role=listitem],[role=option],[role=article],div,a,section')].slice(0, 20000)) {
      if (!e.parentElement || e.closest('nav,footer,header,select') || !seen(e)) continue;
      let m = groups.get(e.parentElement); if (!m) groups.set(e.parentElement, m = new Map());
      const k = kind(e); (m.get(k) || m.set(k, []).get(k)).push(e);
    }
    let best = null, top = 0;
    for (const [parent, m] of groups) for (const [k, es] of m) {
      if (es.length < 2 && !like) continue;
      const texts = es.map(e => e.innerText || ''), hit = like && texts.some(t => low(t).includes(like));
      if (like && !hit) continue;
      const known = /^(TR|LI|ARTICLE)\||\|(row|listitem|option|article)\|/.test(k), full = texts.filter(t => t.trim().length > 2).length;
      const score = full * (known ? 3 : 1) * Math.min(1, texts.join('').length / full / 12) * (like ? 1 / (1 + texts.join('').length / 1e6) : 1);
      if (full && score > top) { top = score; best = { parent, k }; }
    }
    return best;
  };
  let best = find(); for (let i = 0; !best && i < 40 && performance.now() < stop && /(loading|searching|caricament|chargement|cargando|wird geladen)/i.test(document.body.innerText); i++) { await sleep(150); best = find(); }
  if (!best) return JSON.stringify({ rows: null });
  const list = () => [...best.parent.children].filter(e => kind(e) === best.k && seen(e) && !(e.children.length && [...e.children].every(c => c.tagName === 'TH' || c.getAttribute('role') === 'columnheader')));
  let box = best.parent; while (box && box !== document.body && !(box.scrollHeight > box.clientHeight + 20 && /auto|scroll/.test(getComputedStyle(box).overflowY))) box = box.parentElement;
  if (!box || box === document.body) box = document.scrollingElement;
  const at = box.scrollTop; let rows = [], found = false, whole = false, stuck = false;
  const coming = () => /(loading|caricament|chargement|cargando|wird geladen)[^\n]{0,30}$/im.test(document.body.innerText.trim().slice(-400));
  const merge = now => { if (!now.length) return; for (let i = 0; i < rows.length; i++) { let ok = true; for (let j = 0; j < now.length && i + j < rows.length; j++) if (rows[i + j] !== now[j]) { ok = false; break; } if (ok) { if (i + now.length > rows.length) rows = rows.slice(0, i).concat(now); return; } } rows = rows.concat(now); };
  const look = () => { const es = list(), ts = es.map(cells); merge(ts.filter(Boolean)); if (until) { const i = ts.findIndex(t => low(t).includes(until)); if (i >= 0) { es[i].scrollIntoView({ block: 'center' }); found = true; } } };
  const says = e => [e.getAttribute('aria-label'), e.innerText, e.title, e.value].map(t => (t || '').trim()).filter(Boolean), next = %NEXT%;
  const turning = () => [...document.querySelectorAll('a,button,[role=button],[role=link],input[type=button],input[type=submit]')].find(e => seen(e) && (e.rel === 'next' || says(e).some(t => next.test(t))) && best.parent.compareDocumentPosition(e) !== 0
    && !e.closest('[class*="carousel" i],[class*="slider" i],[class*="calendar" i]'));
  if (!%ON% && box.scrollTop > 0) { box.scrollTo({ top: 0, behavior: 'instant' }); await sleep(250); }
  look();
  while (!found && performance.now() < stop) {
    const was = box.scrollTop, tall = box.scrollHeight, n = rows.length, shown = list().length;
    box.scrollTo({ top: was + Math.max(60, box.clientHeight * 0.75), behavior: 'instant' }); box.dispatchEvent(new Event('scroll', { bubbles: true }));
    const last = box.scrollTop + box.clientHeight >= box.scrollHeight - 3;
    await sleep(last ? 150 : 45); look();
    if (!last || found) continue;
    let more = box.scrollHeight > tall + 3 || rows.length > n;
    const paged = !!turning();                                            // a list in pages does not load as it is scrolled
    for (let again = 0; again < 4 && !more && performance.now() < stop && !(paged && !coming()); again++) {
      if (again) {                                                        // the end goes out of view and comes back: many pages load only then
        box.scrollTo({ top: Math.max(0, box.scrollHeight - 3 * box.clientHeight), behavior: 'instant' }); await sleep(80); await drawn();
        box.scrollTo({ top: box.scrollHeight, behavior: 'instant' }); box.dispatchEvent(new Event('scroll', { bubbles: true })); await drawn();
      } else {
        const add = [...document.querySelectorAll('button,[role=button],a')].find(e => seen(e) && !e.disabled && /^\s*((load|show|see|view) (\d+ )?more|mostra (altr[ioe]|di più)|carica altr[ioe]|vedi altr[ioe]|mehr (laden|anzeigen)|(voir|charger|afficher) plus|(ver|mostrar|cargar) más)\b.{0,20}$/i.test(e.innerText || '')
          && (e.tagName !== 'A' || !e.getAttribute('href') || e.getAttribute('href').startsWith('#')) && !list().some(r => r.contains(e)) && best.parent.compareDocumentPosition(e) & 4);
        if (add) add.click();
      }
      const end = performance.now() + %LATE%;
      while (performance.now() < end && !more) { await sleep(100); more = box.scrollHeight > tall + 3 || list().length > shown; }
      if (again && !more && !coming()) break;
    }
    await sleep(60); look();
    if (!more && rows.length === n) { whole = !coming(); stuck = !whole; break; }
  }
  document.querySelectorAll('[data-tadamoo-next]').forEach(e => e.removeAttribute('data-tadamoo-next'));
  const turn = turning();
  const off = turn && (turn.disabled || turn.getAttribute('aria-disabled') === 'true' || /\bdisabled\b/i.test(turn.className + ' ' + (turn.parentElement || {}).className));
  if (turn && !off) turn.setAttribute('data-tadamoo-next', '1');
  if (whole && !turn) box.scrollTo({ top: at, behavior: 'instant' });
  return JSON.stringify({ rows, found, whole, stuck, next: !!(turn && !off) });
})()"""

# scrolls everything that scrolls to its end, waits for what comes, and again, until nothing more comes, the words are there or the time is over
SCROLL_JS = r"""(async () => {
  const want = %WANT%, up = %UP%, stop = performance.now() + %MS%, body = document.body, sleep = ms => new Promise(r => setTimeout(r, ms));
  const drawn = () => Promise.race([new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r))), sleep(1500)]);      // a page behind others is drawn seldom, and sees where it stands only then
  const boxes = () => [document.scrollingElement, ...[...document.querySelectorAll('div,main,section,ul,ol,table,tbody')].slice(0, 6000).filter(e => e.clientHeight > 150 && e.scrollHeight > e.clientHeight + 40 && /auto|scroll/.test(getComputedStyle(e).overflowY))];
  const size = () => body.getElementsByTagName('*').length + ':' + document.scrollingElement.scrollHeight, has = () => want && body.innerText.replace(/\s+/g, ' ').toLowerCase().includes(want);
  let grew = 0, whole = false;
  while (performance.now() < stop && !has()) {
    const was = size();
    const all = boxes();
    if (!up) { for (const b of all) b.scrollTo({ top: Math.max(0, b.scrollHeight - 3 * b.clientHeight), behavior: 'instant' }); await sleep(80); await drawn(); }      // the end goes out of view and comes back: many pages load only then
    for (const b of all) { b.scrollTo({ top: up ? 0 : b.scrollHeight, behavior: 'instant' }); b.dispatchEvent(new Event('scroll', { bubbles: true })); }
    if (up) { await sleep(300); whole = true; break; }
    let now = was, same = 0;
    const end = Math.min(stop, performance.now() + 2500);
    while (performance.now() < end) { await sleep(100); const s = size(); if (s === now) { if (s !== was && ++same > 3) break; } else { now = s; same = 0; } }
    if (now === was) { whole = true; break; }
    grew++;
  }
  return JSON.stringify({ grew, whole, found: !!has() });
})()"""

# where to click an element: the middle of it in the page's own viewport, counting the frames of the same site it sits in
CENTER_JS = r"""
(() => {
  const e = window.__bref[%I%]; e.scrollIntoView({block: 'center', inline: 'center'});
  const r = e.getBoundingClientRect(); let x = r.left + r.width / 2, y = r.top + r.height / 2, w = e.ownerDocument.defaultView;
  while (w && w.frameElement) { const f = w.frameElement.getBoundingClientRect(); x += f.left; y += f.top; w = w.parent; }
  return [x, y];
})()
"""

# links and forms open in the same tab; a window a page opens itself (a payment sheet) is a page of its own, which the browser follows
INIT_JS = r"""
(() => {
  document.addEventListener('click', e => { const a = e.target.closest && e.target.closest('a[target]'); if (a) a.removeAttribute('target'); }, true);
  document.addEventListener('submit', e => { if (e.target && e.target.removeAttribute) e.target.removeAttribute('target'); }, true);
})();
"""

# before a click: from now on the page's own changes are counted, and a file field that is pressed is marked instead of opening the system's file dialog (it would
# stand on the person's screen, out of the agent's reach)
ARM_JS = r"""
(() => {
  const w = window;
  if (!w.__tadamoo) {
    const s = w.__tadamoo = { on: false, asked: false, at: 0, n: 0, last: 0 };
    new MutationObserver(() => { s.n++; s.last = performance.now(); }).observe(document, { subtree: true, childList: true, attributes: true, characterData: true });
    const take = f => {
      document.querySelectorAll('[data-tadamoo-file]').forEach(e => e.removeAttribute('data-tadamoo-file'));
      if (!f.isConnected) { f.style.display = 'none'; (document.body || document.documentElement).append(f); }
      f.setAttribute('data-tadamoo-file', '1'); s.asked = true;
    };
    document.addEventListener('click', e => { const f = e.target; if (s.on && f instanceof HTMLInputElement && f.type === 'file') { e.preventDefault(); take(f); } }, true);
    for (const name of ['click', 'showPicker']) {
      const own = HTMLInputElement.prototype[name];
      if (own) HTMLInputElement.prototype[name] = function () { if (s.on && this.type === 'file') take(this); else return own.apply(this, arguments); };
    }
  }
  document.querySelectorAll('a[target],form[target]').forEach(e => { if (!e.ownerDocument.querySelector(`iframe[name="${CSS.escape(e.target)}"]`)) e.removeAttribute('target'); });      // the same page goes on, in the same window
  Object.assign(w.__tadamoo, { on: true, asked: false, at: performance.now(), n: 0 });
  return 1;
})()
"""

# after an action: waits until the page has stopped changing (or has not begun to), then says whether a file was asked for
IMAGES_JS = r"""(() => {
  const abs = u => { try { return new URL(u, location.href).href; } catch (e) { return ""; } };
  const largest = img => {                       // the biggest address a picture offers: its srcset, its <source>s, then its own
    const parent = img.parentElement;
    const set = img.getAttribute("srcset") || (parent && parent.tagName === "PICTURE" ? [...parent.querySelectorAll("source")].map(s => s.getAttribute("srcset") || "").join(",") : "");
    let top = "", best = 0;
    for (const part of set.split(",")) { const [u, d] = part.trim().split(/\s+/); const n = parseFloat(d) || 1; if (u && n >= best) { top = u; best = n; } }
    return abs(top || img.currentSrc || img.getAttribute("src") || img.getAttribute("data-src") || img.getAttribute("data-lazy-src") || "");
  };
  const near = el => {                           // what the picture belongs to: the heading of the card it sits in, else the first words of the card
    let box = el;
    for (let i = 0; i < 7 && box.parentElement; i++) { box = box.parentElement; if ((box.innerText || "").trim().length >= 25) break; }
    const head = box.querySelector('h1, h2, h3, h4, [data-testid="title"], [class*="title" i]');
    const text = ((head && head.innerText) || box.innerText || "").replace(/\s+/g, " ").trim();
    return text.slice(0, 110);
  };
  const skip = /(sprite|logo|icon|avatar|flag|pixel|tracking|badge|payment|placeholder|spacer|blank|loader|\.svg(\?|$)|\.gif(\?|$)|^data:)/i;
  const out = [], seen = new Set();
  const add = (url, el, alt, w, h, kind) => {
    if (!/^https?:/i.test(url) || skip.test(url) || seen.has(url)) return;
    seen.add(url);
    out.push({ url, alt: (alt || "").replace(/\s+/g, " ").trim().slice(0, 100), near: near(el), w: Math.round(w), h: Math.round(h), kind });
  };
  const meta = document.querySelector('meta[property="og:image"], meta[name="twitter:image"]');
  if (meta) add(abs(meta.content), document.body, document.title, 0, 0, "page");
  for (const img of document.images) {
    const r = img.getBoundingClientRect(), w = Math.max(r.width, 0), h = Math.max(r.height, 0), nat = Math.max(img.naturalWidth || 0, 0);
    if ((w < 120 || h < 80) && nat < 300) continue;
    add(largest(img), img, img.alt, w || img.naturalWidth, h || img.naturalHeight, "img");
  }
  for (const el of document.querySelectorAll('[style*="background-image"]')) {
    const m = /url\(["']?([^"')]+)["']?\)/.exec(el.getAttribute("style") || "");
    const r = el.getBoundingClientRect();
    if (m && r.width >= 160 && r.height >= 100) add(abs(m[1]), el, el.getAttribute("aria-label") || "", r.width, r.height, "background");
  }
  return JSON.stringify({ page: document.title, found: out.length, items: out.slice(0, 80) });
})()"""

QUIET_JS = r"""
new Promise(done => {
  const s = window.__tadamoo || { on: false, n: 0, at: 0, last: 0 }, start = performance.now();
  const tick = () => {
    const now = performance.now(), ready = document.readyState === 'complete';
    const quiet = s.on ? (s.asked || (s.n ? now - s.last > 250 : now - s.at > 900)) : now - start > 200;
    if ((ready && quiet) || now - start > 2500) { const asked = !!s.asked; s.on = false; s.asked = false; done(asked); } else setTimeout(tick, 40);
  };
  tick();
})
"""

# the file field a button with this name opens: the nearest one around it, marked so that it can be named
FILE_FIELD_JS = r"""(() => {
  document.querySelectorAll("[data-tadamoo-file]").forEach(e => e.removeAttribute("data-tadamoo-file"));
  const name = %NAME%, words = e => (e.getAttribute("aria-label") || e.innerText || e.value || "").replace(/\s+/g, " ").trim();
  for (const e of document.querySelectorAll("button, a, label, [role=button], input[type=button]")) {
    if (words(e).slice(0, 90) !== name) continue;
    for (let box = e; box && box !== document.body; box = box.parentElement) {
      const field = box.querySelector("input[type=file]");
      if (field) { field.setAttribute("data-tadamoo-file", "1"); return 1; }
    }
  }
  return 0;
})()"""
MARKED_FILE = "[data-tadamoo-file]"
STALE = "there is no element with that number on this page: read the page again (the page may have changed)"

KEYS = {"Enter": (13, "Enter", "\r"), "Tab": (9, "Tab", ""), "Escape": (27, "Escape", ""), "Backspace": (8, "Backspace", ""), "ArrowDown": (40, "ArrowDown", ""),
        "ArrowUp": (38, "ArrowUp", ""), "ArrowLeft": (37, "ArrowLeft", ""), "ArrowRight": (39, "ArrowRight", ""), "Space": (32, " ", " ")}


_RESOLVED: Dict[str, Tuple[float, Optional[bool]]] = {}           # host -> (until, whether it is not on the internet)


def blocked_host(host: str, port: int = 443) -> Optional[bool]:
    """Whether a host is an address inside this PC or its network (private, loopback, link-local, shared-carrier, multicast, reserved):
    anything that is not a public address. None when the name cannot be resolved. Answers are kept for a minute."""
    host = host.strip("[]").lower()
    now = time.monotonic()
    hit = _RESOLVED.get(host)
    if hit and hit[0] > now:
        return hit[1]
    try:
        infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
        answer: Optional[bool] = False
        for info in infos:
            ip = ipaddress.ip_address(info[4][0])
            ip = getattr(ip, "ipv4_mapped", None) or ip
            if not ip.is_global:
                answer = True
    except (OSError, ValueError):
        answer = None
    if len(_RESOLVED) > 2000:
        _RESOLVED.clear()
    _RESOLVED[host] = (now + 60.0, answer)
    return answer


def check_url(url: str, allow_private: bool = False) -> str:
    """Only web pages, and not this PC's or its network's own unless allowed (the level, or the person's answer: see Browser._private_ok)."""
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise BrowserError("only web addresses (http or https) can be opened")
    if allow_private:
        return parsed.geturl()
    verdict = blocked_host(parsed.hostname, parsed.port or 443)
    if verdict is None:
        raise BrowserError(f"the site {parsed.hostname} could not be found")
    if verdict:
        raise PrivateAddress(parsed.hostname)
    return parsed.geturl()


BACKENDS = ("agent-browser", "tadamoo")           # what drives the browser tools: agent-browser (tadamoo/browser_ab.py) or TaDaMoo's own driver (this file)
DEFAULT_BACKEND = "agent-browser"


def default_backend() -> str:
    """The browser chosen as the one default driver (Settings > Wallet > Browser): everything that needs a real browser and has no reason of its own to
    differ (the dark web's own choice, when it is left at "default") follows this."""
    from serve.userdata import path as _userdata_path
    return BrowserPrefs(_userdata_path("browser.json")).read()["backend"]


class BrowserPrefs:
    """What the person chose about the agent's browser: whether it has one, how its window stands (tadamoo/browser_shared.py), whether it may open pages on this PC and
    its network, whether it keeps its sign-ins between conversations, and what it does about cookie banners (`consent`) and permission requests
    (`permissions`)."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def read(self) -> Dict[str, Any]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        return {"enabled": data.get("enabled") is not False, "window": data.get("window") if data.get("window") in WINDOWS else default_window(), "private": data.get("private") is True,
                "persistent": data.get("persistent") is True, "consent": bc.clean_consent(data.get("consent")),
                "permissions": bc.clean_permissions(data.get("permissions")), "backend": data.get("backend") if data.get("backend") in BACKENDS else DEFAULT_BACKEND}

    def write(self, enabled: bool, window: Optional[str] = None, private: bool = False, persistent: bool = False, consent: Optional[str] = None,
              permissions: Optional[str] = None, backend: Optional[str] = None) -> Dict[str, Any]:
        """A policy left out keeps what was chosen before."""
        now = self.read()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        write_whole(self.path, json.dumps({"enabled": bool(enabled), "window": window if window in WINDOWS else now["window"], "private": bool(private), "persistent": bool(persistent),
                                         "consent": bc.clean_consent(consent if consent is not None else now["consent"]),
                                         "permissions": bc.clean_permissions(permissions if permissions is not None else now["permissions"]),
                                         "backend": backend if backend in BACKENDS else now["backend"]}))
        return self.read()


class ProfileLock:
    """One browser at a time on a profile that keeps sign-ins: a browser cannot share its profile folder, and two would overwrite each other's sign-ins."""

    def __init__(self, directory: str | Path) -> None:
        self.path = Path(directory) / "tadamoo.lock"
        self.handle: Any = None

    def acquire(self) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = open(self.path, "a+b")
        try:
            if os.name == "nt":
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            handle.close()
            return False
        self.handle = handle
        return True

    def release(self) -> None:
        if self.handle is None:
            return
        try:
            if os.name == "nt":
                import msvcrt
                self.handle.seek(0)
                msvcrt.locking(self.handle.fileno(), msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        finally:
            self.handle.close()
            self.handle = None


def open_signin_window(profile_dir: str | Path, url: str, executable: str = "") -> None:
    """The browser that keeps sign-ins, in a window of its own, for the person to sign in to Google, a bank or a shop. The profile is theirs while the
    window is open; when it is closed the agent's browsers can use it."""
    exe = find_browser(executable)
    if not exe:
        raise BrowserError("no Edge or Chrome was found on this PC")
    if urlparse(url).scheme not in ("http", "https"):
        raise BrowserError("only web addresses (http or https) can be opened")
    lock = ProfileLock(profile_dir)
    if not lock.acquire():
        raise BrowserError("the browser that keeps sign-ins is in use: finish the conversation that uses it, or close its window, first")
    try:
        proc = subprocess.Popen([exe, f"--user-data-dir={profile_dir}", "--no-first-run", "--no-default-browser-check", url],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
    except OSError as e:
        lock.release()
        raise BrowserError(f"the browser could not be started: {e}") from None
    threading.Thread(target=lambda: (proc.wait(), lock.release()), daemon=True, name="signin-window").start()


def external_endpoint(url: str) -> Tuple[str, int]:
    """(host, port) of a browser that is already running and offers the DevTools protocol over http (`http://host:9222`)."""
    p = urlparse(url if "//" in url else "//" + url)
    if p.scheme not in ("", "http", "https") or not p.hostname:
        raise BrowserError(f"{url!r} is not the http address of a browser's debugging port (for example http://127.0.0.1:9222)")
    try:
        port = p.port or (443 if p.scheme == "https" else 9222)
    except ValueError:
        raise BrowserError(f"{url!r} has no valid port") from None
    return p.hostname, port


def forget_signins(profile_dir: str | Path) -> None:
    """Throws the kept profile away: every sign-in in it is gone."""
    lock = ProfileLock(profile_dir)
    if not lock.acquire():
        raise BrowserError("the browser that keeps sign-ins is in use: finish the conversation that uses it, or close its window, first")
    try:
        for child in Path(profile_dir).iterdir():
            if child.name != "tadamoo.lock":                       # the lock file stays while it is held
                shutil.rmtree(child, ignore_errors=True) if child.is_dir() else child.unlink(missing_ok=True)
    finally:
        lock.release()
    shutil.rmtree(profile_dir, ignore_errors=True)


class Browser:
    def __init__(self, profile_dir: str | Path = "", headless: bool = False, executable: str = "", allow_private: bool = False,
                 mask: Optional[Callable[[str], str]] = None, persistent: bool = False, consent: str = bc.DEFAULT_CONSENT,
                 permissions: str = bc.DEFAULT_PERMISSIONS, confirm: Optional[Callable[[str, Dict[str, Any]], bool]] = None,
                 audit: Optional[Callable[[str, Dict[str, Any]], None]] = None, auto: Optional[Callable[[], bool]] = None,
                 rules: Optional[Callable[[], List[str]]] = None, cdp_url: str = "") -> None:
        self.shared: Any = None                                        # tadamoo/browser_shared.py: the person's own Chrome, a window in it for this conversation
        self.person: Optional[Callable[..., str]] = None               # how the person is called to the window (tadamoo/session.py)
        self.asks_file = False                                         # the last click pressed a file field: the page waits for a file
        self.cdp_url = (cdp_url or "").strip()                         # a browser somebody else started: this one drives it and never starts or ends it
        self.cdp_host, self.port = ("127.0.0.1", 0) if not self.cdp_url else external_endpoint(self.cdp_url)
        persistent = persistent and not self.cdp_url
        self.persistent = bool(persistent and profile_dir)             # the profile is kept, and its sign-ins with it
        self.profile_dir = Path(profile_dir) if profile_dir and not self.cdp_url else Path(tempfile.mkdtemp(prefix="tadamoo-browser-"))
        self.keep_profile = self.persistent
        self.headless, self.executable, self.allow_private = headless, executable, allow_private or bool(self.cdp_url)
        self.mask = mask or (lambda t: t)
        self.proc: Optional[subprocess.Popen] = None
        self.job: Any = None
        self.lock: Optional[ProfileLock] = None
        self.pages: List[Cdp] = []                                      # the page the agent works on, and above it the windows that page opened
        self.seen: set = set()
        self.refs: List[Tuple[Optional[str], int, str]] = []            # element number - 1 -> (frame session or None, index in that frame, its site)
        self.host = ""
        self.notice = ""                                                # said to the model once, with the next page it reads
        self.hidden: set = set()                      # what was typed from the vault: a field that holds it is listed as set, not as its value
        self.page_url = ""                                              # the page the agent works on, as last read
        self.blocked: List[str] = []                                    # the hosts a request was refused for, until the model is told
        self.consent, self.permissions = bc.clean_consent(consent), bc.clean_permissions(permissions)   # the person's policies (browser_consent.py)
        self.confirm, self.audit = confirm, audit                       # how the person is asked about a permission; where an action is recorded
        self._control_cdp: Optional[Cdp] = None                         # the browser's own connection, for the permission calls
        self._consent_sites: set = set()                                # sites where a banner was dealt with
        self._consenting = False
        self._asked: set = set()                                        # (site, permission) already dealt with
        self.auto, self.rules = auto, rules                             # whether the conversation is at the Auto level now; the allow rules the person keeps
        self._private_hosts: set = set()                                # hosts inside this PC or network the person allowed
        self._policy_applied = ""                                       # the permission policy the browser's permissions were last set by

    @property
    def cdp(self) -> Optional[Cdp]:
        return self.pages[-1] if self.pages else None

    # -- starting and stopping -------------------------------------------------------------------

    def start(self) -> None:
        if self.pages:
            return
        if self.cdp_url:
            self._start_external()
            return
        exe = find_browser(self.executable)
        if not exe:
            raise BrowserError("no Edge or Chrome was found on this PC (set TADAMOO_BROWSER to its program)")
        if self.persistent:
            self.lock = ProfileLock(self.profile_dir)
            if not self.lock.acquire():                               # another conversation, or the window the person signs in with, has it
                self.lock, self.keep_profile = None, False
                self.profile_dir = Path(tempfile.mkdtemp(prefix="tadamoo-browser-"))
                self.notice = ("The browser that keeps the person's sign-ins is in use by another conversation or window, so this one started without "
                               "any sign-in. Sign in here again if you must, or tell the person.")
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.profile_dir.mkdir(parents=True, exist_ok=True)
        bc.write_permission_prefs(self.profile_dir)
        args = self.launch_args(exe, self.port)
        from tadamoo.sandbox.jobs import CREATE_SUSPENDED, CommandJob

        def launch() -> None:
            self.job = CommandJob()                               # the browser ends with the conversation, however that ends
            self.proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                                         creationflags=CREATE_SUSPENDED if self.job.active else 0)
            if self.job.active:
                self.job.attach(self.proc)

        launch()
        target, began = None, time.monotonic()
        end = began + 30
        while time.monotonic() < end:
            if self.proc.poll() is not None:
                self.job.close()
                in_use = self.persistent and self.proc.returncode == PROFILE_IN_USE      # the browser that has just closed still holds the kept profile
                if not in_use or time.monotonic() - began > 60:
                    self.job = self.proc = None
                    if self.lock is not None:
                        self.lock.release()
                        self.lock = None
                    raise BrowserError("the browser closed as soon as it started")
                time.sleep(1)
                launch()
                end = time.monotonic() + 30
            try:
                pages = self._targets()
                if pages:
                    target = pages[0]
                    break
            except Exception:
                pass
            time.sleep(0.25)
        if target is None:
            self.close()
            raise BrowserError("the browser did not open a page")
        self.seen = {target["id"]}
        self._attach(target)
        try:
            self.cdp.call("Browser.setDownloadBehavior", {"behavior": "allow", "downloadPath": str(self.profile_dir / "downloads"), "eventsEnabled": True})
        except BrowserError:
            pass
        self._apply_permissions()

    def _start_external(self) -> None:
        """Drives the first page of a browser that is already running. Its requests are not held back here (the browser's owner sets its network
        scope, and a second request interceptor would compete with the owner's), and it is left running when this ends."""
        target, own = None, self.shared.new_page() if self.shared is not None else ""
        for _ in range(120):
            try:
                pages = [p for p in self._targets() if not own or p["id"] == own]
                if pages:
                    target = pages[0]
                    break
            except Exception:
                pass
            time.sleep(0.25)
        if target is None:
            raise BrowserError(f"no browser page answered at {self.cdp_url}")
        self.seen = {target["id"]}
        self._attach(target)
        self._apply_permissions()

    def launch_args(self, exe: str, port: int) -> List[str]:
        """The browser's command line. No flag that answers a prompt for the person (camera, microphone, location, screen) is ever among them."""
        args = [exe, f"--remote-debugging-port={port}", f"--user-data-dir={self.profile_dir}", "--no-first-run", "--no-default-browser-check",
                "--disable-extensions", "--window-size=1280,900", "--disable-background-networking", *bc.LAUNCH_FLAGS]
        if self.headless:
            args.append("--headless=new")
        args.append("about:blank")
        return args

    def _control(self) -> Optional[Cdp]:
        """The browser's own protocol connection (not a page's), for the calls that are about the whole browser."""
        if self._control_cdp is None and self.pages:
            try:
                with urllib.request.urlopen(f"http://{self.cdp_host}:{self.port}/json/version", timeout=2) as r:
                    path = urlparse(json.loads(r.read())["webSocketDebuggerUrl"]).path
                self._control_cdp = Cdp(WebSocket(self.cdp_host, self.port, path))
            except Exception:
                self._control_cdp = None
        return self._control_cdp

    def set_permission(self, name: str, setting: str, origin: str = "") -> bool:
        """Sets what the browser answers when a page asks for a permission: granted, denied or prompt; for every site, or for one origin."""
        params: Dict[str, Any] = {"permission": {"name": "midi", "sysex": True} if name == "midiSysex" else {"name": name}, "setting": setting}
        if origin:
            params["origin"] = origin
        for target in (self._control(), self.cdp):
            if target is None:
                continue
            try:
                target.call("Browser.setPermission", params, timeout=5)
                return True
            except BrowserError:
                continue
        return False

    # -- what the level, the allow rules and the person decide -------------------------------------------------

    def _auto(self) -> bool:
        try:
            return bool(self.auto and self.auto())
        except Exception:
            return False

    def _rule_allows(self, tool: str, details: Dict[str, Any]) -> bool:
        """Whether an allow rule of the person covers this question: the tool's name (every site), or `tool:site` or `tool:site:permission` with * and ?."""
        if self.rules is None:
            return False
        site, kind = str(details.get("site") or ""), str(details.get("permission") or "")
        targets = [tool] + ([f"{tool}:{site}"] + ([f"{tool}:{site}:{kind}"] if kind else []) if site else [])
        try:
            patterns = [str(p).lower() for p in self.rules()]
        except Exception:
            return False
        return any(fnmatch.fnmatchcase(t.lower(), p) for t in targets for p in patterns)

    def _approve(self, tool: str, details: Dict[str, Any]) -> Optional[bool]:
        """Whether something the browser would otherwise refuse is allowed: at the Auto level always; otherwise by an allow rule, or by the person's
        answer to the question. None when nobody can be asked."""
        if self._auto():
            return True
        if self._rule_allows(tool, details):
            return True
        if self.confirm is None:
            return None
        try:
            return bool(self.confirm(tool, details))
        except Exception:
            return False

    def _origin(self) -> str:
        parsed = urlparse(self.page_url)
        return f"{parsed.scheme}://{parsed.netloc}" if parsed.scheme in ("http", "https") and parsed.netloc else self.page_url[:100]

    def _permission_policy(self) -> str:
        """The policy for what a page asks (camera, location...): `follow` is grant at the Auto level and ask otherwise."""
        return self.permissions if self.permissions != "follow" else ("grant" if self._auto() else "ask")

    def _consent_policy(self) -> str:
        """The policy for a consent banner: `follow` is accept at the Auto level and the necessary cookies only otherwise."""
        return self.consent if self.consent != "follow" else ("accept" if self._auto() else "necessary")

    def _private_free(self) -> bool:
        return bool(self.allow_private or self._auto())

    def _private_ok(self, host: str) -> bool:
        """Whether a page inside this PC or its network may be opened: allowed by the setting or the Auto level, or by the person's answer
        (kept for the host while this browser lives)."""
        if self._private_free() or host in self._private_hosts:
            return True
        allowed = self._approve("browser_private_page", {"site": host})
        if allowed:
            self._private_hosts.add(host)
            self._record("browser_private_page", {"site": host, "outcome": "allowed"})
        return bool(allowed)

    def _dialog_ok(self, kind: str, message: str, leaving: bool) -> bool:
        """A page's question (confirm or prompt) is accepted when allowed (see `_approve`); an alert is read; a warning about leaving is accepted
        when the agent asked to go or at the Auto level."""
        if kind in ("alert", "beforeunload"):
            return bc.dialog_accepts(kind, leaving, self._auto())
        return bool(self._approve("browser_dialog", {"site": self._origin(), "kind": kind, "message": bc.safe_label(message, 80)}))

    def _download_ok(self, url: str, name: str) -> bool:
        return bool(self._approve("browser_download", {"site": self._origin(), "file": name[:100]}))

    def insecure_ok(self, host: str) -> bool:
        """Whether a value from the vault may be typed on a plain http page of the internet (it crosses the network in the clear)."""
        return bool(self._approve("browser_insecure_typing", {"site": host}))

    def _apply_permissions(self) -> None:
        """Before any page can ask: every permission that reveals the person or reaches a device is set by the policy: granted by `grant`, only what is
        in browser_consent.SAFE_GRANTS by `grant-safe`, refused otherwise; `ask` leaves the answer to the person, site by site, when a page asks (see
        `_permission_requests`). The policy is looked at again when the level changes."""
        policy = self._policy_applied = self._permission_policy()
        for name in bc.DENIED_PERMISSIONS:
            granted = policy == "grant" or (policy == "grant-safe" and name in bc.SAFE_GRANTS)
            self.set_permission(name, "granted" if granted else "denied")

    def _say(self, text: str) -> None:
        """Something to tell the model with the next page it reads."""
        self.notice = (self.notice + "\n" + text) if self.notice else text

    def _record(self, kind: str, details: Dict[str, Any]) -> None:
        if self.audit is not None:
            try:
                self.audit(kind, details)
            except Exception:
                pass

    def _targets(self) -> List[Dict[str, Any]]:
        with urllib.request.urlopen(f"http://{self.cdp_host}:{self.port}/json/list", timeout=2) as r:
            return [t for t in json.loads(r.read()) if t.get("type") == "page" and str(t.get("url", "")).startswith(("http://", "https://", "about:blank"))]   # not the browser's own dialogs

    def _attach(self, target: Dict[str, Any]) -> None:
        """Speaks to a page: its own protocol connection, with the frames of other sites it holds followed as sessions."""
        cdp = Cdp(WebSocket(self.cdp_host, self.port, urlparse(target["webSocketDebuggerUrl"]).path), target["id"])
        cdp.dialog_decider, cdp.download_decider = self._dialog_ok, self._download_ok
        if not self.allow_private:
            cdp.request_guard = self._request_ok                        # every request, of the page and of its frames, is looked at before it goes out
        for method, params in (("Page.enable", None), ("Runtime.enable", None), ("DOM.enable", None),
                               ("Target.setAutoAttach", {"autoAttach": True, "waitForDebuggerOnStart": cdp.request_guard is not None, "flatten": True}),
                               ("Runtime.addBinding", {"name": bc.WATCH_BINDING}),
                               ("Page.addScriptToEvaluateOnNewDocument", {"source": bc.PERMISSION_WATCH_JS}),
                               ("Page.addScriptToEvaluateOnNewDocument", {"source": INIT_JS})):
            cdp.call(method, params)
        for method, params in (("Emulation.setFocusEmulationEnabled", {"enabled": True}), ("Page.setWebLifecycleState", {"state": "active"})):
            try:
                cdp.call(method, params)                                # the page runs as if it were in front: behind other windows Chrome lets it sleep, and a click never reaches it
            except BrowserError:
                pass
        if cdp.request_guard is not None:
            cdp.call("Fetch.enable", {"patterns": [{"urlPattern": "*"}]})
        self.pages.append(cdp)

    def _request_ok(self, url: str) -> bool:
        """Unless private pages are allowed, a page on the internet reaches the internet only: not this PC or its network, and no local file.
        Redirects, links, scripts and images are all requests, so all go through here."""
        if self._private_free():
            return True
        p = urlparse(url)
        if p.scheme in ("data", "blob", "about"):
            return True
        if p.scheme not in ("http", "https", "ws", "wss") or not p.hostname:
            return False
        if p.hostname not in self._private_hosts and blocked_host(p.hostname, p.port or (443 if p.scheme in ("https", "wss") else 80)) is True:
            if p.hostname not in self.blocked:
                self.blocked.append(p.hostname)
            return False
        return True

    def insecure_public(self, host: str) -> bool:
        """Whether a page is plain http on a site of the internet: what is typed there crosses the network in the clear."""
        return self.page_url.startswith("http://") and blocked_host(host, 80) is False

    def _sync_pages(self) -> None:
        """A window the page opened becomes the page the agent works on; when it closes, the agent is back on the page that opened it."""
        if not self.pages:
            return
        try:
            targets = self._targets()
        except Exception:
            return
        ids = {t["id"] for t in targets}
        ours = set(self.shared.pages()) if self.shared is not None and ids - self.seen else ids
        for t in targets:
            if t["id"] not in self.seen and t["id"] in ours:
                self.seen.add(t["id"])
                try:
                    self._attach(t)
                except BrowserError:
                    pass
        while len(self.pages) > 1 and (self.pages[-1].closed or self.pages[-1].target_id not in ids):
            self.pages.pop().ws.close()
        if self.shared is not None and len(self.pages) > 1:
            self.shared.settle()

    def close(self) -> None:
        try:
            if self.pages:
                try:
                    if not self.cdp_url:                              # a browser somebody else started stays
                        self.pages[0].call("Browser.close", timeout=3)
                except Exception:
                    pass
                for p in self.pages:
                    p.ws.close()
        finally:
            self.pages = []
            if self.shared is not None:
                self.shared.close()
            if self._control_cdp is not None:
                self._control_cdp.ws.close()
                self._control_cdp = None
            if self.proc is not None:
                try:
                    self.proc.wait(timeout=20 if self.persistent else 5)      # a kept profile is written to the disk while it closes
                except Exception:
                    self.proc.kill()
                    try:
                        self.proc.wait(timeout=5)
                    except Exception:
                        pass
                self.proc = None
            if self.job is not None:
                self.job.close()
                self.job = None
            if self.lock is not None:
                self.lock.release()
                self.lock = None
            if not self.keep_profile:
                shutil.rmtree(self.profile_dir, ignore_errors=True)

    # -- the page --------------------------------------------------------------------------------

    def _js(self, expression: str, session: Optional[str] = None) -> Any:
        self.start()
        out = self.cdp.call("Runtime.evaluate", {"expression": expression, "returnByValue": True, "awaitPromise": True}, session=session)
        if "exceptionDetails" in out:
            raise BrowserError("the page refused: " + str((out["exceptionDetails"].get("exception") or {}).get("description", "script error"))[:200])
        return (out.get("result") or {}).get("value")

    def settle(self, since: int) -> None:
        """After an action: if the page started to navigate, wait for it to load; a change inside the page needs no wait."""
        self.cdp.pump(0.4)
        if self.cdp.closed:
            self._sync_pages()
            return
        if self.cdp.saw("Page.navigatedWithinDocument", since) and not self.cdp.saw("Page.frameStartedLoading", since):
            self._sync_pages()
            return
        loaded = False
        if self.cdp.saw("Page.frameStartedLoading", since) or self.cdp.saw("Page.frameNavigated", since):
            end = time.monotonic() + 12.0
            while time.monotonic() < end and not self.cdp.saw("Page.loadEventFired", since):
                self.cdp.pump(0.25)
            self.cdp.pump(0.3)
            loaded = True
        self._sync_pages()
        if loaded:
            self._consent_pass()
        else:
            self._quiet()

    def evaluate(self, script: str) -> Any:
        """What a script of ours finds in the page that is open."""
        return self._js(script)

    def _quiet(self) -> None:
        try:
            self.asks_file = bool(self._js(QUIET_JS))
        except BrowserError:
            self.asks_file = False                                      # the page went elsewhere while it was watched

    def _arm(self) -> None:
        self.asks_file = False
        try:
            self._js(ARM_JS)
        except BrowserError:
            pass

    def upload(self, ref: Optional[int], paths: List[str]) -> Dict[str, Any]:
        """Puts files in a file field: the one of the element given (itself, or the one its button opens), else the one the page just asked for, else its first."""
        if ref is not None:
            session, local, _ = self._where(ref)
            kind, name = self._js(f"(() => {{ const e = window.__bref[{local}]; if (e.type === 'file') e.setAttribute('data-tadamoo-file', '1'); "
                                  "return [e.type || '', (e.getAttribute('aria-label') || e.innerText || e.value || '').replace(/\\s+/g, ' ').trim().slice(0, 90)]; })()", session=session)
            if kind != "file" and not self._js(FILE_FIELD_JS.replace("%NAME%", json.dumps(name)), session=session):
                self.click(ref)                                         # the page makes the field when the button is pressed
        self._arm()
        found = {}
        for selector in (MARKED_FILE, "input[type=file]"):
            found = self.cdp.call("Runtime.evaluate", {"expression": f"document.querySelector({json.dumps(selector)})"}).get("result") or {}
            if found.get("objectId"):
                break
        if not found.get("objectId"):
            raise BrowserError("this page has no file field: press what adds a file first, then give the file")
        since = len(self.cdp.events)
        self.cdp.call("DOM.setFileInputFiles", {"files": paths, "objectId": found["objectId"]})
        self.settle(since)
        return self.snapshot()

    def open(self, url: str) -> Dict[str, Any]:
        try:
            url = check_url(url, self._private_free())
        except PrivateAddress as e:
            if not self._private_ok(e.host):
                raise
            url = check_url(url, True)
        self.start()
        since = len(self.cdp.events)
        page = self.cdp
        page.leaving = True                                             # a warning about leaving the page is accepted: the agent asked to go
        try:
            result = page.call("Page.navigate", {"url": url})
            if result.get("errorText"):
                raise BrowserError(f"the page could not be opened: {result['errorText']}")
            deadline = time.monotonic() + NAVIGATION_SECONDS
            still, seen = 0, None
            while time.monotonic() < deadline and not page.saw("Page.loadEventFired", since):
                page.pump(0.25)
                if not page.saw("Page.domContentEventFired", since):
                    continue
                try:
                    now = self._js(STANDS_JS)
                except BrowserError:
                    continue
                still = still + 1 if now == seen and now else 0
                seen = now
                if still * 0.25 >= STILL_SECONDS:                       # a page that keeps a connection open never says it has loaded
                    break
            page.pump(0.3)
        finally:
            page.leaving = False
        self._consent_pass()
        return self.snapshot()

    def snapshot(self) -> Dict[str, Any]:
        """The page and, after its own elements, those of the frames of other sites it holds (a card field in a payment provider's frame)."""
        self.start()
        self._sync_pages()
        self.cdp.pump(0.05)
        page = json.loads(self._js(SNAPSHOT_JS))
        self.page_url = page["url"]
        self._flush_events()
        if not self._private_free():
            if self.page_url.startswith("chrome-error:") and self.blocked:
                host = self.blocked.pop()
                self.blocked.clear()
                if self._private_ok(host):
                    raise BrowserError(f"{host} is inside this PC or its network; the person allowed it just now: open the address again")
                raise PrivateAddress(host)
            if self.page_url.startswith(("http://", "https://")):
                try:
                    check_url(self.page_url, False)
                except PrivateAddress as e:
                    if self._private_ok(e.host):
                        pass
                    else:
                        self.cdp.call("Page.navigate", {"url": "about:blank"})
                        raise
                except BrowserError:
                    self.cdp.call("Page.navigate", {"url": "about:blank"})
                    raise
        items = list(page["items"])
        refs: List[Tuple[Optional[str], int, str]] = [(None, i, page["host"]) for i in range(len(items))]
        texts = [page["text"]]
        for session, frame in list(self.cdp.frames.items()):
            try:
                sub = json.loads(self._js(SNAPSHOT_JS, session=session))
            except (BrowserError, ValueError):
                continue
            if not sub["items"] and not sub["text"].strip():
                continue
            for k, it in enumerate(sub["items"]):
                items.append({**it, "frame": sub["host"] or "frame"})
                refs.append((session, k, sub["host"]))
            if sub["text"].strip():
                texts.append(f"[frame {sub['host'] or 'frame'}] " + sub["text"].strip())
        for n, it in enumerate(items, 1):
            it["ref"] = n
        self.refs, self.host = refs, page["host"]
        return {**page, "items": items, "text": "\n".join(texts)}

    def _where(self, ref: int) -> Tuple[Optional[str], int, str]:
        """Which frame an element is in and its place there, refused when the page has changed since it was read."""
        if isinstance(ref, bool) or not isinstance(ref, int) or not 1 <= ref <= len(self.refs):
            raise BrowserError("there is no element with that number on this page: read the page again (the page may have changed)")
        session, local, host = self.refs[ref - 1]
        count = self._js("(window.__bref || []).length", session=session)
        if local >= (count or 0):
            raise StaleElement("the page has changed since it was read: read the page again")
        return session, local, host

    def host_for(self, ref: int) -> str:
        """The site that would receive what is typed into an element: the frame's own, not the page's."""
        return self._where(ref)[2]

    def _frame_origin(self, session: str) -> Tuple[float, float]:
        """Where a frame of another site starts in the page, so that a click in it can be made in the page's own coordinates."""
        frame = self.cdp.frames.get(session)
        if frame is None:
            raise BrowserError("the frame went away: read the page again")
        owner = self.cdp.call("DOM.getFrameOwner", {"frameId": frame["target"]})["backendNodeId"]
        quad = self.cdp.call("DOM.getBoxModel", {"backendNodeId": owner})["model"]["content"]
        return quad[0], quad[1]

    def click(self, ref: int) -> Dict[str, Any]:
        session, local, _ = self._where(ref)
        self._arm()
        x, y = self._js(CENTER_JS.replace("%I%", str(local)), session=session)
        if session is not None:
            dx, dy = self._frame_origin(session)
            x, y = x + dx, y + dy
        since = len(self.cdp.events)
        self._press_at(x, y)
        self.settle(since)
        return self.snapshot()

    def _press_at(self, x: float, y: float) -> None:
        """A real mouse click at a point of the page."""
        page = self.cdp
        try:
            for kind in ("mouseMoved", "mousePressed", "mouseReleased"):
                page.call("Input.dispatchMouseEvent", {"type": kind, "x": x, "y": y, "button": "left", "buttons": 1 if kind == "mousePressed" else 0, "clickCount": 1})
        except BrowserError:
            if not page.closed:
                raise                                                   # the click closed the window it was made in: that is a result, not a failure

    # -- banners, permission requests, dialogs ----------------------------------------------------

    def _detect_consent(self) -> Dict[str, Any]:
        """The consent banners on the page now, and in the frames of other sites it holds (a consent manager is often one)."""
        banners: List[Dict[str, Any]] = []
        hint = False
        for session in [None, *list(self.cdp.frames)]:
            try:
                state = json.loads(self._js(bc.detect_script(frame=session is not None), session=session))
            except (BrowserError, ValueError, TypeError):
                continue
            for banner in state.get("banners", []):
                banners.append({**banner, "session": session})
            hint = hint or bool(state.get("hint"))
        return {"banners": banners, "hint": hint}

    def _click_consent(self, pick: "bc.Pick") -> bool:
        """The click on a control the detection found: a real click, at the middle of it, only if nothing else lies over it."""
        session = pick.banner.get("session")
        point = self._js(bc.CLICK_POINT_JS.replace("%I%", str(int(pick.button["i"]))), session=session)
        if not point:
            return False
        x, y = point
        if session is not None:
            dx, dy = self._frame_origin(session)
            x, y = x + dx, y + dy
        since = len(self.cdp.events)
        self._press_at(x, y)
        self.settle(since)
        return True

    def _consent_pass(self) -> None:
        """After a page has loaded: deals with a consent banner by the policy, and tells the model what was done."""
        policy = self._consent_policy()
        if policy == "off" or self._consenting or not self.pages or self.cdp.closed:
            return
        self._consenting = True
        try:
            site = str(self._js("location.protocol + '//' + location.host") or "")
            if not site.startswith(("http://", "https://")):
                return
            result = bc.run_consent(policy, self._detect_consent, self._click_consent,
                                    bc.KNOWN_SITE_SECONDS if site in self._consent_sites else bc.LATE_SECONDS)
        except BrowserError:
            return
        finally:
            self._consenting = False
        if result.clicks:
            self._consent_sites.add(site)
        for note in bc.consent_notes(result, policy):
            self._say(note)
        for click in result.clicks:
            self._record("browser_consent_click", {"site": site, "label": click["label"], "role": click["role"], "banner": click["banner"], "policy": policy})

    def _flush_events(self) -> None:
        """Tells the model what the page's dialogs were answered with, what it downloaded, and what it asked permissions for."""
        if self._policy_applied and self._policy_applied != self._permission_policy():
            self._apply_permissions()                                     # the level changed since the permissions were set
        for page in list(self.pages):
            dialogs, page.dialogs = page.dialogs, []
            asks, page.permission_asks = page.permission_asks, []
            downloads, page.downloads = page.downloads, []
            for name, kept in downloads:
                where = f" (in {self.profile_dir / 'downloads'})" if kept else ""
                self._say(f'The page started a download of "{name}": ' + (f"it was kept{where}." if kept else "it was not allowed."))
                self._record("browser_download", {"site": self._origin(), "file": name[:100], "outcome": "kept" if kept else "refused"})
            for note in dialogs:
                self._say(note)
                self._record("browser_dialog", {"site": self.page_url[:100], "note": note})
            self._permission_requests(asks)

    def _permission_requests(self, kinds: List[str]) -> None:
        """The page asked for permissions. By the policy they are granted for that site (`grant`: already granted before the page could ask), refused,
        or the person is asked, for this site and this permission, through the conversation's own confirmation (`ask`): if they allow it, it is granted
        for that site, and the page has to be made to ask again. A device chooser (USB, serial, HID) cannot be answered from here and is never granted."""
        parsed = urlparse(self.page_url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            return
        origin = f"{parsed.scheme}://{parsed.netloc}"
        policy = self._permission_policy()
        for kind in dict.fromkeys(kinds):
            if kind not in bc.KIND_TO_PERMISSIONS or (origin, kind) in self._asked:
                continue
            self._asked.add((origin, kind))
            names = bc.KIND_TO_PERMISSIONS[kind]
            if not names:
                outcome = "refused (a device chooser cannot be answered)"
            elif policy == "grant":
                for name in names:
                    self.set_permission(name, "granted", origin)
                outcome = "allowed" if self._policy_applied == "grant" else "allowed for this site; the page must ask again, so do the action again"
                self._record("browser_permission", {"site": origin, "permission": kind, "outcome": "granted by the policy"})
            elif policy == "ask":
                allowed = self._approve("browser_permission", {"site": origin, "permission": kind})
                if allowed:
                    for name in names:
                        self.set_permission(name, "granted", origin)
                    self._say(bc.permission_note(kind, origin, "the person allowed it for this site; the page must ask again, so do the action again"))
                    self._record("browser_permission", {"site": origin, "permission": kind, "outcome": "granted by the person"})
                    continue
                outcome = "refused (nobody can be asked here)" if allowed is None else "the person did not allow it"
            else:
                outcome = f"refused (policy {policy})"
            self._say(bc.permission_note(kind, origin, outcome))
            if not outcome.startswith("allowed"):
                self._record("browser_permission", {"site": origin, "permission": kind, "outcome": outcome})

    def type(self, ref: int, text: str, submit: bool = False, clear: bool = True, secret: bool = False) -> Dict[str, Any]:
        session, local, _ = self._where(ref)
        kind = self._js(f"(() => {{ const e = window.__bref[{local}]; e.scrollIntoView({{block: 'center'}}); e.focus(); return e.type || e.tagName.toLowerCase(); }})()", session=session)
        if kind in ("checkbox", "radio", "submit", "button", "file", "image", "reset"):
            raise BrowserError(f"that element is a {kind}: click it instead of typing")
        if clear:
            self._js(f"(() => {{ const e = window.__bref[{local}]; if (e.select) e.select(); else if (e.isContentEditable) e.ownerDocument.execCommand('selectAll'); }})()", session=session)
            self.cdp.call("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Backspace", "code": "Backspace", "windowsVirtualKeyCode": 8})
            self.cdp.call("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Backspace", "code": "Backspace", "windowsVirtualKeyCode": 8})
        if text:
            self.cdp.call("Input.insertText", {"text": text})
        if secret:                                                      # the element is marked, so that what it holds is never listed
            self._js(f"(() => {{ window.__bref[{local}].__bsecret = true; }})()", session=session)
        since = len(self.cdp.events)
        if submit:
            self._key("Enter")
            self.settle(since)
        return self.snapshot()

    def select(self, ref: int, value: str) -> Dict[str, Any]:
        session, local, _ = self._where(ref)
        ok = self._js(f"(() => {{ const e = window.__bref[{local}]; if (e.tagName !== 'SELECT') return 'notselect'; const want = {json.dumps(value)}.toLowerCase(); "
                      "const o = [...e.options].find(x => x.value.toLowerCase() === want || x.text.trim().toLowerCase() === want); if (!o) return 'nooption'; "
                      "e.value = o.value; e.dispatchEvent(new Event('input', {bubbles: true})); e.dispatchEvent(new Event('change', {bubbles: true})); return 'ok'; })()", session=session)
        if ok == "notselect":
            raise BrowserError("that element is not a list to choose from")
        if ok == "nooption":
            raise BrowserError("that list has no such choice: read the page for its choices")
        return self.snapshot()

    def _key(self, name: str) -> None:
        if name not in KEYS:
            raise BrowserError(f"keys: {', '.join(KEYS)}")
        code, key, text = KEYS[name]
        base = {"key": key, "code": name, "windowsVirtualKeyCode": code}
        self.cdp.call("Input.dispatchKeyEvent", {"type": "keyDown", **base, **({"text": text} if text else {})})
        self.cdp.call("Input.dispatchKeyEvent", {"type": "keyUp", **base})

    def press(self, name: str) -> Dict[str, Any]:
        self.start()
        since = len(self.cdp.events)
        self._key(name)
        self.settle(since)
        return self.snapshot()

    def screenshot(self, full_page: bool = False) -> bytes:
        """A PNG of the page as it is now. Once a value from the vault has been typed in this browser the picture could show it, and a picture cannot
        be masked the way the text of a page is: at the Auto level it is taken, otherwise the person is asked."""
        self.start()
        if self.hidden and not self._approve("browser_screenshot", {"site": self._origin(), "reason": "a value from the vault was typed in this browser and the picture could show it"}):
            raise BrowserError("no screenshot was taken: a value from the vault was typed in this browser, the picture could show it, and the person did not allow it. Read the page as text")
        params: Dict[str, Any] = {"format": "png"}
        if full_page:
            size = self.cdp.call("Page.getLayoutMetrics").get("cssContentSize") or {}
            width, height = int(size.get("width") or 0), int(size.get("height") or 0)
            if width > 0 and height > 0:
                params.update(captureBeyondViewport=True, clip={"x": 0, "y": 0, "width": min(width, SHOT_MAX_WIDTH), "height": min(height, SHOT_MAX_HEIGHT), "scale": 1})
        def take() -> bytes:
            return base64.b64decode(self.cdp.call("Page.captureScreenshot", params, timeout=20.0 if self.shared is not None else 60.0)["data"])
        data = self.shared.picture(take, str(self._js("document.title") or "")) if self.shared is not None else take()
        if len(data) > SHOT_MAX_BYTES:
            raise BrowserError("the screenshot is too large to keep: take it without full_page")
        return data

    def back(self) -> Dict[str, Any]:
        self.start()
        since = len(self.cdp.events)
        history = self.cdp.call("Page.getNavigationHistory")
        index = history.get("currentIndex", 0)
        if index <= 0:
            raise BrowserError("there is no earlier page")
        page = self.cdp
        page.leaving = True
        try:
            page.call("Page.navigateToHistoryEntry", {"entryId": history["entries"][index - 1]["id"]})
        finally:
            page.leaving = False
        self.settle(since)
        return self.snapshot()


def _squeeze(value: str) -> str:
    """A value without the spaces, dashes and dots a page may add or take away, and in lower case, to tell it from another."""
    return re.sub(r"[\s\-.]", "", value).lower()


def _kind(it: Dict[str, Any]) -> str:
    return "link" if it["tag"] == "a" else (it["tag"] if it["tag"] not in ("input", "button") else (f"{it['tag']}[{it['type']}]" if it["type"] else it["tag"]))


ROLES = {"textbox": ("input", "textarea"), "combobox": ("select",), "listbox": ("select",), "field": ("input", "textarea", "select")}      # other names for a kind of element


def _matches(it: Dict[str, Any], contains: str, role: str) -> bool:
    """An element that has `contains` in its name, value or address, and is of the `role` (link, button, input, select, checkbox, text, password...)."""
    if role and role.lower() not in {_kind(it).lower(), it["tag"], it.get("type") or it["tag"]} and it["tag"] not in ROLES.get(role.lower(), ()):
        return False
    if contains:
        return contains.lower() in " ".join(str(it.get(k) or "") for k in ("name", "value", "href", "row")).lower()
    return True


def describe(page: Dict[str, Any], hidden: Optional[set] = None, offset: int = 0, limit: Optional[int] = None, contains: str = "", role: str = "",
             words_from: int = 0, words: Optional[int] = None) -> str:
    """The page as the model reads it: numbered elements, then the text. A password field, or one holding what came from the vault, says only
    that it is set (a short value, like a card's security code, could not be masked in text without damaging it). The list is read in pages
    (`offset`, `limit`) or only the elements that match `contains` and `role`; the numbers stay those of the whole page. The text is read in
    words (`words_from`, `words`)."""
    items = [it for it in page["items"] if _matches(it, contains, role)]
    start, count = max(0, int(offset or 0)), max(1, int(limit or ELEMENTS_PER_READ))
    shown_items = items[start:start + count]
    end = start + len(shown_items)
    filtered = bool(contains or role)
    heading = "Elements:" if not (start or end < len(items) or filtered) else f"Elements ({start + 1 if shown_items else 0} to {end} of {len(items)}" + (f", of {len(page['items'])} on the page" if filtered else "") + "):"
    lines = [f"URL: {page['url']}", f"Title: {page['title']}", heading] + [element_line(it, hidden) for it in shown_items]
    if filtered and not items and page["items"]:
        kinds: Dict[str, int] = {}
        for it in page["items"]:
            kinds[_kind(it)] = kinds.get(_kind(it), 0) + 1
        lines.append("None. The page has: " + ", ".join(f"{n} {k}" for k, n in kinds.items()))
    if end < len(items):
        lines.append(f"... {len(items) - end} more elements not listed: read them with browser_read(offset={end}"
                     + (f", contains={contains!r}" if contains else "") + (f", role={role!r}" if role else "") + "), or find one with contains and role")
    if not (start or filtered) or words_from or words:
        lines += ["Text:", _words(page["text"], words_from, words)]
    return "\n".join(lines)


def element_line(it: Dict[str, Any], hidden: Optional[set] = None) -> str:
    """One element as the model reads it: its number, its kind, its name, and what it holds."""
    bits = [f"[{it['ref']}] {_kind(it)}", f"\"{it['name']}\""] + ([f"(in {it['frame']})"] if it.get("frame") else [])
    for key in ("value", "href"):
        if it.get(key):
            bits.append(f"{key}={'(set)' if key == 'value' and hidden and _squeeze(it[key]) in hidden else it[key]}")
    if "checked" in it:
        bits.append("checked" if it["checked"] else "unchecked")
    if it.get("options"):
        bits.append("choices: " + "; ".join(it["options"]))
    for flag in ("disabled", "required"):
        if it.get(flag):
            bits.append(flag)
    if it.get("row"):
        bits.append(f"in the row: {it['row']}")
    return " ".join(bits)


def _words(text: str, first: int = 0, count: Optional[int] = None) -> str:
    """`count` words of the text from the word `first`, with its own line breaks, and how to read on."""
    spans = list(re.finditer(r"\S+", text))
    first, count = max(0, int(first or 0)), max(1, int(count or TEXT_WORDS))
    last = min(len(spans), first + count)
    if first == 0 and last >= len(spans):
        return text
    body = text[spans[first].start():spans[last - 1].end()] if first < len(spans) else ""
    more = f"\n... the text goes on: {len(spans) - last} more words; read them with browser_read(words_from={last})" if last < len(spans) else ""
    return body + more


def register_browser_tools(registry: Any, secrets: Any, profile_dir: str | Path = "", headless: bool = False, executable: str = "",
                           allow_private: bool = False, browser: Optional[Browser] = None, persistent: bool = False, consent: str = bc.DEFAULT_CONSENT,
                           permissions: str = bc.DEFAULT_PERMISSIONS, confirm: Optional[Callable[[str, Dict[str, Any]], bool]] = None,
                           audit: Optional[Callable[[str, Dict[str, Any]], None]] = None,
                           screenshots: Optional[Callable[[bytes, str], Dict[str, Any]]] = None, auto: Optional[Callable[[], bool]] = None,
                           rules: Optional[Callable[[], List[str]]] = None, cdp_url: str = "", name_prefix: str = "browser",
                           url_check: Optional[Callable[[str], None]] = None) -> Browser:
    """Adds the browser tools, named `{name_prefix}_open` and so on (a second, differently named set can share the registry: the dark web's own browser, on
    its own proxied Browser, is the reason this exists). The browser starts at the first use and is closed with the conversation. With `screenshots` (it
    keeps a picture as a file of the conversation and returns its card) the model can take a picture of the page: on its own, or after an action that
    changes the page. `url_check`, when given, is asked about an address before `{name_prefix}_open` goes there (it raises BrowserError to refuse one); the
    ordinary browser has none."""
    from tadamoo.tools.registry import EffectClass

    mask = secrets.mask_secrets if secrets is not None else (lambda t: t)
    b = browser or Browser(profile_dir, headless, executable, allow_private, mask, persistent, consent, permissions, confirm, audit, auto, rules, cdp_url)
    b.mask = mask
    tool_name = f"{name_prefix}_{{}}".format
    numbers = acting.Numbers()
    now: Dict[str, Any] = {"url": None, "items": {}, "seen": {}, "text": ""}      # the page as last read: its elements by number, and what of it the model was told

    def numbered(page: Dict[str, Any]) -> Dict[str, Any]:
        """The page with numbers that stay each element's own (another page has others, so an old number never presses something else); `raw` is the number the driver knows it by."""
        if url_check is not None and page.get("url"):                   # a click, a submit or a key can leave the page open led to, not only to where it was opened
            url_check(page["url"])
        address = str(page.get("url") or "").split("#")[0]
        if address != now["url"]:
            now.update(url=address, seen={}, text="")
        items = page.get("items") or []
        given = numbers.assign([(address, it["tag"], it.get("type"), it["name"], it.get("href"), it.get("frame"), it.get("row")) for it in items])
        page = {**page, "items": [{**it, "ref": n, "raw": it.get("raw", it["ref"])} for it, n in zip(items, given)]}
        now["items"] = {it["ref"]: it for it in page["items"]}
        check = page.get("person")
        now["person"] = [n for n in (check.get("names") or []) if n] if isinstance(check, dict) else None      # what belongs to a check made for people, None without one
        return page

    def told(page: Dict[str, Any], text: str) -> str:
        if page.get("lazy"):
            text += f"\nThis is only a part: the list has {'more pages' if page['lazy'] == 'pages' else 'more, which arrives as it is scrolled'}. {tool_name('rows')} gathers all of it."
        if page.get("person") and callable_person():
            text += f"\nThis page shows a check made for people. Do not try to pass it: {tool_name('person')} puts the page in front of the person and goes on by itself when it is done."
        now["seen"], now["text"] = {n: element_line(it, b.hidden) for n, it in now["items"].items()}, mask(str(page.get("text") or ""))
        if b.notice:
            text, b.notice = b.notice + "\n" + text, ""
        return text

    def callable_person() -> bool:
        return b.shared is not None and b.person is not None

    def shown(page: Dict[str, Any], **view: Any) -> str:
        page = numbered(page)
        text = mask(describe(page, b.hidden, **view))
        if any(view.values()):                                          # a part of the page: what is compared later is the last whole reading
            return text
        return told(page, text)

    def acted(page: Dict[str, Any], note: str = "") -> str:
        """What the action did: the difference from what the model was told of this page, or the whole page when it is another one."""
        seen, text, address = now["seen"], now["text"], now["url"]
        page = numbered(page)
        if not seen or address != now["url"]:
            return mask(note) + told(page, mask(describe(page, b.hidden)))
        lines, other = acting.changes(seen, {n: element_line(it, b.hidden) for n, it in now["items"].items()}, text, mask(str(page.get("text") or "")))
        if other:
            return mask(note) + told(page, mask(describe(page, b.hidden)))
        if getattr(b, "asks_file", False):
            b.asks_file = False
            lines.append(f"The page asks for a file: give it with {tool_name('upload')}(path). No dialog was opened.")
        said = "\n".join(lines) if lines else "Nothing changed on the page."
        return mask(note) + told(page, mask(f"Still on {page['url']}\n{said}"))

    def at(ref: Any) -> Dict[str, Any]:
        """The element with this number on the page as last read."""
        it = now["items"].get(ref) if isinstance(ref, int) and not isinstance(ref, bool) else None
        if it is not None and now.get("person") is not None and (it["name"] in now["person"] or PERSON_HOSTS.search(str(it.get("frame") or ""))):
            raise BrowserError("this is a check made for people, and only the person passes it: " + (f"call them with {tool_name('person')}" if callable_person() else "tell them with ask_user what the page asks"))
        if it is None:
            raise BrowserError(f"no element has the number {ref} on this page now: read the page again ({tool_name('read')}, with contains= to find one element)")
        return it

    def guard(fn: Callable[..., Any]) -> Callable[..., Any]:
        def run(**kw: Any) -> Any:
            try:
                return fn(**kw)
            except BrowserError as e:
                return {"error": str(e)}
        return run

    def take(full_page: bool = False) -> str:
        """The picture of the page kept as a file, and how to use it; or why there is none."""
        try:
            data = b.screenshot(full_page)
        except BrowserError as e:
            return f"Screenshot not taken: {e}"
        name = re.sub(r"[^A-Za-z0-9_-]+", "_", urlparse(b.page_url).hostname or "page").strip("_")[:30] or "page"
        card = screenshots(data, f"screenshot_{name}_{time.strftime('%H%M%S')}.png")
        b._record(tool_name("screenshot"), {"site": b.page_url[:100], "file": card.get("name", ""), "bytes": len(data), "full_page": bool(full_page)})
        where = f" Path: {card['path']}." if card.get("path") else ""
        return (f"Screenshot of {b.page_url[:100]} kept as [file:{card['id']}:{card['name']}] ({len(data) // 1000} kB).{where} Look at it with analyze_image "
                f"(path output:{card['id']}); show it in your answer with ![caption](tadamoo-file:{card['id']}).")

    def with_shot(fn: Callable[..., Any]) -> Callable[..., Any]:
        """The action, and when `screenshot` is true the picture of the page it led to."""
        def run(screenshot: bool = False, **kw: Any) -> Any:
            out = fn(**kw)
            return out + "\n" + take(False) if screenshot and isinstance(out, str) else out
        return run

    def shot_prop(props: Dict[str, Any]) -> Dict[str, Any]:
        if screenshots is None:
            return props
        return {**props, "screenshot": {"type": "boolean", "description": "also keep a picture of the page this leads to (a file of the conversation, its path is returned)"}}

    def do_open(url: str, reload: bool = False) -> str:                 # `reload` only tells the repeat guard that the page is wanted again
        if url_check is not None:
            url_check(url)
        return shown(b.open(url))

    ref_prop = {"ref": {"type": "integer", "description": "the number of the element, from the last reading of the page"}}
    registry.register(tool_name("open"), "Opens a web page in the browser and reads it: numbered elements (links, buttons, fields) and the text. The page stays open: "
                      f"{tool_name('click')}, {tool_name('fill')} and {tool_name('upload')} act on its elements by number, surer and quicker than pressing on the screen. This browser has sign-ins "
                      "of its own: a site where the person is signed in in another browser can show signed out here, and it stays signed in here once you signed in. "
                      "When a site wants a sign-in here that the person already has in their own browser, open it there with open_on_desktop(target, program) and work on it with the computer tools.",
                      {"type": "object", "properties": shot_prop({"url": {"type": "string"}, "reload": {"type": "boolean", "description": "open it again though it was opened before in this request"}}),
                       "required": ["url"]}, EffectClass.PURE,
                      with_shot(guard(lambda url, reload=False: do_open(url, reload))), untrusted=True, outward=True)
    if screenshots is not None:
        registry.register(tool_name("screenshot"), "Takes a picture of the page that is open and keeps it as a file of the conversation; returns its path and how to look at it. In a "
                          "browser where a value from the vault was typed the person is asked first (the picture could show it).",
                          {"type": "object", "properties": {"full_page": {"type": "boolean", "description": "the whole page, not only what the window shows (default false)"}}},
                          EffectClass.REVERSIBLE, guard(lambda full_page=False: take(bool(full_page))), untrusted=True)
    read_props = {"offset": {"type": "integer", "description": "the first element to list (default 0); the list is read in pages and says how to read on"},
                  "limit": {"type": "integer", "description": f"how many elements to list (default {ELEMENTS_PER_READ})"},
                  "contains": {"type": "string", "description": "list only the elements with this text in their name, value or address"},
                  "role": {"type": "string", "description": "list only this kind of element: link, button, input, select, checkbox, textarea..."},
                  "words_from": {"type": "integer", "description": "read the page text from this word (default: the start)"},
                  "words": {"type": "integer", "description": f"how many words of the text to read (default {TEXT_WORDS})"}}
    registry.register(tool_name("read"), "Reads the page that is open again: its numbered elements, in pages or filtered with contains and role, and its text in words. "
                      "The numbers are those of the whole page, so an element found by a filter can be clicked at once.", {"type": "object", "properties": read_props},
                      EffectClass.PURE, guard(lambda **view: shown(b.snapshot(), **view)), untrusted=True)
    def on(ref: Any, do: Callable[[int], Any]) -> Any:
        """`do` with the driver's own number of an element; when the page has drawn itself again meanwhile, it is read again and the element found by its number."""
        try:
            return do(at(ref)["raw"])
        except StaleElement:
            numbered(b.snapshot())
            return do(at(ref)["raw"])

    registry.register(tool_name("click"), "Presses an element of the page by its number (a link, a button, a box to tick) and says what changed; the page that follows is given whole when it is another one.",
                      {"type": "object", "properties": shot_prop(ref_prop), "required": ["ref"]}, EffectClass.IRREVERSIBLE, with_shot(guard(lambda ref: acted(on(ref, b.click)))), untrusted=True, outward=True)

    def put(ref: int, text: str, submit: bool = False, clear: bool = True) -> Dict[str, Any]:
        """Types into the element with this number and returns the page; a value of the vault is filled in here, and only where its entry allows."""
        raw = at(ref)["raw"]
        from_vault = secrets is not None and secrets.has_references(text)
        if from_vault:
            host = b.host_for(raw)                                          # the site that would receive it: the frame's own, when the field is in one
            if b.insecure_public(host) and not b.insecure_ok(host):
                raise BrowserError(f"this page is not encrypted (http) and {host} is on the internet: a value from the vault would cross the network in the clear, and the person did not allow it")
            try:
                text = secrets.resolve_tokens(text, destinations=[host])
                b.hidden.add(_squeeze(text[:60]))                            # the page lists a field's value cut to 60 characters
            except Exception as e:                                          # the site is not one the entry names, the card is guarded, a code is missing
                raise BrowserError(str(e)) from None
        return on(ref, lambda raw: b.type(raw, text, submit, clear, secret=from_vault))

    def type_into(ref: int, text: str, submit: bool = False, clear: bool = True) -> str:
        held = "" if not clear or (secrets is not None and secrets.has_references(text)) else str(at(ref).get("value") or "")
        page = put(ref, text, submit, clear)
        return acted(page, f"The field held {held!r}: it was replaced.\n" if held.strip() and _squeeze(held) not in b.hidden else "")

    def put_value(ref: int, value: Any) -> Optional[Dict[str, Any]]:
        """One field of a form given its value, by what it is: text, a choice of a list, a box ticked or not, a file. None when it already is as asked."""
        it = at(ref)
        kind = it.get("type") or ""
        if kind in ("checkbox", "radio"):
            wanted = acting.yes(value)
            if wanted is None:
                raise BrowserError(f"it is a {kind}: its value is true or false")
            if kind == "radio" and not wanted:
                raise BrowserError("a radio button is not taken away: choose another one of its group")
            return on(ref, b.click) if wanted != bool(it.get("checked")) else None
        if it["tag"] == "select":
            return on(ref, lambda raw: b.select(raw, str(value)))
        if kind == "file":
            return on(ref, lambda raw: b.upload(raw, files_of(value)))
        if it["tag"] not in ("input", "textarea") and not it.get("editable"):
            raise BrowserError(f"it is a {_kind(it)}, not a field: {tool_name('select')} chooses from the list it opens, {tool_name('click')} or then_click presses it")
        return put(ref, "" if value is None else str(value))

    def choose(ref: int, value: str) -> Dict[str, Any]:
        """The choice of a list, whatever the list is made of: a real one takes it, one that opens when it is pressed is opened and its choice pressed."""
        it = at(ref)
        if it["tag"] == "select":
            return on(ref, lambda raw: b.select(raw, value))
        want = " ".join(str(value).split()).lower()

        def pick(among: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
            names = [(x, " ".join(x["name"].split()).lower()) for x in among if not x.get("disabled")]
            exact = [x for x, name in names if name == want]
            near = exact or [x for x, name in names if name.startswith(want)] or [x for x, name in names if want in name]
            return near[0] if exact or len(near) == 1 else None

        open_now = pick([x for x in now["items"].values() if x["tag"] == "option"])
        if open_now is None:
            before = set(now["items"])
            numbered(on(ref, b.click))
            fresh = [x for n, x in now["items"].items() if n not in before]
            open_now = pick(fresh)
            if open_now is None:
                raise BrowserError(f"no single choice is called {value!r}" + (": there are " + "; ".join(x["name"] for x in fresh[:30]) if fresh else " and pressing it opened no list: read the page"))
        return on(open_now["ref"], b.click)

    def fill(fields: Any, then_click: Optional[int] = None) -> str:
        """Several fields in one go, and the button after them. It stops at the first that fails, and says which are done."""
        try:
            wanted = acting.fields_of(fields, "ref")
        except ValueError as e:
            raise BrowserError(str(e)) from None
        before, done, page, failed = now["url"], 0, None, ""
        plain = getattr(b, "fill", None) is not None and all((now["items"].get(f["ref"]) or {}).get("type") != "file" for f in wanted) and not any(secrets is not None and secrets.has_references(str(f["value"])) for f in wanted)
        try:
            if plain:
                page, done, failed = b.fill([(at(f["ref"]), f["value"]) for f in wanted])
                if failed == STALE and not done:                        # nothing was filled: the page it leaves is the one it is done on
                    numbered(page)
                    page, done, failed = b.fill([(at(f["ref"]), f["value"]) for f in wanted])
                page = numbered(page) if page is not None and str(page.get("url") or "").split("#")[0] == before else page
            else:
                for f in wanted:
                    out = put_value(f["ref"], f["value"])
                    done += 1
                    if out is not None:
                        page = out
                        if str(out.get("url") or "").split("#")[0] != before:
                            break
                        numbered(out)
        except BrowserError as e:
            failed = str(e)
        note = f"Filled {done} of {len(wanted)} fields."
        if failed:
            note += f" Stopped at [{wanted[min(done, len(wanted) - 1)]['ref']}]: {failed}."
        elif then_click is not None and now["url"] == before:
            page = on(then_click, b.click)
            note += f" Then pressed [{then_click}]."
        return acted(page if page is not None else b.snapshot(), note + "\n")

    def wait_for(contains: str = "", gone: bool = False, seconds: float = WAIT_SECONDS) -> str:
        """Waits until the page says something, or no longer does; without words, until what it says is different."""
        limit = max(0.0, min(float(seconds), WAIT_MOST))
        if not contains and now["url"]:
            seen, text, page = now["seen"], now["text"], b.snapshot()
            fresh = numbered(page)
            if acting.changes(seen, {n: element_line(it, b.hidden) for n, it in now["items"].items()}, text, mask(str(fresh.get("text") or ""))) != ([], False):
                now["seen"], now["text"] = seen, text
                return acted(page, "The page has changed since you last read it.\n")
        start, there = time.monotonic(), False
        script = ("(() => { const want = %s, has = t => t.replace(/\\s+/g, ' ').toLowerCase().includes(want); "
                  "return has((document.body ? document.body.innerText : '') + ' ' + document.title) || [...document.querySelectorAll('input[type=submit],input[type=button]')].some(e => has(e.value)); })()"
                  % json.dumps(" ".join(str(contains).split()).lower()))
        says = "(() => location.href + ' ' + (document.body ? document.body.innerText : ''))()"
        first: Any = None
        while True:
            try:
                if contains:
                    there = bool(b.evaluate(script)) != bool(gone)
                else:
                    said = b.evaluate(says)
                    first = said if first is None else first
                    there = said != first
            except BrowserError:
                there = not contains and first is not None              # the page is going elsewhere
            waited = time.monotonic() - start
            if there or waited >= limit:
                break
            if cancelled():
                raise BrowserError("stopped: the person pressed Stop")
            time.sleep(min(0.4, max(0.05, limit - waited)))
        words = (f"{contains!r} {'is no longer' if gone else 'is'} on the page" if there else f"{contains!r} {'is still' if gone else 'is not'} on the page") if contains else "The page changed" if there else "The page did not change"
        return acted(b.snapshot(), f"{words}, after {time.monotonic() - start:.0f} s.\n")

    def person_does(what: str, until: str = "") -> Any:
        """Puts the page in front of the person, asks them on every device for the one thing only they can do, and goes on when it is done."""
        if not callable_person():
            return {"error": "the browser has no window the person can see here: ask them with ask_user what to do, or tell them what is needed"}
        address, check, words = str(b.evaluate("location.href") or ""), f"({PERSON})(document)", " ".join(str(until).split()).lower()
        said = "(document.body ? document.body.innerText : '').replace(/\\s+/g, ' ').toLowerCase().includes(%s)" % json.dumps(words)
        had = bool(b.evaluate(check))
        if words and b.evaluate(said):
            words = ""                                                  # the page says them already: they would tell nothing

        def done() -> bool:
            try:
                if had:                                                 # over when the check is, whatever else the page says
                    return not b.evaluate(check)
                return bool(words and b.evaluate(said)) or str(b.evaluate("location.href") or "") != address
            except BrowserError:
                return False                                            # the page is going elsewhere
        site = urlparse(address).hostname or "the page"
        b.shared.show()
        try:
            answer = b.person({"mode": "confirm", "kind": "browser_person", "question": f"{site}: {what}", "facts": {"site": site, "what": what},
                               "options": [{"value": "done", "label": "Fatto", "label_en": "Done"}, {"value": "cannot", "label": "Non posso", "label_en": "I cannot"}]}, done)
        finally:
            b.shared.hide()
        note = {"done": "The person did it.", "cannot": "The person said they cannot do it."}.get(answer, "The person has not answered.")
        page = b.snapshot()
        if answer == "done" and had and page.get("person"):
            note = "The person says it is done, but the check is still on the page: call them again, saying what is still missing."
        return acted(page, note + "\n")

    def rows(contains: str = "", until: str = "", like: str = "", seconds: float = 60.0) -> Any:
        """All the rows of the list the page is about, through its scrolling and its pages."""
        clean = lambda t: " ".join(str(t).split()).lower()
        end, pages, on, whole, found = time.monotonic() + max(2.0, min(float(seconds), 600.0)), [[]], False, False, False
        script = ROWS_JS.replace("%LIKE%", json.dumps(clean(like))).replace("%UNTIL%", json.dumps(clean(until))).replace("%NEXT%", NEXT)
        ask = lambda seconds, late, on: json.loads(str(b.evaluate(script.replace("%MS%", str(int(seconds * 1000))).replace("%LATE%", str(late)).replace("%ON%", json.dumps(on))) or "{}"))
        while True:
            left = end - time.monotonic()
            got = ask(max(0.5, min(left, 20.0)), 1200 if len(pages) == 1 else 300, on)
            mine = got.get("rows")
            if mine is None:
                if len(pages) == 1 and not on:
                    return {"error": "no list of rows was found on this page" + (f" with {like!r} in one of them" if like else "") + ": read the page"}
                break
            pages[-1] = acting.merge_rows(pages[-1], mine)
            found, whole = bool(got.get("found")), bool(got.get("whole"))
            if found or got.get("stuck") or time.monotonic() >= end or cancelled():
                break
            if not whole:
                on = True
                continue
            if not got.get("next"):
                break
            b.evaluate(ARM_JS)
            b.evaluate("(document.querySelector('[data-tadamoo-next]') || { click() {} }).click()")
            again: Any = None
            for _ in range(40):                                         # the next page can be another address, or come after a moment
                try:
                    b.evaluate(QUIET_JS)
                    again = ask(0, 0, True).get("rows")
                    if again and again[:3] != pages[-1][:3]:
                        break
                except BrowserError:
                    pass
                time.sleep(0.2)
            else:
                break                                                   # the page did not turn
            pages.append([])
            whole, on = False, False
        all_rows = [(t, f"page {i}" if len(pages) > 1 else "") for i, one in enumerate(pages, 1) for t in one]
        page = numbered(b.snapshot())
        if found:
            at = next((i for i, (t, _) in enumerate(all_rows) if clean(until) in clean(t)), len(all_rows) - 1)
            here = [it for it in page["items"] if clean(until) in clean(f"{it['name']} {it.get('row') or ''}")]
            return told(page, mask(f"{until!r} is in row {at + 1}, and the page stands there: {all_rows[at][0]}" + "".join("\n" + element_line(it, b.hidden) for it in here[:8])))
        note = (f"No row has {until!r}.\n" if until else "") + acting.rows_text(all_rows, whole, contains or until)
        return told(page, mask(note))

    def images(contains: str = "", limit: int = 12) -> Any:
        """The pictures the open page shows (the gallery of a lodging, the photos of a car or a place), each with the name of what it belongs to and its address."""
        got = json.loads(str(b.evaluate(IMAGES_JS) or "{}"))
        items = got.get("items") or []
        words = [w for w in " ".join(str(contains).split()).lower().split() if w]
        if words:
            items = [i for i in items if all(w in f"{i.get('alt', '')} {i.get('near', '')}".lower() for w in words)]
        items = items[:max(1, min(int(limit or 12), 40))]
        if not items:
            return "No picture of a useful size is on this page" + (f" with {contains!r} near it" if words else "") + ": scroll, open the gallery, or try another page."
        lines = [f"{n}. {i['url']}  [{i.get('w')}x{i.get('h')}] {i.get('near') or i.get('alt') or ''}".rstrip() for n, i in enumerate(items, 1)]
        return mask(f"Pictures of {str(got.get('page') or b.page_url)[:90]} ({got.get('found', len(items))} on the page, {len(items)} shown):\n" + "\n".join(lines)
                    + "\nKeep the ones you need with show_images (the addresses as they are written here).")

    def scroll(until: str = "", to: str = "end", seconds: float = 20.0) -> Any:
        """Brings what a page loads as it is scrolled, and says what came."""
        if to not in ("end", "top"):
            return {"error": "to is end or top"}
        words, left, grew, out = " ".join(str(until).split()).lower(), max(1.0, min(float(seconds), 120.0)), 0, {}
        while left > 0:
            part = min(left, 10.0)
            out = json.loads(str(b.evaluate(SCROLL_JS.replace("%WANT%", json.dumps(words)).replace("%UP%", json.dumps(to == "top")).replace("%MS%", str(int(part * 1000)))) or "{}"))
            grew, left = grew + int(out.get("grew") or 0), left - part
            if out.get("whole") or out.get("found") or cancelled():
                break
        note = (f"{until!r} is on the page." if out.get("found") else "At the top." if to == "top" else "The page is whole now." if out.get("whole")
                else "It is still growing: call it again for more, or say with `until` what you look for.")
        return acted(b.snapshot(), note + (f" It grew {grew} time{'s' if grew != 1 else ''}." if grew else "") + "\n")

    if getattr(b, "evaluate", None) is not None:
        registry.register(tool_name("rows"), "Gives all the rows of the list or table the page is about, however long: it scrolls it, turns its pages, waits for what loads and tells every row once, numbered, with "
                          "its cells. For comparing, counting, finding: what is on the page at first is often only the start of the list.",
                          {"type": "object", "properties": {"contains": {"type": "string", "description": "tell only the rows with these words (all of them are still read and counted)"},
                                                            "until": {"type": "string", "description": "stop at the first row with these words and leave the page there, to act on that row"},
                                                            "like": {"type": "string", "description": "words of one of its rows, when the page has more lists than one"},
                                                            "seconds": {"type": "number", "description": "how long at most (default 60, up to 600)"}}}, EffectClass.PURE, guard(rows), untrusted=True)
        registry.register(tool_name("images"), "Lists the pictures the open page shows with the name of what each belongs to (the card of a lodging, a car, a place) and the address of each, "
                          "the large version when the page has one: the photos of a hotel in a results list or in its gallery, the picture of a car offer. Use it on the page you already have open, "
                          "then keep the ones you want with show_images.",
                          {"type": "object", "properties": {"contains": {"type": "string", "description": "only the pictures with these words in their name or caption, such as the hotel's name"},
                                                            "limit": {"type": "integer", "description": "how many at most (default 12, up to 40)"}}}, EffectClass.PURE, guard(images), untrusted=True)
        registry.register(tool_name("scroll"), "Scrolls the page and its lists to the end and waits for what loads, again and again until nothing more comes, then says what came: results, posts, messages, "
                          "reviews that a page brings only as it is scrolled. A page that is all there needs no scrolling to be read or clicked.",
                          {"type": "object", "properties": {"until": {"type": "string", "description": "stop when the page says these words (optional)"},
                                                            "to": {"type": "string", "enum": ["end", "top"], "description": "default end"},
                                                            "seconds": {"type": "number", "description": "how long at most (default 20, up to 120)"}}}, EffectClass.PURE, guard(scroll), untrusted=True)
    registry.register(tool_name("person"), "Calls the person to the browser for the one thing only they can do there: a check that asks whether you are a person, a confirmation on their phone or in their "
                      "bank's app, a passkey, a sign-in the vault has no entry for. The page comes to the front, they are told on the PC and on the phone, and you go on by yourself when it is done. "
                      "Not for what you can do: the vault gives passwords, cards and one-time codes.",
                      {"type": "object", "properties": {"what": {"type": "string", "description": "what they have to do, in their language and in a few words"},
                                                        "until": {"type": "string", "description": "words the page shows when it is done (optional: else when the check is gone or the page has changed address)"}},
                       "required": ["what"]}, EffectClass.PURE, guard(person_does), untrusted=True)
    if getattr(b, "evaluate", None) is not None:
        registry.register(tool_name("wait"), "Waits until the page says something (`contains`) or no longer says it (`gone`), or without words until it changes, then says what changed: for an upload, a check, a result that takes time.",
                          {"type": "object", "properties": {"contains": {"type": "string", "description": "the words to wait for, as the page writes them"},
                                                            "gone": {"type": "boolean", "description": "wait until these words are gone (default false)"},
                                                            "seconds": {"type": "number", "description": f"how long at most (default {WAIT_SECONDS:g}, up to {WAIT_MOST:g})"}}},
                          EffectClass.PURE, guard(wait_for), untrusted=True)
    registry.register(tool_name("fill"), "Fills several fields of the page in one call, whatever they are, and can press the button that follows: the quick way for every form. "
                      "The value is the text of a field, the choice of a list, true or false for a box or a radio button, a full path for a file field. {{vault:ENTRY.FIELD}} works as in "
                      f"{tool_name('type')}. Says what changed.",
                      {"type": "object", "properties": {"fields": {"type": "array", "description": "the fields in order", "items": {"type": "object", "properties": {
                          "ref": {"type": "integer", "description": "the number of the element"}, "value": {"type": "string", "description": "what to put in it"}}, "required": ["ref", "value"]}},
                                                        "then_click": {"type": "integer", "description": "the number of the button to press when all are filled (optional)"}}, "required": ["fields"]},
                      EffectClass.IRREVERSIBLE, guard(fill), untrusted=True, outward=True)
    registry.register(tool_name("type"), "Types text into one field of the page (several: browser_fill). Write {{vault:ENTRY.FIELD}} (or {{secret:NAME}}) for a value from the person's vault; "
                      "it is filled in only on a site its entry names, and you never see it.",
                      {"type": "object", "properties": {**ref_prop, "text": {"type": "string"}, "submit": {"type": "boolean", "description": "press Enter after"},
                                                        "clear": {"type": "boolean", "description": "replace what is in the field (default true)"}},
                       "required": ["ref", "text"]}, EffectClass.IRREVERSIBLE, guard(type_into), untrusted=True, outward=True)
    def sign_in(entry: str, submit: bool = False) -> Any:
        """Fills the sign-in fields of the page from a login in the vault: the user name in the field before the password, the password in
        the password field. Only on a site the entry names. A page that asks for the user name first shows just that field: it is filled and
        the password comes on the next page."""
        if secrets is None or getattr(secrets, "vault", None) is None:
            return {"error": "There is no vault to sign in from."}
        try:
            fields = secrets.vault.describe(str(entry))
        except Exception:
            return {"error": f"There is no vault entry '{entry}'."}
        if fields["kind"] != "login":
            return {"error": f"'{entry}' is not a login."}

        def places() -> tuple:
            items = numbered(b.snapshot())["items"]
            inputs = [i for i in items if i["tag"] == "input" and not i.get("disabled")]
            pw = next((i for i in inputs if i["type"] == "password"), None)
            texty = [i for i in inputs if i["type"] in ("text", "email", "tel", "")]
            hint = re.compile(r"user|mail|login|account|utente|accesso|identifiant|usuario|phone|telefono", re.I)
            pool = [i for i in texty if pw is None or i["ref"] < pw["ref"]]
            user = next((i for i in reversed(pool) if hint.search(i["name"])), None) or (pool[-1] if pool else None)
            return user, pw

        user, pw = places()
        if user is None and pw is None:
            return {"error": "No sign-in field was found on this page. Read the page and open the sign-in first."}
        out: Any = None
        if user is not None and "username" in fields["fields"]:
            out = put(user["ref"], "{{vault:%s.username}}" % entry)
            _, pw = places()
        if pw is not None and "password" in fields["fields"]:
            out = put(pw["ref"], "{{vault:%s.password}}" % entry, submit)
        elif submit and out is not None:
            out = b.press("Enter")
        return acted(out) if out is not None else {"error": f"'{entry}' has no user name or password to fill in."}

    registry.register(tool_name("sign_in"), "Signs in on the open page with a login from the person's vault: fills the user name and the password (never shown to you). "
                      f"Only on a site the entry names. If the page asks for a code, write {{{{vault:ENTRY.totp}}}} in the field with {tool_name('type')}.",
                      {"type": "object", "properties": {"entry": {"type": "string", "description": "the name of the login in the vault"},
                                                        "submit": {"type": "boolean", "description": "press Enter after the password"}}, "required": ["entry"]},
                      EffectClass.IRREVERSIBLE, guard(sign_in), untrusted=True, outward=True)
    def files_of(path: Any) -> List[str]:
        files = [p.strip() for p in str(path or "").split(";") if p.strip()]
        missing = [p for p in files if not Path(p).is_absolute() or not Path(p).is_file()]
        if not files or missing:
            raise BrowserError(f"give the full path of a file on this PC (several separated by ;): not found {', '.join(missing) or path}")
        return files

    if hasattr(b, "upload"):
        def upload(path: str, ref: Optional[int] = None) -> str:
            files = files_of(path)
            return acted(on(ref, lambda raw: b.upload(raw, files)) if ref is not None else b.upload(None, files))

        registry.register(tool_name("upload"), "Puts a file of this PC (a CV, a manuscript, a picture) in a file field of the page, without the file dialog: the number of the field "
                          "or of the button that would open the dialog; none for the one the page just asked for, or its first.",
                          {"type": "object", "properties": {"path": {"type": "string", "description": "the full path of the file; several separated by ;"},
                                                            **{k: {**v, "description": v["description"] + " (optional)"} for k, v in ref_prop.items()}},
                           "required": ["path"]}, EffectClass.IRREVERSIBLE, guard(upload), untrusted=True, outward=True)
    registry.register(tool_name("select"), "Chooses an option in a list of the page by its visible text or value, whatever the list is made of: one that opens when pressed is opened and the choice pressed.",
                      {"type": "object", "properties": shot_prop({**ref_prop, "value": {"type": "string"}}), "required": ["ref", "value"]}, EffectClass.IRREVERSIBLE,
                      with_shot(guard(lambda ref, value: acted(choose(ref, value)))), untrusted=True, outward=True)
    registry.register(tool_name("press"), "Presses a key: Enter, Tab, Escape, Backspace, the arrows or Space.",
                      {"type": "object", "properties": shot_prop({"key": {"type": "string", "enum": list(KEYS)}}), "required": ["key"]}, EffectClass.IRREVERSIBLE,
                      with_shot(guard(lambda key: acted(b.press(key)))), untrusted=True, outward=True)
    registry.register(tool_name("back"), "Goes back to the page before.", {"type": "object", "properties": shot_prop({})}, EffectClass.IRREVERSIBLE,
                      with_shot(guard(lambda: acted(b.back()))), untrusted=True)
    return b
