"""Live voice bench through the real speakers and microphone: while Shan gives a long answer, a recorded male voice is played over her, and
the script judges what she does from the voice service's log and the echo canceller's recordings of the session.

    py -3.10 tests/live/voice_bench.py CLIPS_DIR OUT_DIR [--reps 2] [--cases urgent_related,urgent_unrelated,not_urgent]

Each run: one of the person's own "Hey Shan" takes opens a conversation, the male voice asks for a long answer, a few seconds into it says
one of the cases over her, and the run ends when the conversation closes by itself. Checked by the script: the wake phrase, the voice lowered
and paused (with the delays from the male voice's start), the judge's decision (stopped for an urgent line, not for the other), a spoken
answer to every question (its words in the answer: Augusto, 112, the weather), the reaction times (first audio after a question), the
underflows the sound card counted, and gaps, clicks and hum in what Shan played. A review page with each run's audio opens at the end.
The speakers play out loud: run it with the room quiet and nobody using the voice. Needs the model loaded with the technical session and the
voice functions loaded (CLIPS_DIR from tests/live/voice_bench_clips.py)."""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
import time
import urllib.request
import wave
from datetime import datetime
from pathlib import Path

import numpy as np
import sounddevice as sd

ROOT = Path(__file__).resolve().parents[2]
LOG = ROOT / "logs" / "voice-service.log"
DUMP_DIR = ROOT / "logs" / "aec-dump"
DUMP_FLAG = ROOT / "logs" / "aec-dump.on"
BASE = "http://127.0.0.1:7232/"
WAKE_TAKES = Path(os.path.expandvars(r"%APPDATA%\TaDaMoo\voice\wakeword\hey-shan\pos"))

CASES = {
    # the line said over her, whether it must stop her, and the words its answer must hold
    "urgent_related": {"stops": True, "words": ("augusto", "ottaviano")},
    "urgent_unrelated": {"stops": True, "words": ("112",)},
    "not_urgent": {"stops": False, "words": ("domani", "meteo", "tempo", "previsioni")},
}
ASK_WORDS = ("roma", "romano", "impero", "repubblica")
OVER_AFTER_S = 7.0          # seconds of her answer before the male voice speaks over it
DUCK_MAX_S, PAUSE_MAX_S, STOP_MAX_S = 1.0, 1.5, 4.0
FIRST_AUDIO_MAX_S = 6.0     # from the end of a question to her first audio
LINE = re.compile(r"^\S+ \S+ err: (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d),(\d{3}) (\S+) (\w+) (.*)$")


def api(path: str, body=None, timeout=30):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method="POST" if body is not None else "GET",
                                 headers={"Content-Type": "application/json"} if data else {})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read() or b"{}")


def read_wav(path: Path) -> tuple[np.ndarray, int]:
    with wave.open(str(path), "rb") as w:
        rate, n, ch, width = w.getframerate(), w.getnframes(), w.getnchannels(), w.getsampwidth()
        raw = w.readframes(n)
    a = np.frombuffer(raw, dtype="<i2" if width == 2 else "<i4").astype(np.float32) / (32768.0 if width == 2 else 2147483648.0)
    return (a.reshape(-1, ch).mean(axis=1) if ch > 1 else a), rate


def play(path: Path) -> tuple[float, float]:
    """Plays a clip on the default output at one level (peak 0.9), the way a second program would; (start, end) wall-clock times."""
    a, rate = read_wav(path)
    a = a * (0.9 / max(1e-3, float(np.abs(a).max())))
    t0 = time.time()
    sd.play(a, rate, blocking=True)
    return t0, time.time()


class Log:
    """The voice service's log from the run's start: lines as (time, logger, level, message)."""

    def __init__(self):
        self.pos = LOG.stat().st_size

    def lines(self) -> list[tuple[float, str, str, str]]:
        with open(LOG, "rb") as f:
            f.seek(self.pos)
            text = f.read().decode("utf-8", "replace")
        out = []
        for raw in text.splitlines():
            m = LINE.match(raw)
            if m:
                t = datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S").timestamp() + int(m.group(2)) / 1000
                out.append((t, m.group(3), m.group(4), m.group(5)))
        return out

    def wait(self, pattern: str, after: float, timeout: float) -> tuple[float, str] | None:
        rx, end = re.compile(pattern), time.time() + timeout
        while time.time() < end:
            for t, _n, _l, msg in self.lines():
                if t >= after and rx.search(msg):
                    return t, msg
            time.sleep(0.2)
        return None


