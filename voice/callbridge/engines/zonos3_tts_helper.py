#!/usr/bin/env python3
"""Helper TTS ZONOS3-Mini: the model's native ggml/CUDA server (tts-venvs/zonos3/bin, built by tools/windows/build_zonos3.ps1), started lean:
one synthesis at a time, one audio decoder, no voices of its own (each request carries its voice inline, see zonos3_voices.py), so the reference
and speaker encoders never load while it speaks.

Protocol (the other helpers' one): stdin {"text","voice","lang","speed","stream","style"}\\n | {"cmd":"quit"}\\n; stdout [u32 LE count]
[u32 LE sample_rate][count * f32 LE], a stream closed by [0xFFFFFFFF][0]; count 0 = error, its reason on stderr ("sintesi fallita: ...").
`style`: the line's control doses (zonos3_controls.json ids: happy, pace...), on top of the voice's own. The speed is the engine's own
(ZONOS3_SPEED, applied to the audio with the pitch kept), not the request's: the shared one is tuned for another engine's natural pace.

Weights: Zyphra/ZONOS3-Mini (its gguf folder) in <models folder>/tts/zonos3-mini. Environment: BASALT_VOICE_MODELS_DIR (the weights, and the
person's voices in tts/zonos3-voices), TTS_DEVICE (cuda | cpu),
ZONOS3_DECODER (light | full), ZONOS3_SPEED. The server is tied to this process (a kill-on-close job), so it ends with it.
"""
from __future__ import annotations

import http.client
import importlib.util
import json
import os
import re
import struct
import subprocess
import sys
import threading

import numpy as np

import helper_models
import zonos3_voices as zv

_BINARY_OUT = sys.stdout.buffer
sys.stdout = sys.stderr
_END = 0xFFFFFFFF
_DECODERS = {"light": "zac-keep2.gguf", "full": "zac.gguf"}
_HERE = os.path.dirname(os.path.abspath(__file__))


def log(msg: str) -> None:
    print(f"[zonos3] {msg}", file=sys.stderr, flush=True)


def _block(pcm: np.ndarray, rate: int) -> None:
    pcm = np.ascontiguousarray(pcm, dtype="<f4")
    _BINARY_OUT.write(struct.pack("<II", len(pcm), rate) + pcm.tobytes())
    _BINARY_OUT.flush()


def _error(why: str) -> None:
    log(f"sintesi fallita: {why}")
    _BINARY_OUT.write(struct.pack("<II", 0, 0))
    _BINARY_OUT.flush()


