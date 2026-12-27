"""The avatar worker of the engines that draw from a photo: Wav2Lip v2 (the mouth of the photo moves, live) and SadTalker (the head moves too, a sentence at a time).

The client (callbridge/avatar_client.py) starts it in the avatar environment with `--engine wav2lipv2|sadtalker --engine-dir <the engine's folder in the models folder>`, the engine's
run folder (the vendored code) as its working directory, and talks to it as it does to avatar_worker.py: JSON lines on stdin and stdout, frames as I420 with the
AVI4 header to the ports it is told. The model stays loaded between sentences. It fetches nothing.

Commands: persona {dir}, speak {wav, mute}, interrupt {svuota}, frames {on, port}, stream {on, port}, quit; prepare is refused (a photo needs no preparation).
Events: ready, persona_ready {clip, frames}, speaking, playing {preparazione_s}, idle, interrupted {frames}, frames, stream, prepare_failed {id, message}, error {message}.
Environment: AVATAR_FPS, AVATAR_OUTPUT_HEIGHT, AVATAR_AUDIO_DEVICE."""
from __future__ import annotations

import os

os.environ.setdefault("YOLO_VERBOSE", "False")

import argparse
import importlib.util
import json
import queue
import shutil
import socket
import struct
import sys
import threading
import time
import uuid

import numpy as np

HEADER = struct.Struct("<4sII")
MAGIC = b"AVI4"
FPS = int(os.environ.get("AVATAR_FPS") or 25)
HEIGHT = int(os.environ.get("AVATAR_OUTPUT_HEIGHT") or 480)
BATCH = 8
AHEAD_S = 4                                          # how far the drawing may run ahead of the voice
_out = sys.stdout                                    # the events; what the engines print goes to stderr (main)
_out_lock = threading.Lock()


def emit(event: str, **kw) -> None:
    with _out_lock:
        print(json.dumps({"event": event, **kw}), file=_out, flush=True)


def log(text: str) -> None:
    print("[photo_worker]", text, file=sys.stderr, flush=True)


def fitted(img, height: int):
    """The picture at most `height` high, with even sides."""
    import cv2
    h, w = img.shape[:2]
    if height and h > height:
        w, h = round(w * height / h), height
    w, h = max(2, w - w % 2), max(2, h - h % 2)
    return img if img.shape[:2] == (h, w) else cv2.resize(img, (w, h), interpolation=cv2.INTER_AREA)


class Sink:
    """Frames to one consumer over a local socket; nothing is queued."""

    def __init__(self) -> None:
        self._sock = None
        self._lock = threading.Lock()

    @property
    def on(self) -> bool:
        return self._sock is not None

    def connect(self, port: int) -> None:
        self.close()
        try:
            s = socket.create_connection(("127.0.0.1", int(port)), timeout=3)
            s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            self._sock = s
        except (OSError, TypeError, ValueError) as e:
            log(f"no connection to port {port}: {e}")

    def close(self) -> None:
        with self._lock:
            s, self._sock = self._sock, None
        if s is not None:
            s.close()

    def push(self, data: bytes) -> None:
        with self._lock:
            s = self._sock
        if s is not None:
            try:
                s.sendall(data)
            except OSError:
                self.close()


