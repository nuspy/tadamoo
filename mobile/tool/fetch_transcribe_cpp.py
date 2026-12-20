"""Fetches transcribe.cpp (MIT, ggml speech recognition) at the revision the Android app is built with, into third_party/transcribe.cpp, which git ignores.
The app's native build (android/app/src/main/cpp) compiles it into libbasalt_nano_stt.so. Run it once before `flutter build apk`."""
import subprocess
import sys
from pathlib import Path

URL = "https://github.com/handy-computer/transcribe.cpp.git"
REVISION = "fcdf11ce393741db1bf7a84c9d3b6d74c6684866"
TARGET = Path(__file__).resolve().parents[2] / "third_party" / "transcribe.cpp"


def git(*args, cwd=None):
    subprocess.run(["git", *args], cwd=cwd, check=True)


if (TARGET / ".git").is_dir():
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=TARGET, capture_output=True, text=True, check=True).stdout.strip()
    if head == REVISION:
        sys.exit(0)
else:
    TARGET.mkdir(parents=True, exist_ok=True)
    git("init", "-q", cwd=TARGET)
    git("remote", "add", "origin", URL, cwd=TARGET)
git("fetch", "--depth", "1", "origin", REVISION, cwd=TARGET)
git("checkout", "-q", "FETCH_HEAD", cwd=TARGET)
git("submodule", "update", "--init", "--recursive", "--depth", "1", cwd=TARGET)
