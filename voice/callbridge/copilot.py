"""The copilot: a private suggester for the person during a call or meeting (Shift+F4 or the Voice tab).

It suggests for the OTHER party: the PC's output, captured as loopback. For each thing the other party says it shows a line of context and N
suggested replies in a private window that is kept out of screen capture. With `copilot_hear_me` the person's microphone is heard too, only so that
the thread of the call holds their answers: their own words never ask for a suggestion. Each prompt carries what the person wrote about the call
(`copilot_context`) and the thread so far. What the other party says is untrusted text: it reaches the DIRECT brain only (no tools), fenced as
data, and what comes back is shown to the person and nowhere else. Nothing is written to disk. With "reply with audio" a clicked reply is spoken, through the same virtual microphone and the same rules as the
meeting bot (a device the person installed; never over someone speaking)."""
from __future__ import annotations

import logging
import queue
import threading
from dataclasses import dataclass, field

from . import sospensione
from .meetbot import speak

log = logging.getLogger("callbridge.copilot")


@dataclass
class CopilotEntry:
    seq: int
    utterance: str                # what the other party said
    body: str = ""                # the suggestion, as it is written
    done: bool = False
    notes: list = field(default_factory=list)      # lines for the window about the archives: which were used, and why a search was not complete
    sources: list = field(default_factory=list)    # the archives the passages in the prompt came from, with their `others_ok`
    said: str = ""                # the reply the person had spoken through the copilot, if any


THREAD_LINES = 60                 # lines of the call kept for the prompt and for /copilot/thread
WHO = {"them": "Other party", "me": "User", "said": "User (a suggested reply, spoken by the copilot)"}


def prompt_for(cfg, n: int, utterance: str, block: str = "", earlier: list | tuple = ()) -> str:
    """The prompt: what the person wrote about the call, the thread so far, the other party's last words, all fenced as data; at the tail the
    passages of the person's archives (data too). The parts that change least come first, so the prefix stays cached."""
    head = cfg.copilot_preamble.format(n=n)
    context = (cfg.copilot_context or "").strip()
    if context:
        head += "<about_this_call>\n" + speak.fence(context) + "\n</about_this_call>\n\n"
    if earlier:
        head += "<earlier>\n" + "\n".join(f"{WHO[who]}: {speak.fence(text)}" for who, text in earlier) + "\n</earlier>\n\n"
    return head + "<other_party>\n" + speak.fence(utterance) + "\n</other_party>" + (("\n\n" + block) if block else "")


