"""The compiled part of an engine, downloaded instead of built: `python -m serve.native_fetch ENV BACKEND FOLDER` takes the archive that voice/engines/native.json names for
this platform and backend, checks its size and SHA-256, and unpacks it flat into FOLDER (the engine's bin folder). A PC with no compiler gets ZONOS3's server this way."""
from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path
from typing import Optional

MANIFEST = Path(__file__).resolve().parent.parent / "voice" / "engines" / "native.json"
HOSTS = ("github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com")


def platform_key() -> str:
    return "windows" if os.name == "nt" else "macos" if sys.platform == "darwin" else "linux"


def entry(env: str, backend: str, platform: str = "") -> Optional[dict]:
    """The archive that holds `env`'s compiled part for this platform and backend, or None where none is published."""
    try:
        data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return ((data.get(env) or {}).get(platform or platform_key()) or {}).get(backend)


def fetch(env: str, backend: str, folder: str, say=print) -> None:
    e = entry(env, backend)
    if e is None:
        raise RuntimeError(f"no compiled {env} is published for {platform_key()} / {backend}")
    url = e["url"]
    host = url.split("/")[2]
    if host not in HOSTS:
        raise RuntimeError(f"{host} is not a host the compiled parts are taken from")
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(suffix=".zip", dir=folder)
    os.close(fd)
    try:
        say(f"[{env}] downloading {url.rsplit('/', 1)[-1]} ({e['size'] / 1e6:.0f} MB)")
        digest, done, last = hashlib.sha256(), 0, 0
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "TaDaMoo"}), timeout=60) as r, open(tmp, "wb") as out:
            while True:
                block = r.read(1 << 20)
                if not block:
                    break
                out.write(block)
                digest.update(block)
                done += len(block)
                if done - last >= 32 << 20:
                    last = done
                    say(f"[{env}] {done / 1e6:.0f} of {e['size'] / 1e6:.0f} MB")
        if done != e["size"] or digest.hexdigest() != e["sha256"]:
            raise RuntimeError(f"the archive of {env} is not the one published (size {done}, expected {e['size']}; SHA-256 {digest.hexdigest()})")
        with zipfile.ZipFile(tmp) as z:
            for name in z.namelist():
                base = os.path.basename(name)
                if not base or name.endswith("/") or ".." in name:
                    continue
                with z.open(name) as src, open(os.path.join(folder, base), "wb") as dst:
                    dst.write(src.read())
        say(f"[{env}] unpacked in {folder}")
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 3:
        print("usage: python -m serve.native_fetch ENV BACKEND FOLDER", file=sys.stderr)
        return 2
    try:
        fetch(*args)
    except Exception as e:                                       # noqa: BLE001 (told, with the reason, to the job that runs this)
        print(f"native_fetch: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