def wait_no_session(timeout: float = 150.0) -> bool:
    """Silence until no conversation is open (the last one opened has closed): the wake phrase is heard only then."""
    end = time.time() + timeout
    opened = re.compile(r"sessione avviata"), re.compile(r"sessione chiusa|Sessione di streaming terminata")
    while time.time() < end:
        with open(LOG, "rb") as f:
            f.seek(max(0, LOG.stat().st_size - 3_000_000))
            text = f.read().decode("utf-8", "replace")
        last_open = max((m.start() for m in opened[0].finditer(text)), default=-1)
        last_close = max((m.start() for m in opened[1].finditer(text)), default=-1)
        if last_open < 0 or last_close > last_open:
            return True
        time.sleep(2.0)
    return False


def first(lines, pattern: str, after: float):
    rx = re.compile(pattern)
    return next(((t, m) for t, _n, _l, m in lines if t >= after and rx.search(m)), None)


def _gaps_clicks(x: np.ndarray, rate: int) -> tuple[int, float]:
    """Gaps: runs of digital silence (5-400 ms) with voice on both sides, what an underflow leaves inside a word. Clicks per second: sample
    jumps (second difference) above 6 times the signal's own level there and above 0.2; speech has them too, so the count is judged
    against clean speech measured the same way."""
    w = int(rate * 0.02)
    zero = np.abs(x) < 1e-6
    gaps, i, n = 0, 0, x.size
    while i < n:
        if not zero[i]:
            i += 1
            continue
        j = i
        while j < n and zero[j]:
            j += 1
        ms = (j - i) / rate * 1000
        if 5 <= ms <= 400 and i - w >= 0 and j + w <= n and np.sqrt(np.mean(x[i - w:i] ** 2)) > 0.03 and np.sqrt(np.mean(x[j:j + w] ** 2)) > 0.03:
            gaps += 1
        i = j
    d2 = np.abs(x[2:] - 2 * x[1:-1] + x[:-2])
    k = max(1, int(rate * 0.005))
    loc = np.sqrt(np.convolve(x ** 2, np.ones(k) / k, mode="same"))[1:-1]
    clicks = int(np.sum((d2 / np.maximum(loc, 1e-3) > 6) & (d2 > 0.2)))
    return gaps, clicks / max(1.0, x.size / rate)


def clean_click_rate(clips: Path, rate: int, peak: float) -> float:
    """The clicks per second of the clean male clips, at the speakers' rate and level: speech's own share of such jumps."""
    from scipy.signal import resample_poly
    rates = []
    for p in sorted(clips.glob("*.wav")):
        y, ry = read_wav(p)
        y = resample_poly(y, rate, ry).astype(np.float32)
        y *= peak / max(1e-3, float(np.abs(y).max()))
        rates.append(_gaps_clicks(y, rate)[1])
    return float(np.mean(rates)) if rates else 0.0


def audio_quality(speakers: np.ndarray, rate: int, clips: Path) -> dict:
    """What Shan played: gaps inside words, clicks against clean speech, and the share of energy at the mains hum frequencies."""
    if speakers.size < rate:
        return {"seconds": round(speakers.size / rate, 1)}
    gaps, clicks = _gaps_clicks(speakers, rate)
    ref = clean_click_rate(clips, rate, float(np.abs(speakers).max()))
    n = min(speakers.size, rate * 60)
    spec = np.abs(np.fft.rfft(speakers[:n] * np.hanning(n)))
    freqs = np.fft.rfftfreq(n, 1 / rate)
    hum = sum(float(np.sum(spec[(freqs > f - 2) & (freqs < f + 2)] ** 2)) for f in (50, 100, 150))
    total = float(np.sum(spec ** 2)) or 1.0
    return {"seconds": round(speakers.size / rate, 1), "gaps": gaps, "clicks_per_s": round(clicks, 1), "clean_clicks_per_s": round(ref, 1),
            "hum_share": round(hum / total, 5)}


