"""The siren on this PC: the master volume to the top and a two-tone sound played on the default output (Windows).

`Volume` reads and sets the volume and the mute of the default output through the Windows audio endpoint, and puts both back at `restore`."""
from __future__ import annotations

import math
import struct
import subprocess
import sys
import tempfile
import threading
import wave
from pathlib import Path

RATE = 22050
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_CS = r"""
using System.Runtime.InteropServices;
[Guid("5CDF2C82-841E-4546-9722-0CF74078229A"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IAudioEndpointVolume { int f(); int g(); int h(); int i(); int SetMasterVolumeLevelScalar(float level, System.Guid ctx); int j(); int GetMasterVolumeLevelScalar(out float level); int k(); int l(); int m(); int n(); int SetMute([MarshalAs(UnmanagedType.Bool)] bool mute, System.Guid ctx); int GetMute(out bool mute); }
[Guid("D666063F-1587-4E43-81F1-B948E807363F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IMMDevice { int Activate(ref System.Guid id, int clsCtx, int activationParams, out IAudioEndpointVolume aev); }
[Guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IMMDeviceEnumerator { int f(); int GetDefaultAudioEndpoint(int dataFlow, int role, out IMMDevice endpoint); }
[ComImport, Guid("BCDE0395-E52F-49B1-8D4B-B7D64CD7A9BD")] class MMDeviceEnumeratorComObject { }
public class Audio {
  static IAudioEndpointVolume Vol() { var e = new MMDeviceEnumeratorComObject() as IMMDeviceEnumerator; IMMDevice d; Marshal.ThrowExceptionForHR(e.GetDefaultAudioEndpoint(0, 1, out d)); IAudioEndpointVolume v; var g = typeof(IAudioEndpointVolume).GUID; Marshal.ThrowExceptionForHR(d.Activate(ref g, 23, 0, out v)); return v; }
  public static float Level { get { float f; Marshal.ThrowExceptionForHR(Vol().GetMasterVolumeLevelScalar(out f)); return f; } set { Marshal.ThrowExceptionForHR(Vol().SetMasterVolumeLevelScalar(value, System.Guid.Empty)); } }
  public static bool Muted { get { bool m; Marshal.ThrowExceptionForHR(Vol().GetMute(out m)); return m; } set { Marshal.ThrowExceptionForHR(Vol().SetMute(value, System.Guid.Empty)); } }
}
"""


def _need_windows() -> None:
    if sys.platform != "win32":
        raise NotImplementedError("the siren and the volume control are written for Windows only")


def _powershell(script: str) -> str:
    out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", f"Add-Type -TypeDefinition @'\n{_CS}\n'@\n{script}"],
                         capture_output=True, text=True, timeout=60, creationflags=_NO_WINDOW)
    if out.returncode != 0:
        raise RuntimeError(f"the volume could not be read or set: {out.stderr.strip()[:300]}")
    return out.stdout.strip()


class Volume:
    """The default output's volume (0 to 1) and mute."""

    def get(self) -> tuple:
        _need_windows()
        level, muted = _powershell("[string]::Format([Globalization.CultureInfo]::InvariantCulture, '{0} {1}', [Audio]::Level, [Audio]::Muted)").split()
        return float(level), muted.lower() == "true"

    def set(self, level: float, muted: bool) -> None:
        _need_windows()
        _powershell(f"[Audio]::Muted = ${str(bool(muted)).lower()}; [Audio]::Level = {max(0.0, min(1.0, level)):.3f}")


def make_siren(path: Path, seconds: float = 6.0) -> Path:
    """A two-tone siren written as a WAV file: a pitch that swings between 600 and 1400 Hz twice a second."""
    path.parent.mkdir(parents=True, exist_ok=True)
    frames = bytearray()
    phase = 0.0
    for n in range(int(RATE * seconds)):
        t = n / RATE
        freq = 1000 + 400 * math.sin(2 * math.pi * 2.0 * t)
        phase += 2 * math.pi * freq / RATE
        frames += struct.pack("<h", int(32000 * math.copysign(min(1.0, abs(math.sin(phase)) * 1.4), math.sin(phase))))
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(bytes(frames))
    return path


class Siren:
    """Plays the siren in bursts or without end; `stop` silences it at once."""

    def __init__(self, folder: Path | str | None = None) -> None:
        self._file = Path(folder or tempfile.gettempdir()) / "tadamoo-siren.wav"          # written the first time it plays
        self._lock = threading.Lock()

    def start(self, loop: bool = True) -> None:
        _need_windows()
        import winsound
        if not self._file.exists():
            make_siren(self._file)
        flags = winsound.SND_FILENAME | winsound.SND_ASYNC | (winsound.SND_LOOP if loop else 0)
        with self._lock:
            winsound.PlaySound(str(self._file), flags)

    def stop(self) -> None:
        if sys.platform == "win32":
            import winsound
            with self._lock:
                winsound.PlaySound(None, 0)
