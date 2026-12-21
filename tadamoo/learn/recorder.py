"""The recorder of Learn a Skill: a process that runs in the person's own session while they work and writes what it sees into the recording's log (tadamoo/learn/events.py).

    python -m tadamoo.learn.recorder --dir <recording folder> [--lang it|en]

It watches, and changes nothing: the window that comes to the front (and, when it is a browser, the page it shows: the address and, for a click, the role and name of the element of the page) (with its program, whether that runs as administrator, whether it is a browser), every click with the element
under the mouse (name, role, identifier, the chain of parents), the keys typed, gathered into one text per field, and special keys and shortcuts one by one. The keys typed in a
password field are never kept: the event says a secret was typed in that field. A small red indicator stays above the other windows with the time, Pause, Variable and Stop; it takes
no focus when clicked. The same commands come by the hot keys (Ctrl+Alt+L stops, Ctrl+Alt+P pauses or resumes, Ctrl+Alt+V marks the value just typed as a variable) and by
`control.jsonl` in the folder. Where the hooks cannot be installed (an antivirus that guards the keyboard) it says so in status.json and ends. Windows only."""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import queue
import subprocess
import sys
import threading
import time
from ctypes import wintypes as w
from pathlib import Path
from typing import Any, Dict, Optional

from tadamoo.learn import events, keys, narration, web

