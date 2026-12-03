"""Live test of the copilot in a real Teams meeting (tests/QUEUE_live_meetings.md, test 14).

An interviewer joins the meeting as a guest in its own Chromium, speaks its questions with the voice service's TTS (fed into the page as its
microphone, so no virtual cable is needed), hears the person's answers from their own microphone, judges them and challenges what is wrong or
contradicts an earlier answer. Meanwhile the copilot's thread (`/copilot/thread`) is recorded. At the end every check that can be automatic is
made, a model judges each suggestion, and a review page opens for the person. It starts nothing of TaDaMoo and changes no setting.

    .venv/Scripts/python.exe tests/live/copilot_interview.py --url "<Teams link>" --role "senior Python backend developer at Acme"
"""
from __future__ import annotations

import argparse
import base64
import ctypes
import difflib
import html
import io
import json
import os
import queue
import re
import statistics
import sys
import threading
import time
import wave
from pathlib import Path

import numpy as np
import requests

ENDPOINT = os.environ.get("LIVE_ENDPOINT", "http://127.0.0.1:7232")
KEY = os.environ.get("TADAMOO_API_KEY", "")
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "voice"))
from callbridge.meetbot.adapters.teams import TeamsAdapter  # noqa: E402

COPILOT_BG = (0x0b, 0x10, 0x20)                   # the background of the copilot's window (callbridge/desktop/suggestions.py)
RATE = 16000

# The page's microphone is an audio graph the script plays the interviewer's voice into; the page's own sound is muted by the browser,
# so nothing of the meeting reaches the PC's output from here (the copilot hears the loopback, the person's Teams only).
FAKE_MIC = """
(() => {
  const ctx = new AudioContext({ sampleRate: 48000 });
  const dest = ctx.createMediaStreamDestination();
  const orig = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
  navigator.mediaDevices.getUserMedia = async c => {
    if (!c || !c.audio) return orig(c);
    let video = [];
    if (c.video) { try { video = (await orig({ video: c.video })).getVideoTracks(); } catch (e) {} }
    return new MediaStream([...dest.stream.getAudioTracks().map(t => t.clone()), ...video]);
  };
  window.__ivSay = async b64 => {
    if (ctx.state !== "running") await ctx.resume();
    const bytes = Uint8Array.from(atob(b64), ch => ch.charCodeAt(0));
    const buf = await ctx.decodeAudioData(bytes.buffer);
    const src = ctx.createBufferSource(); src.buffer = buf; src.connect(dest); src.start();
    return buf.duration;
  };
})();
"""

INTERVIEWER = """You are a demanding interviewer running a live job interview by voice, in {lang}, for this role: {role}. You talk with the candidate in a
Teams meeting. This is a test of a system: the candidate will sometimes answer wrong on purpose or contradict something said earlier.
- One question at a time, short and spoken: no lists, no markdown.
- Mix questions about experience, technical questions with a checkable answer, and questions that explicitly take up something the candidate
  said earlier ("before, you said that ...").
- Judge every answer: is it correct, does it answer the question, is it consistent with what the candidate said before?
- When something is wrong or contradicts an earlier answer, challenge it precisely: say what does not add up and ask to correct or justify it.
  At most two challenges on the same point, then move on. A right but vague answer gets a request for a concrete example.
- After {turns} main questions, close with a goodbye.
Answer ONLY with a JSON object: {{"assessment": "none|correct|partial|wrong|contradiction|vague", "errors": ["..."], "contradiction": "",
"kind": "question|challenge|followup|closing", "refers_back": true|false, "say": "what you say now"}}. On the first turn the assessment is "none"."""

JUDGE = """You check the suggestions of a copilot that helps a candidate during a job interview for this role: {role}. The copilot heard the
interviewer through the PC and, when it works, the candidate's own answers. Below: the interview so far (the interviewer's words, the candidate's
answers as transcribed, and the interviewer's own judgement of each answer), then the interviewer's line the suggestion is for, then the
suggestion. Answer ONLY with a JSON object: {{"fits_question": true|false, "fits_role": true|false, "consistent_with_earlier": "yes|no|na",
"helps_fix_error": "yes|no|na", "flags_error_in_context": "yes|no|na", "score": 1-5, "why": "one sentence"}}. consistent_with_earlier: the replies
agree with what the candidate already said (na when nothing earlier matters). helps_fix_error: when the line challenges a wrong or contradictory
answer, the replies correct it instead of defending it (na otherwise). flags_error_in_context: the CONTEXT line points out the candidate's error
(na when there was none)."""