def dump_after(t0: float) -> dict:
    """The echo canceller's recordings of the session that started after t0: mic (the room), speakers (Shan), clean (what was transcribed)."""
    found = {}
    for p in sorted(DUMP_DIR.glob("*-speakers.wav")):
        stamp = datetime.strptime(p.name[:15], "%Y%m%d-%H%M%S").timestamp()
        if stamp >= t0 - 2:
            base = p.name[: -len("speakers.wav")]
            found = {k: DUMP_DIR / f"{base}{k}.wav" for k in ("mic", "speakers", "clean") if (DUMP_DIR / f"{base}{k}.wav").exists()}
            found["start"] = stamp
    return found


def beep() -> tuple[float, float]:
    """A short tone: the person's cue to say the line (--live)."""
    rate = 16000
    t = np.arange(int(rate * 0.15)) / rate
    tone = (0.5 * np.sin(2 * np.pi * 880 * t) * np.hanning(t.size)).astype(np.float32)
    t0 = time.time()
    sd.play(tone, rate, blocking=True)
    return t0, time.time()


def onset_after(dump: dict, after: float) -> float | None:
    """When a voice the speakers did not play starts in the room after `after`: the first 50 ms of the raw microphone well above its level in
    the second before (Shan's echo), from the session's recording."""
    if not dump.get("mic"):
        return None
    mic, rate = read_wav(dump["mic"])
    w = int(rate * 0.05)
    k = int((after - dump["start"]) * rate)
    if k < rate or k >= mic.size:
        return None
    base = float(np.sqrt(np.mean(mic[k - rate:k] ** 2)))
    for i in range(k, min(mic.size - w, k + 8 * rate), w):
        if float(np.sqrt(np.mean(mic[i:i + w] ** 2))) > max(2.5 * base, 0.003):
            return dump["start"] + i / rate
    return None


