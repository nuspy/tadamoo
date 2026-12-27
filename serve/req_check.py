"""Which requirements of a file are not met in the Python that runs this, so that an update installs only those.

    python -m serve.req_check voice/requirements.txt --out missing.txt

pip alone is not enough: kokoro-onnx asks for "onnxruntime", and with a graphics card its place is taken by onnxruntime-gpu or onnxruntime-directml, so pip would download
the plain one at every update and the setup would take both out and put the right one back. Exit code 0 when the check was made; the file then lists what is missing (empty: nothing)."""
from __future__ import annotations

import argparse
import sys
from importlib import metadata

try:
    from packaging.requirements import Requirement
    from packaging.utils import canonicalize_name
except ImportError:                                                                  # every environment made by the setup has pip
    from pip._vendor.packaging.requirements import Requirement
    from pip._vendor.packaging.utils import canonicalize_name

STAND_INS = {"onnxruntime": ("onnxruntime-gpu", "onnxruntime-directml")}


def _installed(name: str):
    for n in (name, *STAND_INS.get(canonicalize_name(name), ())):
        try:
            return metadata.distribution(n)
        except metadata.PackageNotFoundError:
            continue
    return None


def met(req: Requirement, extra: str = "", seen: set | None = None) -> bool:
    """The requirement is installed in a version it accepts, and so is everything it needs."""
    seen = set() if seen is None else seen
    if req.marker and not req.marker.evaluate({"extra": extra}):
        return True
    key = (canonicalize_name(req.name), str(req.specifier), tuple(sorted(req.extras)))
    if key in seen:
        return True
    seen.add(key)
    dist = _installed(req.name)
    if dist is None or not req.specifier.contains(dist.version, prereleases=True):
        return False
    needs = [Requirement(r) for r in dist.requires or []]
    return all(met(r, e, seen) for e in ("", *req.extras) for r in needs)


def missing(text: str) -> list[str]:
    out = []
    for raw in text.splitlines():
        line = raw.split(" #")[0].strip()
        if not line or line.startswith("#"):
            continue
        if not met(Requirement(line)):
            out.append(line)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m serve.req_check", description=__doc__.split("\n")[0])
    ap.add_argument("file")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    with open(a.file, encoding="utf-8-sig") as fh:
        lines = missing(fh.read())
    with open(a.out, "w", encoding="utf-8") as fh:
        fh.write("".join(x + "\n" for x in lines))
    print("missing: " + (", ".join(lines) or "nothing"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