BROWSERS = frozenset(("chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "vivaldi.exe", "iexplore.exe", "arc.exe"))
HOTKEY_STOP, HOTKEY_PAUSE, HOTKEY_VARIABLE = 1, 2, 3
PROBE_SCRIPT = Path(__file__).with_name("uia_probe.ps1")
TEXTS = {"it": {"rec": "Registrazione", "paused": "In pausa", "pause": "Pausa", "resume": "Riprendi", "variable": "Variabile", "stop": "Ferma"},
         "en": {"rec": "Recording", "paused": "Paused", "pause": "Pause", "resume": "Resume", "variable": "Variable", "stop": "Stop"}}


class Probe:
    """The UI Automation answerer: a PowerShell that stays running (uia_probe.ps1)."""

    def __init__(self) -> None:
        self._lines: "queue.Queue[str]" = queue.Queue()
        self._lock = threading.Lock()
        self._seq = 0
        self._proc: Optional[subprocess.Popen] = None
        self._start()

    def _start(self) -> None:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self._proc = subprocess.Popen(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(PROBE_SCRIPT)], stdin=subprocess.PIPE,
                                      stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace", creationflags=flags)
        threading.Thread(target=self._read, args=(self._proc,), daemon=True).start()

    def _read(self, proc: subprocess.Popen) -> None:
        for line in proc.stdout:                                       # type: ignore[union-attr]
            self._lines.put(line)

    def ask(self, line: str, timeout: float = 5.0) -> Optional[Dict[str, Any]]:
        """One question ("P x y" or "F"); the answer carries the number of the question, so one that comes late for an earlier question is not taken for this one."""
        with self._lock:
            if self._proc is None or self._proc.poll() is not None:
                self._start()
            self._seq += 1
            ident = str(self._seq)
            try:
                self._proc.stdin.write(f"{line} {ident}" + chr(10))     # type: ignore[union-attr]
                self._proc.stdin.flush()                                # type: ignore[union-attr]
                end = time.time() + timeout
                while time.time() < end:
                    answer = json.loads(self._lines.get(timeout=max(end - time.time(), 0.01)))
                    if isinstance(answer, dict) and str(answer.get("q")) == ident:
                        element = answer.get("e")
                        return element if isinstance(element, dict) else None
            except (queue.Empty, OSError, ValueError):
                return None
            return None

    def close(self) -> None:
        if self._proc and self._proc.poll() is None:
            try:
                self._proc.stdin.write("Q\n")                           # type: ignore[union-attr]
                self._proc.stdin.flush()                                # type: ignore[union-attr]
            except OSError:
                pass
            try:
                self._proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self._proc.kill()


class Field:
    """The element that had the focus when the first key of a text was typed, filled in by the worker (the texts are written after it, in order)."""

    value: Optional[Dict[str, Any]] = None
    app: str = ""


class Recorder:
    def __init__(self, folder: Path, lang: str = "it", resume: bool = False, mic: bool = True) -> None:
        from tadamoo.learn import winapi
        self.api = winapi
        self.dir, self.lang = folder, lang if lang in TEXTS else "en"
        started = None
        if resume:                                                       # the same recording, now as administrator: its clock goes on
            epoch = events.read_json(folder / "meta.json").get("started_epoch")
            started = time.monotonic() - (time.time() - float(epoch)) if epoch else None
        self.log = events.EventLog(folder / "events.jsonl", started)
        self.handing_over = False
        self.elevated = bool(winapi.is_elevated())
        self.own = os.getpid()
        self.paused = False
        self.stop_flag = threading.Event()
        self.notes: list = []
        self.jobs: "queue.Queue[Any]" = queue.Queue()
        self.buf = keys.TextBuffer()
        self.field: Optional[Field] = None
        self.last_fg = 0
        self.last_click: tuple = (0.0, 0, 0, "")
        self.seen_commands = 0
        self.blind_apps: set = set()
        self.page: Dict[str, str] = {}
        self.frames = len(list((folder / "frames").glob("*.png"))) if (folder / "frames").is_dir() else 0
        self.want_mic = mic
        self.mic_stream: Any = None
        self.mic_queue: "queue.Queue[Any]" = queue.Queue()
        self.mic_thread: Optional[threading.Thread] = None
        self.sentences = 0
        self.fg_browser = False
        self.last_poll = 0.0
        self.thread_id = 0
        self.ready = threading.Event()
        self.hook_error = ""
        self._keep: list = []
        self.probe = Probe()
        threading.Thread(target=self._worker, daemon=True).start()

    # ---- the worker: the lookups that take a moment are done here, in order
    def _worker(self) -> None:
        while True:
            job = self.jobs.get()
            if job is None:
                return
            try:
                job()
            except Exception as e:                                       # noqa: BLE001 (one lookup that fails must not end the recording)
                self.note(f"lookup failed: {type(e).__name__}")

    def note(self, text: str) -> None:
        if text not in self.notes:
            self.notes.append(text)

    # ---- what is written
    def _secret(self, element: Optional[Dict[str, Any]]) -> bool:
        """A field that hides what is typed in it, by what UI Automation says or by the style of the control itself."""
        return bool(element) and (bool(element.get("pw")) or self.api.is_password_edit(int(element.get("hwnd") or 0)))

    @staticmethod
    def _bare(element: Dict[str, Any]) -> Dict[str, Any]:
        """The element of a secret field without its name: some controls name themselves with what is typed in them."""
        return {**element, "pw": True, "n": ""}

    def _page(self, hwnd: int, t: float) -> Dict[str, str]:
        """In the worker: the page the browser window shows; a page event when it is not the one last seen."""
        shown = web.page(self.probe.ask(f"U {hwnd}", timeout=8.0))
        if shown and shown != self.page:
            self.page = shown
            self._emit("page", t=t, **shown)
        return self.page

    def _poll_page(self) -> None:
        """A browser in front: the address is looked at about once a second, so a page opened by typing its address or by a link is in the log even without a click."""
        if not (self.fg_browser and self.last_fg and not self.paused and not self.handing_over) or time.time() - self.last_poll < 1.0 or self.jobs.qsize() > 1:
            return
        self.last_poll = time.time()
        hwnd, t = self.last_fg, self.log.now()
        self.jobs.put(lambda: self._page(hwnd, t))

    # ---- the voice: sentences cut by the pauses, each a WAV file with its start and end on the recording's clock (narration.py); the server turns them into words afterwards
    def start_mic(self) -> None:
        if not self.want_mic:
            return
        try:
            import sounddevice as sd
            stream = sd.InputStream(samplerate=narration.RATE, channels=1, dtype="float32", blocksize=480, callback=self._mic_chunk)
            stream.start()
        except Exception:                                                # noqa: BLE001 (no library, no microphone, a device that is busy: the recording goes on without the voice)
            self.note("no_microphone")
            return
        self.mic_stream = stream
        self.start_mic_worker()

    def start_mic_worker(self) -> None:
        voice = self.dir / "voice"
        voice.mkdir(exist_ok=True)
        try:
            self.sentences = sum(1 for _ in open(voice / "utterances.jsonl", encoding="utf-8"))
        except OSError:
            self.sentences = 0
        self.mic_thread = threading.Thread(target=self._mic_worker, name="learn-mic", daemon=True)
        self.mic_thread.start()

    def _mic_chunk(self, indata: Any, frames: int, _time: Any, _status: Any) -> None:
        """The microphone's callback: only hands the samples over (with the time they began), the work is done in the worker."""
        if self.paused or self.handing_over:
            self.mic_queue.put(("reset", None, 0.0))
        else:
            self.mic_queue.put(("audio", indata[:, 0].copy(), self.log.now() - frames / narration.RATE))

    def _mic_worker(self) -> None:
        seg = narration.Segmenter()
        while True:
            what, chunk, t = self.mic_queue.get()
            if what == "stop":
                last = seg.flush()
                if last:
                    self._keep_sentence(*last)
                return
            if what == "reset":
                seg.reset()
                continue
            for sentence in seg.push(chunk, t):
                self._keep_sentence(*sentence)

    def _keep_sentence(self, start: float, end: float, audio: Any) -> None:
        self.sentences += 1
        name = f"voice/{self.sentences:04d}.wav"
        narration.write_wav(self.dir / name, audio)
        with open(self.dir / "voice" / "utterances.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"n": self.sentences, "t": round(start, 3), "end": round(end, 3), "file": name}) + chr(10))

    def stop_mic(self) -> None:
        if self.mic_stream is not None:
            try:
                self.mic_stream.stop()
                self.mic_stream.close()
            except Exception:                                            # noqa: BLE001
                pass
            self.mic_stream = None
        if self.mic_thread is not None:
            self.mic_queue.put(("stop", None, 0.0))
            self.mic_thread.join(timeout=5)
            self.mic_thread = None

    def _frame(self, element: Optional[Dict[str, Any]]) -> str:
        """A small picture of the element that was clicked, kept for the review (the person sees what was meant); "" when it cannot be taken."""
        rect = (element or {}).get("rect") or []
        if len(rect) != 4 or rect[2] <= 0 or rect[3] <= 0:
            return ""
        try:
            from PIL import ImageGrab
            x, y, width, height = rect
            pad = 6
            box = (x - pad, y - pad, x + min(width, 360) + pad, y + min(height, 140) + pad)
            self.frames += 1
            name = f"frames/{self.frames:04d}.png"
            (self.dir / "frames").mkdir(exist_ok=True)
            ImageGrab.grab(bbox=box, all_screens=True).save(self.dir / name, optimize=True)
            return name
        except Exception:                                                # noqa: BLE001 (no Pillow, a window that moved: the step simply has no picture)
            return ""

    def _emit(self, kind: str, **fields: Any) -> None:
        if not self.paused and not self.handing_over:
            self.log.add(kind, **fields)

    def _flush_text(self) -> None:
        if not self.buf:
            return
        text, t0 = self.buf.take()
        field = self.field or Field()
        self.field = None

        def write() -> None:
            f = field.value
            if self._secret(f):
                self._emit("text", t=t0, secret=True, field=self._bare(f))      # the keys are dropped here: a password is not kept
            else:
                if f is not None and field.app in BROWSERS:
                    f = {**f, "web": web.element(f)}
                self._emit("text", t=t0, value=text, field=f)
        self.jobs.put(write)

    def _window_event(self, hwnd: int) -> None:
        pid = self.api.pid_of(hwnd)
        if not hwnd or pid == self.own:
            return
        exe = os.path.basename(self.api.process_exe(pid)).lower()
        elevated = self.api.is_elevated(pid)
        self.fg_browser = exe in BROWSERS
        blind = bool(elevated) and not self.elevated
        if blind and exe not in self.blind_apps:
            self.blind_apps.add(exe)
            self.note("needs_elevation:" + exe)
        self._emit("window", app=exe, path=self.api.process_exe(pid), title=self.api.window_text(hwnd), cls=self.api.window_class(hwnd), pid=pid, hwnd=hwnd, elevated=bool(elevated), browser=exe in BROWSERS,
                   **({"blind": True} if blind else {}))
        if exe in BROWSERS:
            t = self.log.now()
            self.jobs.put(lambda: self._page(hwnd, t))

    # ---- the hooks (run in the hook thread)
    def _on_foreground(self, hwnd: int) -> None:
        if hwnd == self.last_fg:
            return
        self.last_fg = hwnd
        self._flush_text()
        self._window_event(hwnd)

    def _on_mouse(self, wparam: int, x: int, y: int) -> None:
        if wparam not in (self.api.WM_LBUTTONDOWN, self.api.WM_RBUTTONDOWN, self.api.WM_MBUTTONDOWN) or self.paused:
            return
        top = self.api.root_window_at(x, y)
        if top and self.api.pid_of(top) == self.own:
            return                                                       # the indicator
        t = self.log.now()
        button = {self.api.WM_LBUTTONDOWN: "left", self.api.WM_RBUTTONDOWN: "right", self.api.WM_MBUTTONDOWN: "middle"}[wparam]
        lt, lx, ly, lb = self.last_click
        n = 2 if (t - lt < 0.5 and abs(x - lx) < 6 and abs(y - ly) < 6 and lb == button) else 1
        self.last_click = (t, x, y, button)
        self._flush_text()
        title, pid = (self.api.window_text(top), self.api.pid_of(top)) if top else ("", 0)
        exe = os.path.basename(self.api.process_exe(pid)).lower() if pid else ""

        def write() -> None:
            if exe in BROWSERS and top:
                self._page(top, t)
            element = self.probe.ask(f"P {x} {y}")
            if element is not None:
                element["win"] = element.get("win") or title
                element["app"] = exe
                if exe in BROWSERS:
                    element["web"] = web.element(element)
                if self._secret(element):
                    element = self._bare(element)
                    element.pop("web", None)
            frame = self._frame(element) if element is not None and not self.paused else ""
            self._emit("click", t=t, button=button, x=x, y=y, count=n, element=element, **({"frame": frame} if frame else {}), **({"browser": True} if exe in BROWSERS else {}))
        self.jobs.put(write)

    def _on_key(self, vk: int, scan: int, injected: bool) -> None:
        if self.paused:
            return
        fg = self.api.foreground()
        if fg and self.api.pid_of(fg) == self.own:
            return
        if fg and fg != self.last_fg:
            self._on_foreground(fg)                                      # a window that came forward without its event (the first one of the recording)
        shift, ctrl, alt, win, caps = self.api.modifiers()
        char = chr(scan) if vk == 0xE7 else self.api.char_for(vk, scan, shift, ctrl, alt, caps)       # 0xE7: a character sent as such by another program (its code is in the scan code)
        if char and ctrl and alt and char.isprintable():                 # Alt Gr: a character, not a shortcut
            ctrl = alt = False
        kind, value = keys.classify(vk, ctrl, alt, shift, win, char)
        t = self.log.now()
        if kind == "ignore":
            return
        if kind == "char":
            if not self.buf:
                self.field = Field()
                f = self.field
                f.app = os.path.basename(self.api.process_exe(self.api.pid_of(fg))).lower() if fg else ""
                self.jobs.put(lambda: setattr(f, "value", self.probe.ask("F")))
            self.buf.feed(value, t)
        elif kind == "backspace":
            if not self.buf.backspace():
                self._emit("key", t=t, key="backspace")
        else:
            self._flush_text()
            self._emit("key", t=t, key=value)

    def _hook_thread(self) -> None:
        api = self.api
        self.thread_id = api.current_thread()

        @api.HOOKPROC
        def keyboard(code, wparam, lparam):
            if code >= 0 and wparam in (api.WM_KEYDOWN, api.WM_SYSKEYDOWN):
                k = ctypes.cast(lparam, ctypes.POINTER(api.KBDLLHOOKSTRUCT)).contents
                try:
                    self._on_key(k.vkCode, k.scanCode, bool(k.flags & api.LLKHF_INJECTED))
                except Exception as e:                                    # noqa: BLE001 (the hook must always pass the key on)
                    self.note(f"key: {type(e).__name__}")
            return api.user32.CallNextHookEx(None, code, wparam, lparam)

        @api.HOOKPROC
        def mouse(code, wparam, lparam):
            if code >= 0:
                m = ctypes.cast(lparam, ctypes.POINTER(api.MSLLHOOKSTRUCT)).contents
                try:
                    self._on_mouse(wparam, m.pt.x, m.pt.y)
                except Exception as e:                                    # noqa: BLE001
                    self.note(f"mouse: {type(e).__name__}")
            return api.user32.CallNextHookEx(None, code, wparam, lparam)

        @api.WINEVENTPROC
        def foreground(hook, event, hwnd, id_object, id_child, thread, time_ms):
            try:
                self._on_foreground(int(hwnd or 0))
            except Exception as e:                                        # noqa: BLE001
                self.note(f"window: {type(e).__name__}")

        self._keep = [keyboard, mouse, foreground]
        h_kb = api.user32.SetWindowsHookExW(api.WH_KEYBOARD_LL, keyboard, None, 0)
        h_ms = api.user32.SetWindowsHookExW(api.WH_MOUSE_LL, mouse, None, 0)
        h_ev = api.user32.SetWinEventHook(api.EVENT_SYSTEM_FOREGROUND, api.EVENT_SYSTEM_FOREGROUND, None, foreground, 0, 0, api.WINEVENT_OUTOFCONTEXT)
        if not (h_kb and h_ms and h_ev):
            self.hook_error = "hook_failed"
            self.ready.set()
            return
        mods = api.MOD_CONTROL | api.MOD_ALT | api.MOD_NOREPEAT
        for ident, vk in ((HOTKEY_STOP, ord("L")), (HOTKEY_PAUSE, ord("P")), (HOTKEY_VARIABLE, ord("V"))):
            if not api.user32.RegisterHotKey(None, ident, mods, vk):
                self.note("hotkey_taken:" + chr(vk))
        self._on_foreground(api.foreground())
        self.ready.set()
        msg = w.MSG()
        while api.user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == api.WM_HOTKEY:
                {HOTKEY_STOP: self.stop, HOTKEY_PAUSE: self.toggle_pause, HOTKEY_VARIABLE: self.mark_variable}.get(msg.wParam, lambda: None)()
        for ident in (HOTKEY_STOP, HOTKEY_PAUSE, HOTKEY_VARIABLE):
            api.user32.UnregisterHotKey(None, ident)
        api.user32.UnhookWindowsHookEx(h_kb)
        api.user32.UnhookWindowsHookEx(h_ms)
        api.user32.UnhookWinEvent(h_ev)

    # ---- the commands
    def stop(self) -> None:
        self.stop_flag.set()

    def toggle_pause(self) -> None:
        if self.paused:
            self.paused = False
            self.log.add("mark", name="gap", note="resume")
        else:
            self._flush_text()
            self.jobs.put(lambda: None)
            self.paused = True

    def mark_variable(self, name: str = "") -> None:
        self._flush_text()
        self._emit("mark", name="variable", **({"label": name} if name else {}))

    def handle(self, command: Dict[str, Any]) -> None:
        cmd = command.get("cmd")
        if cmd == "stop":
            self.stop()
        elif cmd == "pause" and not self.paused or cmd == "resume" and self.paused:
            self.toggle_pause()
        elif cmd == "elevate":
            self.elevate()
        elif cmd == "mark":
            self._flush_text()
            self._emit("mark", name=str(command.get("name") or "variable"), **({"label": command["label"]} if command.get("label") else {}))
        elif cmd == "narration":
            self.log.add("narration", t=float(command.get("start", self.log.now())), end=command.get("end"), text=str(command.get("text") or ""), keywords=command.get("keywords") or [])

    def elevate(self) -> None:
        """Starts the same recording again as administrator (Windows asks the person); once that one is up this one lets go. Declined: this one goes on."""
        if self.elevated or self.handing_over:
            return
        self._flush_text()
        self.jobs.put(lambda: None)
        time.sleep(0.3)                                                  # what is waiting for a lookup is written before the other one takes over
        args = f'-m tadamoo.learn.recorder --dir "{self.dir}" --lang {self.lang} --resume' + ("" if self.want_mic else " --no-mic")
        if self.api.run_elevated(sys.executable, args, str(Path(__file__).resolve().parents[2])):
            self.handing_over = True
        else:
            self.note("elevation_declined")

    def poll_control(self) -> None:
        self._poll_page()
        commands, self.seen_commands = events.commands(self.dir / "control.jsonl", self.seen_commands)
        for command in commands:
            self.handle(command)

    def status(self, state: str) -> Dict[str, Any]:
        return {"state": state, "seconds": int(self.log.now()), "events": self.log.count, "paused": self.paused, "mic": self.mic_stream is not None, "sentences": self.sentences, "notes": list(self.notes), "pid": self.own, "elevated": self.elevated}

    # ---- the end
    def finish(self) -> None:
        self.stop_mic()
        self._flush_text()
        self.jobs.put(None)
        time.sleep(0.2)
        deadline = time.time() + 5
        while not self.jobs.empty() and time.time() < deadline:
            time.sleep(0.05)
        self.log.add("end")
        self.log.close()
        if self.thread_id:
            self.api.user32.PostThreadMessageW(self.thread_id, self.api.WM_QUIT, 0, 0)
        self.probe.close()


def run(folder: Path, lang: str = "it", resume: bool = False, mic: bool = True) -> int:
    from tadamoo.learn import winapi
    dpi = winapi.dpi_aware()
    rec = Recorder(folder, lang, resume, mic)
    hooks = threading.Thread(target=rec._hook_thread, name="learn-hooks", daemon=True)
    hooks.start()
    rec.ready.wait(10)
    if rec.hook_error or not rec.ready.is_set():
        events.write_json(folder / "status.json", rec.status("failed") | {"notes": ["hook_failed"]})
        rec.log.close()
        rec.probe.close()
        return 3
    status_file = folder / "status.json"
    rec.start_mic()
    events.write_json(status_file, rec.status("recording"))
    import tkinter as tk
    texts = TEXTS[rec.lang]
    root = tk.Tk()
    root.tk.call("tk", "scaling", dpi / 72.0)                            # the indicator is as big as the person's text size makes it
    root.title("TaDaMoo")
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    root.configure(bg="#1b1b1f")
    root.geometry("+%d+10" % max(root.winfo_screenwidth() - int(440 * dpi / 96), 0))
    dot = tk.Canvas(root, width=16, height=16, bg="#1b1b1f", highlightthickness=0)
    circle = dot.create_oval(2, 2, 14, 14, fill="#e5322d", outline="")
    clock = tk.Label(root, text=texts["rec"] + " 00:00", fg="#ffffff", bg="#1b1b1f", font=("Segoe UI", 10))

    def button(text, command):
        return tk.Button(root, text=text, command=command, bg="#2b2b31", fg="#ffffff", relief="flat", font=("Segoe UI", 9), padx=8, pady=2, activebackground="#3a3a42", activeforeground="#ffffff")
    pause_btn = button(texts["pause"], rec.toggle_pause)
    for widget in (dot, clock, pause_btn, button(texts["variable"], rec.mark_variable), button(texts["stop"], rec.stop)):
        widget.pack(side="left", padx=(8, 2), pady=6)
    root.update_idletasks()
    rec.api.no_activate(rec.api.user32.GetParent(root.winfo_id()) or root.winfo_id())
    tick_count = [0]

    def tick() -> None:
        tick_count[0] += 1
        rec.poll_control()
        seconds = int(rec.log.now())
        clock.config(text=f"{texts['paused'] if rec.paused else texts['rec']} {seconds // 60:02d}:{seconds % 60:02d}")
        dot.itemconfig(circle, fill="#e5322d" if (tick_count[0] % 2 == 0 and not rec.paused) else ("#777777" if rec.paused else "#7a1d1b"))
        pause_btn.config(text=texts["resume"] if rec.paused else texts["pause"])
        if rec.handing_over:
            other = events.read_json(status_file)
            if other.get("pid") not in (None, rec.own):                   # the recorder started as administrator has written its own status
                if other.get("state") == "recording":
                    rec.handed = True
                    root.destroy()
                    return
                rec.handing_over = False                                 # it did not come up: this one goes on
                rec.note("elevation_failed")
        events.write_json(status_file, rec.status("paused" if rec.paused else "recording"))
        if rec.stop_flag.is_set():
            root.destroy()
        else:
            root.after(500, tick)
    root.after(500, tick)
    root.mainloop()
    if getattr(rec, "handed", False):                                    # the other recorder has the log now: this one only lets go
        rec.stop_mic()
        rec.log.close()
        rec.probe.close()
        rec.api.user32.PostThreadMessageW(rec.thread_id, rec.api.WM_QUIT, 0, 0)
        return 0
    rec.finish()
    events.write_json(status_file, rec.status("stopped"))
    return 0


def main(argv: Optional[list] = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m tadamoo.learn.recorder")
    ap.add_argument("--dir", required=True)
    ap.add_argument("--lang", default="it")
    ap.add_argument("--no-mic", action="store_true", help="do not record the voice")
    ap.add_argument("--resume", action="store_true", help="go on with a recording another recorder began (started again as administrator)")
    args = ap.parse_args(argv)
    if os.name != "nt":
        print("the recorder is for Windows for now")
        return 2
    return run(Path(args.dir), args.lang, args.resume, not args.no_mic)


if __name__ == "__main__":
    sys.exit(main())