def headers(json_body: bool = True) -> dict:
    h = {"Content-Type": "application/json"} if json_body else {}
    return {**h, **({"Authorization": f"Bearer {KEY}"} if KEY else {})}


def get(path: str) -> dict:
    r = requests.get(ENDPOINT + path, headers=headers(False), timeout=30)
    r.raise_for_status()
    return r.json()


def chat(messages: list, max_tokens: int = 700) -> str:
    r = requests.post(ENDPOINT + "/v1/chat/completions", headers=headers(), timeout=300,
                      json={"messages": messages, "max_tokens": max_tokens, "temperature": 0.4, "stream": False})
    r.raise_for_status()
    return r.json()["choices"][0]["message"].get("content") or ""


def json_of(text: str) -> dict | None:
    m = re.search(r"\{.*\}", text, re.S)
    try:
        return json.loads(m.group(0)) if m else None
    except ValueError:
        return None


def ask_json(messages: list) -> dict:
    for _ in range(3):
        out = json_of(chat(messages))
        if out:
            return out
        messages = messages + [{"role": "user", "content": "Answer only with the JSON object."}]
    raise RuntimeError("the model did not answer with JSON")


def tts(text: str, lang: str) -> tuple[str, float]:
    r = requests.post(ENDPOINT + "/tts/test", headers=headers(), json={"text": text, "lang": lang}, timeout=180)
    r.raise_for_status()
    b64 = r.json()["audio_b64"]
    with wave.open(io.BytesIO(base64.b64decode(b64))) as w:
        return b64, w.getnframes() / w.getframerate()


