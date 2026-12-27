"""The compiled libraries the avatar workers use later, imported while the process has one thread.

On Windows a DLL loaded on one thread while another waits on stdin can stop for good, and librosa and scipy load theirs at the first use."""
import importlib

LATER = ("scipy.interpolate", "scipy.signal", "scipy.fft", "scipy.fftpack", "scipy.ndimage", "scipy.spatial", "scipy.io.wavfile", "soxr", "soundfile", "sounddevice", "numba",
         "librosa", "librosa.core", "librosa.core.audio", "librosa.core.spectrum", "librosa.filters", "librosa.util", "librosa.effects", "librosa.feature")


def load() -> list:
    """The names that are not there, which is no error here: who needs one says so."""
    missing = []
    for name in LATER:
        try:
            importlib.import_module(name)
        except Exception:                            # noqa: BLE001 (sounddevice raises OSError without PortAudio)
            missing.append(name)
    return missing
