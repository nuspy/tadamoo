"""Packs the darkweb package (github.com/nuspy/Darkweb-agent) for TaDaMoo's Install button: the same bytes for the same sources, so that its SHA-256 can be kept in serve/components.py.

    python tools/pack_darkweb.py REPOSITORY OUT.zip      packs the committed tree and prints the SHA-256
"""
import hashlib
import subprocess
import sys
import zipfile


def pack(repo: str, out: str) -> str:
    def git(*args: str) -> bytes:
        return subprocess.run(["git", "-C", repo, *args], check=True, stdout=subprocess.PIPE).stdout
    names = [n for n in git("ls-tree", "-r", "--name-only", "HEAD").decode("utf-8").splitlines()
             if n.startswith(("src/darkweb/", "licenses/")) or n in ("LICENSE", "NOTICE.md")]
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:                       # stored: the bytes do not depend on the version of zlib
        for name in sorted(names):
            entry = zipfile.ZipInfo("darkweb/" + name.removeprefix("src/darkweb/"), (2026, 1, 1, 0, 0, 0))
            entry.create_system, entry.external_attr = 3, 0o644 << 16
            z.writestr(entry, git("show", f"HEAD:{name}"))
    with open(out, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    print(pack(sys.argv[1], sys.argv[2]))