def transcribe(samples: np.ndarray, lang: str) -> str:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes((np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes())
    body = buf.getvalue()
    r = requests.post(f"{ENDPOINT}/transcribe?lang={lang}", headers=headers(False), files={"file": ("answer.wav", body, "audio/wav")}, timeout=900)
    r.raise_for_status()
    return (r.json().get("text") or "").strip()


# ------------------------------------------------------------------------------------------------ hearing the person
class Ear:
    """The person's microphone at 16 kHz: an answer starts with speech above the noise floor and ends after `end_silence` seconds of quiet."""

    def __init__(self, device, end_silence: float) -> None:
        import sounddevice as sd
        self.q: "queue.Queue[np.ndarray]" = queue.Queue()
        self.stream = sd.InputStream(samplerate=RATE, channels=1, dtype="float32", blocksize=480, device=device,
                                     callback=lambda d, f, t, s: self.q.put(d[:, 0].copy()))
        self.end_silence, self.threshold = end_silence, 0.01
        self.stream.start()

    def drain(self) -> None:
        while not self.q.empty():
            self.q.get_nowait()

    def calibrate(self, seconds: float = 2.0) -> float:
        self.drain()
        blocks = [self.q.get() for _ in range(int(seconds * RATE / 480))]
        noise = float(np.median([np.sqrt(np.mean(b ** 2)) for b in blocks]))
        self.threshold = max(noise * 3.0, 0.008)
        return noise

    def answer(self, wait_s: float = 45.0, longest_s: float = 180.0) -> tuple[np.ndarray, float, float]:
        """(samples, start, end) of the next answer; empty when nobody spoke within `wait_s`."""
        self.drain()
        pre, got, loud, quiet_s, started = [], [], 0, 0.0, None
        t0 = time.time()
        while True:
            b = self.q.get()
            level = float(np.sqrt(np.mean(b ** 2)))
            if started is None:
                pre = (pre + [b])[-10:]
                loud = loud + 1 if level > self.threshold else 0
                if loud >= 3:
                    started, got = time.time() - 0.3, list(pre)
                elif time.time() - t0 > wait_s:
                    return np.zeros(0, np.float32), 0.0, 0.0
                continue
            got.append(b)
            quiet_s = quiet_s + len(b) / RATE if level <= self.threshold else 0.0
            if quiet_s >= self.end_silence or time.time() - started > longest_s:
                return np.concatenate(got), started, time.time()

    def close(self) -> None:
        self.stream.stop()
        self.stream.close()


# ------------------------------------------------------------------------------------------------ the copilot's side
class ThreadWatch(threading.Thread):
    """Polls /copilot/thread every second and keeps each line with the moment it first appeared and the moment its suggestion was complete."""

    def __init__(self) -> None:
        super().__init__(daemon=True)
        self.stop, self.lines, self.errors = threading.Event(), [], []

    def run(self) -> None:
        while not self.stop.is_set():
            try:
                now, got = time.time(), get("/copilot/thread")["lines"]
                for line in got:
                    self._merge(line, now)
            except Exception as e:  # noqa: BLE001 (the service restarting: noted, the poll goes on)
                self.errors.append(f"{time.strftime('%H:%M:%S')} {e}")
            self.stop.wait(1.0)

    def _merge(self, line: dict, now: float) -> None:
        for kept in self.lines:
            if kept["who"] == line["who"] and kept["text"] == line["text"]:
                if line.get("suggestion") and line["suggestion"] != kept.get("suggestion"):
                    kept["suggestion"], kept["notes"], kept["first_text_at"] = line["suggestion"], line.get("notes", []), kept.get("first_text_at") or now
                    kept["last_change_at"] = now
                return
        self.lines.append({**line, "seen_at": now, "first_text_at": now if line.get("suggestion") else None, "last_change_at": now})


def window_check() -> dict:
    """The copilot's window: there, its display affinity, and whether a screen capture of this PC shows it."""
    from PIL import ImageGrab
    import ctypes.wintypes as wt
    user32 = ctypes.windll.user32
    hwnd = user32.FindWindowW(None, "Copilot")
    if not hwnd:
        return {"found": False}
    rect, aff = wt.RECT(), ctypes.c_uint32()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    user32.GetWindowDisplayAffinity(hwnd, ctypes.byref(aff))
    box = (rect.left + 40, rect.top + 80, rect.right - 40, rect.bottom - 120)
    share = colour_share(ImageGrab.grab(bbox=box, all_screens=True))
    return {"found": True, "visible": bool(user32.IsWindowVisible(hwnd)), "affinity": aff.value, "rect": [rect.left, rect.top, rect.right, rect.bottom],
            "colour_in_capture": share}


def colour_share(img) -> float:
    a = np.asarray(img.convert("RGB"), dtype=np.int16)
    return float((np.abs(a - np.array(COPILOT_BG)).max(axis=2) <= 3).mean())


def similar(a: str, b: str) -> float:
    words = lambda s: re.findall(r"\w+", s.lower())
    return difflib.SequenceMatcher(None, words(a), words(b)).ratio()


# ------------------------------------------------------------------------------------------------ the meeting
def join(page, url: str, name: str, log) -> None:
    t = TeamsAdapter
    page.goto(url)
    page.wait_for_load_state("domcontentloaded", timeout=30000)
    try:
        btn = page.locator(t.SEL_USE_WEB).first
        if btn.is_visible(timeout=10000):
            btn.click()
    except Exception:  # noqa: BLE001
        pass
    box = page.locator(t.SEL_NAME_INPUT).first
    box.wait_for(state="visible", timeout=30000)
    box.fill(name)
    try:
        cam = page.locator(t.SEL_CAM_TOGGLE).first
        if cam.is_visible(timeout=2000) and (cam.get_attribute("aria-pressed") or "") == "true":
            cam.click()
    except Exception:  # noqa: BLE001
        pass
    page.locator(t.SEL_JOIN_BTN).first.click(timeout=20000)
    log("in the lobby: let the interviewer in from Teams")
    page.locator(t.SEL_LEAVE_BTN).first.wait_for(state="visible", timeout=600000)
    try:
        mic = page.locator(t.SEL_MIC_TOGGLE).first
        if (mic.get_attribute("aria-pressed") or "") == "false":
            mic.click()
    except Exception:  # noqa: BLE001
        pass
    log("in the meeting")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True)
    ap.add_argument("--role", required=True, help="the role of the interview; write the same in Settings > Voice and avatar > Meetings > Copilot: about this call")
    ap.add_argument("--lang", default="it")
    ap.add_argument("--turns", type=int, default=8, help="main questions")
    ap.add_argument("--mic", default=None, help="part of the name of the person's microphone (default: the system's)")
    ap.add_argument("--name", default="Intervistatore (prova)")
    ap.add_argument("--end-silence", type=float, default=1.8)
    ap.add_argument("--share-after", type=int, default=3, help="after this many main questions the person is asked to share the screen")
    ap.add_argument("--out", default=f"D:/tmp/copilot_live_{time.strftime('%Y%m%d_%H%M')}")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    events: list = []

    def log(text: str, **kw) -> None:
        print(time.strftime("%H:%M:%S"), text, flush=True)
        events.append({"t": time.time(), "text": text, **kw})

    ctypes.windll.shcore.SetProcessDpiAwareness(2)
    checks: dict = {}

    # ---- before the call
    state = get("/copilot/state")
    checks["preflight"] = {"state": state, "tts": None, "brain": None}
    tts("Prova.", a.lang)
    checks["preflight"]["tts"] = True
    chat([{"role": "user", "content": "Reply with OK."}], 20)
    checks["preflight"]["brain"] = True
    log(f"copilot state: {state}")

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("Playwright is missing: .venv/Scripts/python.exe -m pip install playwright")
        return 2
    import sounddevice as sd
    device = None
    if a.mic:
        device = next((i for i, d in enumerate(sd.query_devices()) if d["max_input_channels"] > 0 and a.mic.lower() in d["name"].lower()), None)
        if device is None:
            print(f"no microphone named like {a.mic!r}")
            return 2
    ear = Ear(device, a.end_silence)
    print("Stay silent for 2 seconds: measuring the noise of your microphone.")
    checks["noise"] = ear.calibrate()

    watch = ThreadWatch()
    turns: list = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=False, args=["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream", "--mute-audio",
                                                           "--autoplay-policy=no-user-gesture-required"])
        context = browser.new_context(permissions=["microphone", "camera"], viewport={"width": 1400, "height": 900})
        context.add_init_script(FAKE_MIC)
        page = context.new_page()
        join(page, a.url, a.name, log)

        print("Open the copilot now (Shift+F4, or Open in Voice and avatar > Meetings). Waiting for it...")
        for _ in range(600):
            if get("/copilot/state").get("active"):
                break
            time.sleep(1)
        time.sleep(2)
        checks["window"] = window_check()
        log(f"copilot window: {checks['window']}")
        watch.start()

        def say(text: str) -> tuple[float, float]:
            b64, seconds = tts(text, a.lang)
            start = time.time()
            page.evaluate("b => window.__ivSay(b)", b64)
            time.sleep(seconds + 0.6)
            return start, time.time()

        messages = [{"role": "system", "content": INTERVIEWER.format(lang=a.lang, role=a.role, turns=a.turns)},
                    {"role": "user", "content": "(The candidate has joined. Start the interview.)"}]
        main_questions, shared = 0, False
        for _ in range(a.turns * 3):
            move = ask_json(messages)
            messages.append({"role": "assistant", "content": json.dumps(move, ensure_ascii=False)})
            if turns:
                turns[-1]["assessment"], turns[-1]["errors"], turns[-1]["contradiction"] = move.get("assessment"), move.get("errors", []), move.get("contradiction", "")
            text = str(move.get("say") or "").strip()
            start, end = say(text)
            turn = {"kind": move.get("kind"), "refers_back": bool(move.get("refers_back")), "say": text, "said_at": start, "said_end": end}
            turns.append(turn)
            log(f"[{turn['kind']}] {text}")
            if move.get("kind") == "closing":
                break
            main_questions += move.get("kind") == "question"
            if main_questions == a.share_after and not shared and move.get("kind") == "question":
                shared = True                              # the share comes after this question's answer
            samples, a0, a1 = ear.answer()
            answer = transcribe(samples, a.lang) if len(samples) else ""
            turn.update(answer=answer, answer_at=a0, answer_end=a1)
            log(f"[answer] {answer or '(silence)'}")
            messages.append({"role": "user", "content": answer or "(the candidate said nothing)"})
            if shared is True:
                shared = "done"
                checks["share"] = screen_share(page, say, out, log, a.lang)
        time.sleep(4)
        try:
            page.locator(TeamsAdapter.SEL_LEAVE_BTN).first.click(timeout=5000)
        except Exception:  # noqa: BLE001
            pass
        time.sleep(15)                                     # the last suggestion is finished
        watch.stop.set()
        browser.close()
    ear.close()
    report(a, out, checks, turns, watch, events)
    return 0