def _contain(proc) -> None:
    """The server joins a kill-on-close job held by this process (serve/util/winjob.py, loaded from its file: this is not the server's Python)."""
    path = os.path.join(_HERE, "..", "..", "..", "serve", "util", "winjob.py")
    try:
        spec = importlib.util.spec_from_file_location("_basalt_winjob", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        if not mod.contain(proc):
            log("the server is not tied to the helper (no job object): it is ended on exit only")
    except (OSError, ImportError, AttributeError) as e:
        log(f"winjob not loaded ({e})")


class Server:
    def __init__(self) -> None:
        self.model = helper_models.require("zonos3-mini")
        self.voices = zv.own_dir(os.environ.get("BASALT_VOICE_MODELS_DIR", ""))
        self.proc: subprocess.Popen | None = None
        self.port = 0

    def ensure(self) -> int:
        if self.proc is not None and self.proc.poll() is None:
            return self.port
        bin_dir = os.path.join(sys.prefix, "bin")
        exe = os.path.join(bin_dir, "zonos3-server.exe" if os.name == "nt" else "zonos3-server")
        if not os.path.isfile(exe):
            raise RuntimeError(f"the ZONOS3-Mini server is not installed ({exe}): run tools/windows/build_zonos3.ps1")
        decoder = os.path.join(self.model, "gguf", _DECODERS.get(os.environ.get("ZONOS3_DECODER", "light"), _DECODERS["light"]))
        cuda = os.environ.get("CUDA_PATH", "")
        path = [bin_dir] + [os.path.join(cuda, d) for d in (os.path.join("bin", "x64"), "bin") if cuda]
        env = dict(os.environ, PATH=os.pathsep.join(path + [os.environ.get("PATH", "")]))
        gpu = "--cpu" if os.environ.get("TTS_DEVICE", "cuda") == "cpu" else "--gpu"
        args = [exe, os.path.join(self.model, "gguf", "backbone-ptq.gguf"), gpu, "--host", "127.0.0.1", "--port", "0", "--zac", decoder,
                "--batch", "1", "--zac-threads", "1", "--tts-default-voices-dir", ""]
        log("starting the server: " + " ".join(os.path.basename(a) if os.sep in a else a for a in args))
        kw = {"creationflags": subprocess.CREATE_NO_WINDOW} if hasattr(subprocess, "CREATE_NO_WINDOW") else {}
        self.proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, cwd=bin_dir, **kw)
        _contain(self.proc)
        ready = threading.Event()

        def read(proc=self.proc):
            for raw in proc.stdout:
                line = raw.decode("utf-8", "replace").rstrip()
                m = re.search(r"listening on http://127\.0\.0\.1:(\d+)", line)
                if m and not ready.is_set():
                    self.port = int(m.group(1))
                    ready.set()
                if line:
                    log(line[:300])
            ready.set()
        threading.Thread(target=read, daemon=True, name="zonos3-server-out").start()
        if not ready.wait(300) or not self.port or self.proc.poll() is not None:
            self.stop()
            raise RuntimeError("the ZONOS3-Mini server did not start (see the log above)")
        log(f"server ready on port {self.port}")
        return self.port

    def stop(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            self.proc.kill()
        self.proc, self.port = None, 0

    def generate(self, req: dict):
        """Yields the request's audio as float32 chunks at 44.1 kHz, as the server streams it."""
        voice = zv.find(req.get("voice") or "", self.model, self.voices)
        spk = zv.speaker(voice, self.model, self.voices)
        body = zv.request(req["text"], req.get("lang") or "it", spk, req.get("style"))
        port = self.ensure()
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=300)
        try:
            conn.request("POST", "/v2/generate", body=json.dumps(body), headers={"Content-Type": "application/json"})
            r = conn.getresponse()
            if r.status != 200:
                raise RuntimeError(f"server {r.status}: {r.read()[:400].decode('utf-8', 'replace')}")
            rest = b""
            while True:
                part = r.read1(65536)
                if not part:
                    break
                rest += part
                n = len(rest) // 4 * 4
                if n:
                    yield np.frombuffer(rest[:n], dtype="<f4").copy()
                    rest = rest[n:]
        finally:
            conn.close()


def _speed() -> float:
    try:
        return min(max(float(os.environ.get("ZONOS3_SPEED", "1.0")), 0.5), 2.0)
    except ValueError:
        return 1.0


def main() -> int:
    server = Server()
    speed = _speed()
    try:
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            try:
                req = json.loads(line)
            except json.JSONDecodeError:
                _error("richiesta non JSON")
                continue
            if req.get("cmd") == "quit":
                return 0
            if not (req.get("text") or "").strip():
                _error("testo vuoto")
                continue
            stream = bool(req.get("stream"))
            stretch = zv.Stretch(zv.RATE, speed)
            parts = []
            try:
                for chunk in server.generate(req):
                    out = stretch.feed(chunk)
                    if not len(out):
                        continue
                    if stream:
                        _block(out, zv.RATE)
                    else:
                        parts.append(out)
                tail = stretch.flush()
            except (zv.VoiceError, RuntimeError, OSError, ValueError) as e:
                _error(f"{type(e).__name__}: {e}")
                continue
            if stream:
                if len(tail):
                    _block(tail, zv.RATE)
                _BINARY_OUT.write(struct.pack("<II", _END, 0))
                _BINARY_OUT.flush()
            else:
                _block(np.concatenate(parts + [tail]) if parts or len(tail) else np.zeros(1, np.float32), zv.RATE)
    finally:
        server.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