def load_upstream(name: str, *path: str):
    """A module of the engine's run folder, by file."""
    pack = os.getcwd()
    if pack not in sys.path:
        sys.path.insert(0, pack)
    spec = importlib.util.spec_from_file_location(name, os.path.join(pack, *path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Wav2LipV2:
    """The upstream class with its model kept loaded; the photo is aligned once and each frame is its mouth redrawn."""

    whole = False                                    # frames come while the rest is being drawn

    def __init__(self, engine_dir: str) -> None:
        self.model = load_upstream("linly_wav2lipv2", "TFG", "Wav2Lipv2.py").Wav2Lipv2(
            checkpoint_path=os.path.join(engine_dir, "checkpoints", "wav2lipv2.pth"), pretrained_model_dir=os.path.join(engine_dir, "models"))
        self.model.fps = FPS

    def persona(self, photo) -> None:
        from src.utils.utils import laplacianSmooth
        m = self.model
        m.kpts_smoother, m.abox_smoother = laplacianSmooth(), laplacianSmooth()
        try:
            self.info = m.get_input_imginfo(photo.copy())
        except IndexError:
            raise ValueError("no face was found in the photo") from None

    def frames(self, wav: str):
        import cv2
        import torch
        from src.utils import audio
        from src.utils.utils import img_warp_back_inv_m
        m, info = self.model, self.info
        sound = audio.load_wav(wav, 16000)
        if len(sound) < 8000:
            sound = np.pad(sound, (0, 8000 - len(sound)))
        mel = audio.melspectrogram(sound)
        count = max(1, int(len(mel[0]) / (80. / FPS)))
        y1, y2, x1, x2 = info["coords"]
        for start in range(0, count, BATCH):
            ids = list(range(start, min(count, start + BATCH)))
            mels = [m.get_input_mel_by_index(i, mel) for i in [max(0, start - 1), *ids, min(ids[-1] + 1, count - 1)]]
            faces, mels = m.prepare_batch([info["img"]] * len(ids), mels, m.img_size)
            with torch.no_grad():
                face_t = torch.FloatTensor(np.transpose(faces, (0, 3, 1, 2))).to(m.device)
                voice = m.model.audio_forward(torch.FloatTensor(np.transpose(mels, (0, 3, 1, 2))).to(m.device), a_alpha=1.25)
                voice = 0.2 * voice[:-2] + 0.6 * voice[1:-1] + 0.2 * voice[2:]
                drawn = m.model.inference(voice, face_t).cpu().numpy().transpose(0, 2, 3, 1) * 255.
            for face in drawn:
                aligned = info["align_frame"].copy()
                aligned[y1:y2, x1:x2] = cv2.resize(face.astype(np.uint8), (x2 - x1, y2 - y1))
                yield img_warp_back_inv_m(aligned, info["frame"].copy(), info["inv_m"])


class SadTalker:
    """The upstream wrapper: it makes a video of the whole sentence, so the voice starts when the video is there."""

    whole = True

    def __init__(self, engine_dir: str) -> None:
        sys.path.append(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "avatar_engines", "runners"))
        import _sadtalker
        _sadtalker.names()
        module = load_upstream("linly_sadtalker", "TFG", "SadTalker.py")
        _sadtalker.adapt(module)
        self.model = module.SadTalker(checkpoint_path=os.path.join(engine_dir, "checkpoints"), config_path="src/config")

    def persona(self, photo) -> None:
        self.photo = photo

    def frames(self, wav: str):
        import cv2
        work = os.path.join("work", uuid.uuid4().hex[:12])
        os.makedirs(work)
        try:
            image, sound = os.path.join(work, "src.png"), os.path.join(work, "in.wav")
            cv2.imwrite(image, self.photo)
            shutil.copyfile(wav, sound)
            import torch
            with torch.autocast("cuda", dtype=torch.float16, enabled=torch.cuda.is_available()):
                video = self.model.test2(image, sound, preprocess="crop", still_mode=False, use_enhancer=False, batch_size=8, size=256, fps=FPS, result_dir=os.path.join(work, "out"))
            cap = cv2.VideoCapture(video)
            try:
                while True:
                    ok, img = cap.read()
                    if not ok:
                        break
                    yield img
            finally:
                cap.release()
        finally:
            shutil.rmtree(work, ignore_errors=True)


ENGINES = {"wav2lipv2": Wav2LipV2, "sadtalker": SadTalker}


def play(wav: str):
    """Start the sentence on the PC's speakers."""
    import sounddevice as sd
    import soundfile as sf
    data, rate = sf.read(wav, dtype="float32")
    device = os.environ.get("AVATAR_AUDIO_DEVICE")
    try:
        sd.play(data, rate, device=int(device) if device else None)
    except Exception as e:                           # noqa: BLE001 (no speakers: the lips move all the same)
        log(f"the sound did not play: {e}")


def hush() -> None:
    try:
        import sounddevice as sd
        sd.stop()
    except Exception:                                # noqa: BLE001
        pass


class Worker:
    def __init__(self, engine, clock=time.monotonic, player=play) -> None:
        self.engine, self.clock, self.player = engine, clock, player
        self.commands: "queue.Queue[dict]" = queue.Queue()
        self.sentences: "queue.Queue[dict]" = queue.Queue()
        self.stop, self.interrupt = threading.Event(), threading.Event()
        self.client, self.phone = Sink(), Sink()
        self.photo = self.rest = None
        self.jobs: "queue.Queue" = queue.Queue()
        threading.Thread(target=self._draw, name="draw", daemon=True).start()      # one thread for all the drawing: the CUDA plans are kept per thread

    # ---- what comes in
    def read(self, lines) -> None:
        for line in lines:
            try:
                cmd = json.loads(line)
            except ValueError:
                continue
            what = cmd.get("cmd")
            if what == "interrupt":                  # at once: the main loop is busy with the sentence
                if cmd.get("svuota"):
                    while not self.sentences.empty():
                        self.sentences.get_nowait()
                self.interrupt.set()
            elif what == "speak":
                self.sentences.put(cmd)
            elif what == "quit":
                break
            else:
                self.commands.put(cmd)
        self.stop.set()

    def _draw(self) -> None:
        while True:
            self.jobs.get()()

    def _do(self, fn) -> Exception | None:
        done, err = threading.Event(), [None]

        def run() -> None:
            try:
                fn()
            except Exception as e:                   # noqa: BLE001 (told to the person)
                err[0] = e
            finally:
                done.set()
        self.jobs.put(run)
        done.wait()
        return err[0]

    # ---- the commands
    def handle(self, cmd: dict) -> None:
        what = cmd.get("cmd")
        if what in ("frames", "stream"):
            sink = self.client if what == "frames" else self.phone
            sink.connect(cmd.get("port") or 0) if cmd.get("on") else sink.close()
            emit(what, on=sink.on)
        elif what == "persona":
            self.persona(str(cmd.get("dir") or ""))
        elif what == "prepare":
            emit("prepare_failed", id=cmd.get("id"), message="this engine draws from the photo: there is no video to prepare")

    def persona(self, folder: str) -> None:
        import cv2
        path = os.path.join(folder, "poster.jpg")
        img = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR) if os.path.isfile(path) else None
        if img is None:
            emit("error", message="this avatar has no photo to draw from")
            return
        photo = fitted(img, HEIGHT)
        err = self._do(lambda: self.engine.persona(photo))
        if err is not None:
            log(f"persona: {type(err).__name__}: {err}")
            emit("error", message=str(err) or type(err).__name__)
            return
        self._do(self._warm)                         # the first drawing prepares the GPU: better now than at the first sentence
        self.photo = self.rest = photo
        emit("persona_ready", clip="poster.jpg", frames=1)

    def _warm(self) -> None:
        import wave
        path = f"warm-{uuid.uuid4().hex[:8]}.wav"
        try:
            with wave.open(path, "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(16000)
                w.writeframes(bytes(2 * 16000))
            for _ in self.engine.frames(path):
                pass
        finally:
            if os.path.exists(path):
                os.remove(path)

    def send(self, img) -> None:
        if not (self.client.on or self.phone.on):
            return
        import cv2
        img = fitted(img, HEIGHT)
        h, w = img.shape[:2]
        data = HEADER.pack(MAGIC, w, h) + cv2.cvtColor(np.ascontiguousarray(img), cv2.COLOR_BGR2YUV_I420).tobytes()
        self.client.push(data)
        self.phone.push(data)

    def speak(self, cmd: dict) -> None:
        if self.photo is None:
            emit("error", message="no avatar is loaded")
            emit("idle")
            return
        self.interrupt.clear()
        wav, began = str(cmd.get("wav") or ""), self.clock()
        emit("speaking", wav=os.path.basename(wav))
        frames: "queue.Queue" = queue.Queue(maxsize=0 if self.engine.whole else FPS * AHEAD_S)
        over, gone, err = threading.Event(), threading.Event(), [None]

        def draw() -> None:
            try:
                for img in self.engine.frames(wav):
                    while not (gone.is_set() or self.stop.is_set()):
                        try:
                            frames.put(img, timeout=0.2)
                            break
                        except queue.Full:
                            continue
                    if gone.is_set() or self.stop.is_set():
                        return
            except Exception as e:                   # noqa: BLE001
                err[0] = e
                log(f"speak: {type(e).__name__}: {e}")
            finally:
                over.set()
        self.jobs.put(draw)
        cut = lambda: self.interrupt.is_set() or self.stop.is_set()  # noqa: E731
        while not cut() and not over.is_set() and (self.engine.whole or frames.qsize() < BATCH):      # the photo stays on the screen meanwhile
            self.send(self.rest)
            over.wait(1.0 / FPS)
        shown = 0
        if not cut():
            if frames.empty():
                emit("error", message=f"the sentence could not be drawn: {err[0]}")
            if not cmd.get("mute"):
                self.player(wav)                     # drawn or not, the voice is heard
            emit("playing", wav=os.path.basename(wav), preparazione_s=round(self.clock() - began, 3))
            start, taken, last = self.clock(), 0, self.rest
            while not cut():
                while taken <= shown and not frames.empty():      # a late frame is dropped: the picture follows the voice
                    last, taken = frames.get_nowait(), taken + 1
                if taken <= shown and over.is_set() and frames.empty():
                    break
                self.send(last)
                shown += 1
                wait = start + shown / FPS - self.clock()
                if wait > 0:
                    self.interrupt.wait(wait)
        gone.set()
        if self.interrupt.is_set():
            hush()
            emit("interrupted", frames=shown)
        emit("idle")

    # ---- the loop
    def run(self) -> None:
        while not self.stop.is_set():
            try:
                while True:
                    self.handle(self.commands.get_nowait())
            except queue.Empty:
                pass
            try:
                self.speak(self.sentences.get(timeout=1.0 / FPS))
                continue
            except queue.Empty:
                pass
            if self.rest is not None:
                self.send(self.rest)


def main(argv=None) -> int:
    global _out
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", required=True, choices=sorted(ENGINES))
    ap.add_argument("--engine-dir", required=True)
    args = ap.parse_args(argv)
    _out, sys.stdout = sys.stdout, sys.stderr
    sys.path.append(os.path.dirname(os.path.abspath(__file__)))
    import preload
    preload.load()
    try:
        worker = Worker(ENGINES[args.engine](args.engine_dir))
    except Exception as e:                           # noqa: BLE001
        emit("error", message=f"the engine did not load: {type(e).__name__}: {e}")
        return 1
    threading.Thread(target=worker.read, args=(sys.stdin,), daemon=True).start()
    emit("ready")
    worker.run()
    return 0


if __name__ == "__main__":
    code = main()
    sys.stderr.flush()
    os._exit(code)                                   # the drawing thread may be in the middle of a sentence