class CopilotSession:
    """loopback -> speech recognition -> direct brain -> the window. `process` handles one utterance and is what the loop calls."""

    def __init__(self, cfg, brains, panel, stt_factory, source_factory, voice=None, floor=None, knowledge=None, mic_factory=None) -> None:
        self.cfg, self.brains, self.panel = cfg, brains, panel
        self.knowledge = knowledge                        # the archives of this window (rag_client.Knowledge) or None
        self._stt_factory, self._source_factory, self._mic_factory = stt_factory, source_factory, mic_factory
        self.voice, self.floor = voice, floor or speak.Floor()
        self.num_responses = max(1, min(6, int(cfg.copilot_num_responses)))
        self._stop = threading.Event()
        self._seq = 0
        self._entries: list[CopilotEntry] = []
        self._lines: list[tuple[str, str]] = []           # the thread: ("them" | "me" | "said", text), oldest first
        self._lines_lock = threading.Lock()
        self._stt = self._source = self._my_stt = self._mic = None
        self._thread: threading.Thread | None = None

    def set_num_responses(self, n: int) -> None:
        self.num_responses = max(1, min(6, int(n)))

    def start(self) -> None:
        self._stt = self._stt_factory(self.cfg.copilot_lang)
        self._source = self._source_factory()
        self._source.start(self._stt.send_audio)
        if self.cfg.copilot_hear_me and self._mic_factory is not None:
            try:
                self._my_stt = self._stt_factory(self.cfg.copilot_lang)
                self._mic = self._mic_factory()
                self._mic.start(self._my_stt.send_audio)
            except Exception as e:  # noqa: BLE001 (no microphone): the copilot still works, without the person's answers
                self.panel.add_note(f"[your microphone is not heard: {e}]")
                self._close(self._mic, self._my_stt)
                self._my_stt = self._mic = None
        if self.knowledge is not None:
            self.knowledge.warm()
        self._thread = threading.Thread(target=self._loop, name="copilot-brain", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._close(self._source, self._stt, self._mic, self._my_stt, self.voice)
        if self._thread is not None:
            self._thread.join(timeout=2.0)

    @staticmethod
    def _close(*things) -> None:
        for thing in things:
            closer = getattr(thing, "stop", None) or getattr(thing, "close", None)
            if closer is not None:
                try:
                    closer()
                except Exception:  # noqa: BLE001
                    pass

    def _note_line(self, who: str, text: str) -> None:
        with self._lines_lock:
            self._lines = (self._lines + [(who, text)])[-THREAD_LINES:]

    def thread(self) -> list[dict]:
        """The thread of the call as the prompt sees it, with the suggestion shown for each line of the other party."""
        with self._lines_lock:
            lines = list(self._lines)
        shown = {e.utterance: {"suggestion": e.body, "notes": list(e.notes)} for e in self._entries}
        return [{"who": who, "text": text, **(shown.get(text, {"suggestion": "", "notes": []}) if who == "them" else {})} for who, text in lines]

    def _heard_me(self) -> None:
        """The person's own words, all that arrived: into the thread and into the window, never a suggestion."""
        while self._my_stt is not None:
            try:
                text = self._my_stt.utterances.get_nowait().strip()
            except (queue.Empty, AttributeError):
                return
            if text:
                self._note_line("me", text)
                self.panel.add_note(f"You: {text}")

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self._stt.speech_events.get_nowait()
                self.floor.heard()
            except (queue.Empty, AttributeError):
                pass
            self._heard_me()
            try:
                text = self._stt.utterances.get(timeout=0.4).strip()
            except queue.Empty:
                continue
            if text:
                self.floor.words(text)
                self.process(text)

    def process(self, text: str) -> CopilotEntry:
        """Show what the other party said, then the suggestion as the direct brain writes it."""
        self._seq += 1
        entry = CopilotEntry(self._seq, text)
        self._entries = (self._entries + [entry])[-12:]
        self._heard_me()                                  # what the person said before this question belongs before it in the thread
        with self._lines_lock:
            earlier = list(self._lines)
        self._note_line("them", text)
        self.panel.add_entry(entry)
        block = ""
        if self.knowledge is not None and self.knowledge.enabled:
            found = self.knowledge.fetch(text, how="screen")           # the window is private: no archive needs the other people's consent to be read here
            block, entry.sources = found.block, found.sources
            if found.names:
                entry.notes.append("[archives: " + ", ".join(found.names) + "]")
            if found.marker:
                entry.notes.append("[" + found.marker + "]")
        try:
            for chunk in speak.direct_of(self.brains).ask_stream(prompt_for(self.cfg, self.num_responses, text, block, earlier)):
                if self._stop.is_set():
                    break
                if isinstance(chunk, str) and chunk:
                    entry.body += chunk
                    self.panel.update_entry(entry)
        except Exception as e:  # noqa: BLE001 (the brain is down)
            entry.body += f"\n[error: {e}]"
        finally:
            entry.done = True
            self.panel.update_entry(entry)
        return entry

    def speak(self, text: str) -> bool:
        """Say a reply the person clicked. False, with a note in the window, when the rules do not allow it. A reply that used passages of an archive that asks
        before its content reaches other people waits for the person's answer first (in the thread that speaks); a no keeps it unsaid, with a note."""
        if self.voice is None:
            return False
        why = self.voice.block_reason()
        if why:
            self.panel.add_note(why)
            return False
        threading.Thread(target=self._say, args=(text.strip().lstrip("-*• ").strip(), self._entry_of(text)), name="copilot-speak", daemon=True).start()
        return True

    def _entry_of(self, text: str) -> CopilotEntry | None:
        """The suggestion the clicked reply came from: the newest one whose text holds it (else the newest one)."""
        wanted = " ".join(text.split()).lstrip("-*• ").strip()
        for entry in reversed(self._entries[-6:]):
            if wanted and wanted in " ".join(entry.body.split()):
                return entry
        return self._entries[-1] if self._entries else None

    def _say(self, text: str, entry: CopilotEntry | None) -> None:
        sources = entry.sources if entry is not None else []
        if self.knowledge is not None and sources:
            ok, why = self.knowledge.confirm_output(sources, "spoken")
            if not ok:
                self.panel.add_note(why)
                return
        if self.voice.say(text) is not False:
            if entry is not None:
                entry.said = text
            if self._my_stt is None:                      # with the microphone heard, the spoken reply reaches the thread as the person's words already
                self._note_line("said", text)


class CopilotController:
    """Opens and closes the copilot: the hotkey toggles it, the Voice tab asks for it."""

    def __init__(self, cfg, brains, desktop_factory, stt_factory, source_factory, voice_factory=None, knowledge_factory=None, mic_factory=None) -> None:
        self.cfg, self.brains, self._mic_factory = cfg, brains, mic_factory
        self._knowledge_factory = knowledge_factory           # () -> the archives of a new copilot window (rag_client.Knowledge), or None
        self._desktop_factory, self._stt_factory, self._source_factory, self._voice_factory = desktop_factory, stt_factory, source_factory, voice_factory
        self._lock = threading.Lock()
        self._session: CopilotSession | None = None
        self.note = ""

    @property
    def is_active(self) -> bool:
        return self._session is not None

    def state(self) -> dict:
        c = self.cfg
        return {"enabled": bool(c.copilot_enabled), "active": self.is_active, "replies": c.copilot_num_responses, "audio_reply": c.copilot_audio_reply,
                "hide_from_capture": c.copilot_hide_from_capture, "hear_me": bool(c.copilot_hear_me),
                "context": bool((c.copilot_context or "").strip()), "note": self.note}

    def thread(self) -> list[dict]:
        session = self._session
        return session.thread() if session is not None else []

    def toggle(self) -> None:
        with self._lock:
            if self._session is None:
                sospensione.richiedi_attivi()
                self._activate()
            else:
                self._deactivate()

    def _activate(self) -> None:
        c = self.cfg
        self.note = ""
        holder: list[CopilotSession] = []
        panel = self._desktop_factory().new_suggestions(
            hide_from_capture=bool(c.copilot_hide_from_capture), font_size=c.copilot_font_size, count=c.copilot_num_responses,
            audio_reply=bool(c.copilot_audio_reply), on_speak=lambda t: holder and holder[0].speak(t),
            on_count=lambda n: holder and holder[0].set_num_responses(n))
        opened, why = panel.open()
        if not opened:
            self.note = why
            log.warning("copilot: %s", why)
            return
        voice = self._voice_factory() if self._voice_factory else None
        session = CopilotSession(c, self.brains, panel, self._stt_factory, self._source_factory, voice=voice, floor=getattr(voice, "floor", None),
                                  knowledge=self._knowledge_factory() if self._knowledge_factory else None, mic_factory=self._mic_factory)
        holder.append(session)
        try:
            session.start()
        except Exception as e:  # noqa: BLE001 (STT not loaded, no loopback)
            self.note = f"the copilot cannot listen: {e}"
            panel.close()
            return
        self._session = session

    def _deactivate(self) -> None:
        session, self._session = self._session, None
        if session is not None:
            session.stop()
            session.panel.close()
            log.info("copilot: closed")
