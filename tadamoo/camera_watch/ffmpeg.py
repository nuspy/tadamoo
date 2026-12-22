"""Where ffmpeg is, and how the watch starts it."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from typing import List, Sequence

QUIET = ["-hide_banner", "-loglevel", "error", "-nostdin"]
RTSP = ["-rtsp_transport", "tcp", "-timeout", "10000000"]      # TCP, and 10 s without data is a lost stream (microseconds)


def binary(name: str = "ffmpeg") -> str:
    found = os.environ.get("TADAMOO_FFMPEG") if name == "ffmpeg" else None
    found = found or shutil.which(name)
    if not found:
        raise FileNotFoundError(f"{name} is not installed or not on the PATH (set TADAMOO_FFMPEG to the ffmpeg file)")
    return found


def popen(args: Sequence[str], **kw) -> subprocess.Popen:
    """ffmpeg with `args`, no console window; stdout is a pipe unless `kw` says otherwise."""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    kw.setdefault("stdout", subprocess.PIPE)
    kw.setdefault("stderr", subprocess.DEVNULL)
    return subprocess.Popen([binary(), *QUIET, *args], creationflags=flags, **kw)


def jpeg(url: str, timeout_s: float = 20.0) -> bytes:
    """One picture of the stream as JPEG; raises when nothing comes."""
    args: List[str] = [*RTSP, "-i", url, "-frames:v", "1", "-f", "image2pipe", "-vcodec", "mjpeg", "-q:v", "3", "-"]
    p = popen(args)
    try:
        out, _ = p.communicate(timeout=timeout_s)
    except subprocess.TimeoutExpired:
        p.kill()
        p.communicate()
        raise TimeoutError("the camera did not answer in time")
    if not out:
        raise ConnectionError("the camera sent no picture")
    return out


def probe_size(url: str, timeout_s: float = 30.0) -> tuple:
    """(width, height) of the stream's video."""
    import json
    out = subprocess.run([binary("ffprobe"), "-v", "error", *RTSP, "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "json", url],
                         capture_output=True, timeout=timeout_s, check=True).stdout
    s = json.loads(out)["streams"][0]
    return int(s["width"]), int(s["height"])
