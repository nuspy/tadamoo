"""python move_verified.py <source> <destination folder>: copies the file in chunks hashing what it reads, reads the copy back and hashes it, and removes the source
only when both hashes and sizes are the same."""
import hashlib
import os
import sys
import time
from pathlib import Path

CHUNK = 16 * 1024 * 1024


def main(src: str, dst_dir: str) -> int:
    src_p, dst_p = Path(src), Path(dst_dir) / Path(src).name
    dst_p.parent.mkdir(parents=True, exist_ok=True)
    if dst_p.exists():
        print("destination exists, not overwriting:", dst_p)
        return 2
    size, h1, t0 = src_p.stat().st_size, hashlib.sha256(), time.time()
    with open(src_p, "rb") as a, open(dst_p, "wb") as b:
        done = 0
        while True:
            block = a.read(CHUNK)
            if not block:
                break
            h1.update(block)
            b.write(block)
            done += len(block)
            if done % (CHUNK * 64) < CHUNK:
                print(f"  {done / 1e9:.1f} / {size / 1e9:.1f} GB  {time.time() - t0:.0f}s", flush=True)
        b.flush()
        os.fsync(b.fileno())
    h2 = hashlib.sha256()
    with open(dst_p, "rb") as f:
        for block in iter(lambda: f.read(CHUNK), b""):
            h2.update(block)
    ok = dst_p.stat().st_size == size and h1.hexdigest() == h2.hexdigest()
    print(f"{src_p.name}: size {size}, sha256 source {h1.hexdigest()[:16]} copy {h2.hexdigest()[:16]} -> {'SAME' if ok else 'DIFFERENT'}", flush=True)
    if not ok:
        dst_p.unlink()
        return 1
    src_p.unlink()
    print("source removed:", src_p, flush=True)
    return 0


if __name__ == "__main__":
    rc = 0
    for s in sys.argv[1:-1]:
        rc |= main(s, sys.argv[-1])
    sys.exit(rc)