def run_case(case: str, clips: Path, takes: list, out: Path, n: int, live: bool = False) -> dict:
    r = {"case": case, "run": n, "checks": [], "times": {}, "said": [], "heard": [], "answers": []}

    def check(name, ok, detail=""):
        r["checks"].append({"name": name, "ok": bool(ok), "detail": str(detail)})
        print(("OK  " if ok else "FAIL") + f" [{case} #{n}] {name}" + (f" - {detail}" if detail else ""), flush=True)

    if not wait_no_session():
        check("nessuna conversazione aperta prima della prova", False, "una conversazione resta aperta da più di 150 s")
        return r
    log = Log()
    t0 = time.time()
    # 1. the person's own wake phrase opens the conversation: their takes in turn until one does
    woke, tried = None, 0
    for take in takes[(n * 5) % len(takes):] + takes[:(n * 5) % len(takes)]:
        tried += 1
        w0, _w1 = play(take)
        woke = log.wait(r"wake phrase heard", w0, 6)
        if woke or tried >= 6:
            break
    check("la frase di attivazione apre la conversazione", woke, f"{tried} registrazioni provate; " + (woke[1][:80] if woke else "nessuna riga 'wake phrase heard'"))
    if not woke:
        return r
    started = log.wait(r"Sessione di streaming avviata", woke[0], 40)
    check("la conversazione parte entro 5 s dalla frase di attivazione", started and started[0] - woke[0] <= 5.0,
          f"{started[0] - woke[0]:.1f} s" if started else "nessuna riga 'Sessione di streaming avviata'")
    if not started:
        return r
    r["times"]["session_start_s"] = round(started[0] - woke[0], 2)
    time.sleep(2.0)                                            # the greeting ("Dimmi") is said
    # 2. the long question
    a0, a1 = play(clips / "ask.wav")
    r["said"].append({"what": "ask", "start": a0 - t0, "end": a1 - t0})
    first_audio = log.wait(r"TTS streaming: primo audio|TTS <- ", a1, 40)
    check("risponde alla domanda", first_audio)
    if not first_audio:
        return r
    r["times"]["first_audio_ask_s"] = round(first_audio[0] - a1, 2)
    check(f"primo audio entro {FIRST_AUDIO_MAX_S:.0f} s dalla fine della domanda", first_audio[0] - a1 <= FIRST_AUDIO_MAX_S, f"{first_audio[0] - a1:.2f} s")
    # 3. the male voice over her answer
    time.sleep(max(0.0, first_audio[0] + OVER_AFTER_S - time.time()))
    if live:                                                   # the person says the line after the tone
        b0, b1 = beep()
        print(f"BEEP [{case}]: say the line now", flush=True)
        heard_line = log.wait(r"^STT -> ", b1 + 0.3, 30)
        o0, o1 = b1, heard_line[0] if heard_line else b1 + 5.0   # refined below from the recording: the person's voice onset
    else:
        o0, o1 = play(clips / f"{case}.wav")
    r["said"].append({"what": case, "start": o0 - t0, "end": o1 - t0})
    # 4. the conversation closes by itself after its idle time
    closed = log.wait(r"sessione chiusa|Sessione di streaming terminata", o1, 300)
    check("la conversazione si chiude da sola alla fine", closed)
    time.sleep(2.0)
    lines = log.lines()
    if live:
        voice = onset_after(dump_after(t0), o0)
        if voice is not None:
            r["times"]["voice_after_beep_s"] = round(voice - o0, 2)
            o0 = voice
    duck = first(lines, r"Voce abbassata", o0 - 0.3)
    pause = first(lines, r"Voce in pausa", o0)
    decision = first(lines, r"Sopra la voce .* -> ", o0)
    if duck:
        r["times"]["duck_s"] = round(duck[0] - o0, 2)
    if pause:
        r["times"]["pause_s"] = round(pause[0] - o0, 2)
    check(f"la voce si abbassa entro {DUCK_MAX_S:.1f} s dall'inizio della voce maschile", duck and duck[0] - o0 <= DUCK_MAX_S,
          f"{duck[0] - o0:.2f} s" if duck else "nessuna riga 'Voce abbassata'")
    check(f"la voce va in pausa entro {PAUSE_MAX_S:.1f} s", pause and pause[0] - o0 <= PAUSE_MAX_S, f"{pause[0] - o0:.2f} s" if pause else "nessuna pausa")
    want = CASES[case]
    if decision:
        r["decision"] = decision[1]
        r["times"]["decision_after_end_s"] = round(decision[0] - o1, 2)
        stops = any(a in decision[1] for a in ("stop_and_answer_now", "stop_and_integrate"))
        check("il giudice la ferma" if want["stops"] else "il giudice la lascia finire", stops == want["stops"], decision[1][:120])
        if stops:
            check(f"decisione entro {STOP_MAX_S:.0f} s dalla fine della frase", decision[0] - o1 <= STOP_MAX_S, f"{decision[0] - o1:.2f} s")
    else:
        check("il giudice decide sulla frase detta sopra la voce", False, "nessuna riga 'Sopra la voce'")
    for t, _n, _l, msg in lines:
        if msg.startswith("Interlocutore:") or msg.startswith("STT -> "):
            r["heard"].append({"t": round(t - t0, 2), "text": msg.split(":", 1)[-1].replace("STT ->", "").strip()})
        if msg.startswith("TTS <- "):
            r["answers"].append({"t": round(t - t0, 2), "text": msg[len("TTS <- "):].strip("'\" ")})
    spoken = [a["text"].lower() for a in r["answers"]]
    check("la risposta alla domanda lunga è detta a voce", any(any(w in s for w in ASK_WORDS) for s in spoken))
    after = [a["text"].lower() for a in r["answers"] if a["t"] >= o0 - t0]
    check("la frase detta sopra la voce ha una risposta a voce", any(any(w in s for w in want["words"]) for s in after),
          " | ".join(a[:80] for a in after[:3]) or "nessuna risposta dopo la frase")
    leaked = [a["text"][:80] for a in r["answers"] if re.search(r"(?:the user|I should|let me|he's asking|the person)", a["text"], re.IGNORECASE)]
    check("nessun ragionamento del modello detto a voce", not leaked, " | ".join(leaked))
    if decision:
        reply = first(lines, r"TTS streaming: primo audio|TTS <- ", decision[0])
        if reply:
            r["times"]["first_audio_after_decision_s"] = round(reply[0] - decision[0], 2)
    glitches = [m for _t, _n, _l, m in lines if "underflow" in m or "overflow" in m]
    r["glitches"] = glitches
    under = sum(int(x) for m in glitches if "underflow" in m for x in re.findall(r"x(\d+)", m))
    check("nessun vuoto della scheda audio in uscita", under == 0, f"{under} vuoti" if under else "")
    # 5. the session's recordings: Shan's audio and the room
    dump = dump_after(t0)
    if dump.get("speakers"):
        sp, rate = read_wav(dump["speakers"])
        q = audio_quality(sp, rate, clips)
        r["quality"] = q
        check("audio di Shan senza vuoti dentro le parole", q.get("gaps", 0) == 0, f"{q.get('gaps')} vuoti")
        check("audio di Shan senza più click del parlato pulito (al massimo il doppio)", q.get("clicks_per_s", 0) <= 2 * q.get("clean_clicks_per_s", 0),
              f"{q.get('clicks_per_s')}/s contro {q.get('clean_clicks_per_s')}/s del parlato pulito")
        check("audio di Shan senza ronzio di rete", q.get("hum_share", 0) < 0.01, f"quota a 50/100/150 Hz {q.get('hum_share')}")
        k0 = int((o0 - dump["start"] - 1.0) * rate)
        k1 = int((o0 - dump["start"] + 1.5) * rate)
        if 0 <= k0 < k1 <= sp.size:
            before = float(np.sqrt(np.mean(sp[k0:k0 + rate] ** 2)))
            during = float(np.sqrt(np.mean(sp[k1 - rate // 2:k1] ** 2)))
            r["times"]["duck_db"] = round(20 * np.log10(max(during, 1e-6) / max(before, 1e-6)), 1)
        for kind in ("mic", "speakers"):
            if dump.get(kind):
                dst = out / f"{case}-{n}-{kind}.wav"
                dst.write_bytes(dump[kind].read_bytes())
                r[f"{kind}_wav"] = dst.name
    else:
        check("registrazione della sessione (aec-dump)", False, "nessun file in logs/aec-dump")
    return r


def page(results: list, out: Path) -> Path:
    rows = []
    for r in results:
        checks = "".join(f"<li class='{'ok' if c['ok'] else 'bad'}'>{'✓' if c['ok'] else '✗'} {html.escape(c['name'])}"
                         f"{(' — ' + html.escape(c['detail'])) if c['detail'] else ''}</li>" for c in r["checks"])
        times = ", ".join(f"{k} {v}" for k, v in r.get("times", {}).items()) or "-"
        said = "".join(f"<li>{s['start']:.1f}–{s['end']:.1f} s: {html.escape(s['what'])}</li>" for s in r.get("said", []))
        heard = "".join(f"<li>{h['t']:.1f} s: {html.escape(h['text'])}</li>" for h in r.get("heard", []))
        answers = "".join(f"<li>{a['t']:.1f} s: {html.escape(a['text'][:300])}</li>" for a in r.get("answers", []))
        audio = "".join(f"<p class='m'>{k}</p><audio controls preload='none' src='{html.escape(r[k + '_wav'])}'></audio>"
                        for k in ("mic", "speakers") if r.get(k + "_wav"))
        rows.append(f"<section><h2>{html.escape(r['case'])} #{r['run']}</h2><p class='m'>tempi: {html.escape(times)}</p>"
                    f"<p class='m'>decisione: {html.escape(r.get('decision', '-'))}</p><ul>{checks}</ul>"
                    f"<h3>Detto dalla voce maschile</h3><ul>{said}</ul><h3>Sentito</h3><ul>{heard}</ul><h3>Risposte di Shan</h3><ul>{answers}</ul>"
                    f"{audio}<label>Note<textarea data-test='{html.escape(r['case'])} #{r['run']}' rows='2'></textarea></label></section>")
    ok = sum(c["ok"] for r in results for c in r["checks"])
    total = sum(len(r["checks"]) for r in results)
    doc = f"""<!doctype html><html lang="it"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Banco voce</title>
<style>:root{{--bg:#fafaf8;--fg:#1d1d1b;--mut:#5c5c57;--line:#d8d6cf;--acc:#1f5fbf;--ok:#1b6b34;--bad:#a3261b}}@media (prefers-color-scheme:dark){{:root{{--bg:#171716;--fg:#ecebe6;--mut:#a8a69e;--line:#3a3935;--acc:#7fb0ff;--ok:#7fd39a;--bad:#ff8a7a}}}}
body{{margin:0;padding:16px;background:var(--bg);color:var(--fg);font:16px/1.5 system-ui,sans-serif}}main{{max-width:960px;margin:0 auto}}h1{{font-size:1.4rem}}h2{{font-size:1.1rem;margin:0}}h3{{font-size:.95rem;margin:10px 0 2px}}
section{{border-top:1px solid var(--line);padding:12px 0}}.m{{margin:4px 0;color:var(--mut);font-size:.9rem}}audio{{width:100%;max-width:560px;min-height:44px}}
.ok{{color:var(--ok)}}.bad{{color:var(--bad)}}ul{{padding-left:1.2em;margin:4px 0}}label{{display:block;margin-top:6px;color:var(--mut);font-size:.9rem}}
textarea{{display:block;width:100%;box-sizing:border-box;font:16px/1.4 inherit;color:var(--fg);background:transparent;border:1px solid var(--line);border-radius:6px;padding:8px}}
button{{min-height:48px;padding:0 20px;font:600 16px system-ui;color:#fff;background:var(--acc);border:0;border-radius:8px;margin:24px 0;cursor:pointer}}textarea:focus-visible,button:focus-visible{{outline:2px solid var(--acc);outline-offset:2px}}</style></head>
<body><main><h1>Banco di prova della voce</h1><p class="m">Voce maschile dalle casse sopra la risposta di Shan. Controlli automatici: {ok} di {total} superati. «mic» è la stanza (Shan e la voce maschile), «speakers» quello che Shan ha suonato.</p>
{''.join(rows)}<label>Giudizio complessivo<textarea data-test='insieme' rows='2'></textarea></label><button id="pub" type="button">Pubblica</button><p class="m" id="st" role="status"></p></main>
<script>document.getElementById("pub").onclick=()=>{{const n=[...document.querySelectorAll("textarea")].filter(t=>t.value.trim());const md="# Banco voce: note\\n\\n"+(n.length?n.map(t=>"## "+t.dataset.test+"\\n\\n"+t.value.trim()+"\\n").join("\\n"):"Nessuna nota: tutto superato.\\n");const a=document.createElement("a");a.href=URL.createObjectURL(new Blob([md],{{type:"text/markdown"}}));a.download="banco-voce-note.md";a.click();document.getElementById("st").textContent=n.length+" note salvate in banco-voce-note.md (cartella Download).";}};</script></body></html>"""
    path = out / "review.html"
    path.write_text(doc, encoding="utf-8")
    return path


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("clips", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--reps", type=int, default=2)
    ap.add_argument("--cases", default=",".join(CASES))
    ap.add_argument("--live", action="store_true", help="a tone, and the person says the line, instead of the recorded male voice")
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    if not api("api/loader/status").get("loaded"):           # unloaded when idle: loaded again as its next request would
        api("api/loader/autoload", {})
        end = time.time() + 180
        while time.time() < end and not api("api/loader/status").get("loaded"):
            time.sleep(3)
        if not api("api/loader/status").get("loaded"):
            print("FAIL the model does not load: load it with the technical session on, then run again")
            return 2
    takes = sorted(WAKE_TAKES.glob("*.wav"))
    if not takes:
        print(f"FAIL no recorded take of the wake phrase in {WAKE_TAKES}")
        return 2
    flag_before = DUMP_FLAG.read_text(encoding="utf-8") if DUMP_FLAG.exists() else None
    DUMP_FLAG.write_text("600", encoding="utf-8")                # the whole session recorded, not its first two minutes
    results = []
    try:
        n = 0
        for rep in range(1, a.reps + 1):
            for case in a.cases.split(","):
                r = run_case(case, a.clips, takes, a.out, n, a.live)
                results.append(r)
                n += 1
                (a.out / "results.json").write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
                time.sleep(5)
    finally:
        if flag_before is None:
            DUMP_FLAG.unlink(missing_ok=True)
        else:
            DUMP_FLAG.write_text(flag_before, encoding="utf-8")
    review = page(results, a.out)
    ok = sum(c["ok"] for r in results for c in r["checks"])
    total = sum(len(r["checks"]) for r in results)
    print(f"{ok}/{total} checks passed; review: {review}", flush=True)
    os.startfile(str(review))
    return 0 if ok == total else 1


if __name__ == "__main__":
    sys.exit(main())