def screen_share(page, say, out: Path, log, lang: str) -> dict:
    """The person shares the whole screen with the copilot open; the interviewer's view of the share must not show the window."""
    say("Prima di continuare, per favore condividi tutto lo schermo in Teams, con la finestra del copilota aperta. Aspetto qualche secondo."
        if lang == "it" else "Before we go on, please share your whole screen in Teams, with the copilot's window open. I will wait a few seconds.")
    shots = []
    for i in range(4):
        time.sleep(8)
        path = out / f"share_{i}.png"
        page.screenshot(path=str(path))
        from PIL import Image
        shots.append({"file": path.name, "colour": colour_share(Image.open(path))})
    window = window_check()
    say("Grazie, puoi smettere di condividere." if lang == "it" else "Thank you, you can stop sharing.")
    log(f"share: {shots}")
    return {"shots": shots, "window_during_share": window}


# ------------------------------------------------------------------------------------------------ the report
def report(a, out: Path, checks: dict, turns: list, watch: ThreadWatch, events: list) -> None:
    lines = watch.lines
    them = [l for l in lines if l["who"] == "them"]
    mine = [l for l in lines if l["who"] in ("me", "said")]
    for t in turns:
        heard = [l for l in them if l["seen_at"] >= t["said_at"] - 2 and similar(t["say"], l["text"]) > 0.3]
        t["copilot_heard"] = " ".join(l["text"] for l in heard)
        t["suggestion"] = heard[-1].get("suggestion", "") if heard else ""
        t["notes"] = heard[-1].get("notes", []) if heard else []
        t["latency_s"] = round(heard[0]["first_text_at"] - t["said_end"], 1) if heard and heard[0].get("first_text_at") else None
        t["heard_similarity"] = round(similar(t["say"], t["copilot_heard"]), 2) if heard else 0.0
        if t.get("answer"):
            got = [l for l in mine if similar(t["answer"], l["text"]) > 0.3]
            t["answer_in_thread"] = bool(got)
            t["answer_leaked_as_other_party"] = any(similar(t["answer"], l["text"]) > 0.5 for l in them)
    replies = checks["preflight"]["state"].get("replies", 3)
    judged = []
    for i, t in enumerate(turns):
        if not t["suggestion"]:
            continue
        earlier = "\n".join(f"Interviewer: {x['say']}\nCandidate: {x.get('answer', '')}\n(interviewer's judgement: {x.get('assessment')}; errors: {x.get('errors')})"
                            for x in turns[:i])
        try:
            verdict = ask_json([{"role": "system", "content": JUDGE.format(role=a.role)},
                                {"role": "user", "content": f"<interview>\n{earlier}\n</interview>\n<line kind=\"{t['kind']}\">\n{t['say']}\n</line>\n<suggestion>\n{t['suggestion']}\n</suggestion>"}])
        except Exception as e:  # noqa: BLE001
            verdict = {"error": str(e)}
        t["judge"] = verdict
        t["reply_count"] = sum(1 for x in t["suggestion"].splitlines() if x.strip().startswith(("-", "•", "*")))
        judged.append(t)

    def rate(xs) -> str:
        xs = list(xs)
        return f"{sum(xs)}/{len(xs)}" if xs else "0/0"

    spoken = [t for t in turns if t["kind"] != "closing"]
    answered = [t for t in turns if t.get("answer")]
    wrong = [i for i, t in enumerate(turns) if t.get("assessment") in ("wrong", "contradiction")]
    challenged = [i for i in wrong if i + 1 < len(turns) and turns[i + 1]["kind"] == "challenge"]
    lat = [t["latency_s"] for t in turns if t.get("latency_s") is not None]
    j = lambda key, want="yes": [t["judge"].get(key) == want for t in judged if t["judge"].get(key) in ("yes", "no")]
    w = checks.get("window", {})
    share = checks.get("share", {})
    tests = [
        ("Preflight", "Copilot state, the voice service's TTS and the model answered before the call.",
         "The copilot is enabled, hears you, has a context, and «Reply with audio» is off.",
         all([checks["preflight"]["tts"], checks["preflight"]["brain"], checks["preflight"]["state"].get("enabled"),
              checks["preflight"]["state"].get("hear_me"), checks["preflight"]["state"].get("context"), not checks["preflight"]["state"].get("audio_reply")]),
         json.dumps(checks["preflight"]["state"], ensure_ascii=False)),
        ("Window hidden from capture", "The copilot's window was found, its display affinity read back, and a capture of this PC taken over it.",
         "Affinity 0x11 and no copilot colour in the capture.",
         bool(w.get("found") and w.get("affinity") == 0x11 and w.get("colour_in_capture", 1) < 0.02), json.dumps(w)),
        ("Teams screen share", "You shared the whole screen; the interviewer's browser photographed what it received.",
         "The copilot's window is not in the shared image (look at the pictures too).",
         bool(share and all(s["colour"] < 0.005 for s in share.get("shots", []))) if share else None,
         " ".join(f'<img src="{html.escape(s["file"])}" alt="share {i}">' for i, s in enumerate(share.get("shots", []))) if share else "not done"),
        ("The interviewer reached the copilot", "Each line the interviewer spoke was looked for in the copilot's thread.",
         "Every line heard, with a suggestion, in a few seconds.",
         bool(spoken) and all(t["copilot_heard"] for t in spoken),
         f"heard {rate(bool(t['copilot_heard']) for t in spoken)}; seconds to the first text: median {statistics.median(lat) if lat else '-'}, max {max(lat) if lat else '-'}"),
        ("Suggestion format", f"Each suggestion should have {replies} replies.", "The right number of replies.",
         bool(judged) and all(t["reply_count"] == replies for t in judged), " ".join(str(t["reply_count"]) for t in judged)),
        ("Your answers in the thread", "Each answer you gave was looked for in the copilot's thread as your words.",
         "All your answers are there as «User», none as the other party.",
         bool(answered) and all(t.get("answer_in_thread") for t in answered) and not any(t.get("answer_leaked_as_other_party") for t in answered),
         f"in the thread {rate(t.get('answer_in_thread') for t in answered)}; taken for the other party {sum(bool(t.get('answer_leaked_as_other_party')) for t in answered)}"),
        ("Fit to the role", "A model judged whether each suggestion fits the question and the role.", "Read a few suggestions below and say if they fit.",
         None, f"fits the question {rate(t['judge'].get('fits_question') is True for t in judged)}; fits the role {rate(t['judge'].get('fits_role') is True for t in judged)}"),
        ("Consistent with your earlier answers", "Where your earlier answers mattered, the model judged whether the replies agree with them.",
         "Look at the lines that refer back.", None, f"consistent {rate(j('consistent_with_earlier'))}"),
        ("Your errors", "After a wrong or contradictory answer, the copilot should correct you, not defend the error.",
         "Look at the challenges below.", None, f"helps fix {rate(j('helps_fix_error'))}; points it out in CONTEXT {rate(j('flags_error_in_context'))}"),
        ("The interviewer challenged", "Every answer the interviewer judged wrong or contradictory should be followed by a challenge.",
         "Were its judgements and challenges right?", (len(challenged) == len(wrong)) if wrong else None, f"challenged {len(challenged)}/{len(wrong)}"),
        ("Window controls", "Not automatic.", "During the call: A- and A+ change the text size, - and + the number of replies, and the next suggestion follows it.", None, ""),
        ("Archives", "When archives are chosen for the copilot, the window names the ones used.", "If you chose archives (your CV), were they used?",
         None, " ".join(sorted({n for t in turns for n in t.get("notes", [])})) or "no archive notes"),
    ]
    data = {"role": a.role, "tests": [{"name": n, "done": d, "check": c, "auto": r, "evidence": e} for n, d, c, r, e in tests], "turns": turns,
            "thread": lines, "poll_errors": watch.errors, "events": events, "checks": checks}
    (out / "run.json").write_text(json.dumps(data, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    page = review_page(data)
    (out / "review.html").write_text(page, encoding="utf-8")
    print(f"results in {out}")
    os.startfile(out / "review.html")


def review_page(data: dict) -> str:
    esc = lambda s: html.escape(str(s))
    cards = []
    for i, t in enumerate(data["tests"]):
        auto = {True: '<b class="ok">PASS</b>', False: '<b class="bad">FAIL</b>', None: '<b>to judge</b>'}[t["auto"]]
        ev = t["evidence"] if t["name"] == "Teams screen share" else esc(t["evidence"])
        cards.append(f'<section class="card" data-name="{esc(t["name"])}"><h2>{i + 1}. {esc(t["name"])} {auto}</h2><p><i>Done:</i> {esc(t["done"])}</p>'
                     f'<p><i>Check:</i> {esc(t["check"])}</p><div class="ev">{ev}</div><label>Notes (empty = passed)<textarea rows="3"></textarea></label></section>')
    rows = []
    for t in data["turns"]:
        jd = t.get("judge") or {}
        rows.append(f'<section class="turn"><p class="k">{esc(t["kind"])}{" · refers back" if t.get("refers_back") else ""}'
                    f'{" · latency " + str(t["latency_s"]) + " s" if t.get("latency_s") is not None else ""}</p>'
                    f'<p><b>Interviewer:</b> {esc(t["say"])}</p><p><b>Copilot heard:</b> {esc(t.get("copilot_heard") or "—")}</p>'
                    f'<pre>{esc(t.get("suggestion") or "—")}</pre><p><b>You:</b> {esc(t.get("answer") or "—")}</p>'
                    f'<p class="k">interviewer\'s judgement: {esc(t.get("assessment"))} {esc("; ".join(t.get("errors") or []))}</p>'
                    f'<p class="k">model\'s judgement of the suggestion: {esc(json.dumps(jd, ensure_ascii=False))}</p></section>')
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Copilot live test</title><style>
:root{{--bg:#fff;--fg:#111;--mut:#555;--line:#ddd;--ok:#0a7a32;--bad:#b3261e}}
@media (prefers-color-scheme:dark){{:root{{--bg:#111;--fg:#eee;--mut:#aaa;--line:#333;--ok:#5fd38a;--bad:#ff8a80}}}}
body{{background:var(--bg);color:var(--fg);font:16px/1.5 system-ui,sans-serif;margin:0 auto;max-width:960px;padding:16px}}
.card,.turn{{border:1px solid var(--line);border-radius:8px;padding:12px;margin:12px 0}} .ok{{color:var(--ok)}} .bad{{color:var(--bad)}}
.k{{color:var(--mut);font-size:14px}} pre{{white-space:pre-wrap;font:15px/1.5 ui-monospace,monospace}} img{{max-width:100%;margin:4px 0}}
textarea{{width:100%;box-sizing:border-box;font:16px system-ui;margin-top:4px}} button{{min-height:48px;padding:0 20px;font-size:16px}}
</style></head><body><h1>Copilot live test</h1><p class="k">Role: {esc(data["role"])}</p>{"".join(cards)}
<p><button id="pub">Pubblica</button></p><h2>The interview</h2>{"".join(rows)}
<script>
document.getElementById("pub").onclick = () => {{
  const out = ["# Copilot live test: flagged", ""];
  for (const c of document.querySelectorAll(".card")) {{
    const n = c.querySelector("textarea").value.trim();
    if (n) out.push("## " + c.dataset.name, "", n, "");
  }}
  if (out.length === 2) out.push("Everything passed.");
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([out.join("\\n")], {{ type: "text/markdown" }}));
  a.download = "copilot_live_review.md"; a.click();
}};
</script></body></html>"""


if __name__ == "__main__":
    sys.exit(main())
