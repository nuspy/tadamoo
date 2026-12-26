"""Pack a Strata built for TaDaMoo (branch `tadamoo` of nuspy/Strata-GUI) into the zip the Loader installs (Models, RTX 30/40, Install).

  python tools/strata/package.py --strata C:/src/strata --build build/cuda130 --qwen4 build/cuda130q4 --cuda C:/cuda/13.0.2 --out dist/TaDaMoo-Strata.zip

The zip holds strata.exe and the other model programs, qwen4/strata.exe (the same program compiled for Qwen4-35B-A3B), the CUDA and
Visual C++ libraries they load, Strata's Python server, its licence, and SOURCE.txt (the commit it was built from). The commit must be
clean, so what is published can be built again from the source it names."""
from __future__ import annotations

import argparse
import hashlib
import subprocess
import sys
import zipfile
from pathlib import Path

PROGRAMS = ("strata", "strata-q36", "strata-dsv41", "strata-vision", "strata-device", "strata-gguf", "strata-dequant", "strata-plan")
REQUIRED = ("strata", "strata-q36")
CUDA_DLLS = ("cublas64_*.dll", "cublasLt64_*.dll", "cudart64_*.dll")
VC_DLLS = ("vcruntime140.dll", "vcruntime140_1.dll", "msvcp140.dll")
TREE = ("serve", "strata_control", "strata_cli", "tools", "data")
SKIP = {"__pycache__", "tests", ".git", "webtest"}
# what installs and prepares a model (Qwen4-35B-A3B's dense half is converted once), and the tokenizer files it ships
EXTRA = ("setup.py", "strata.py", "requirements.txt", "tests/data/qwen4")
BINARY = {".exe", ".dll"}


def files(a) -> list[tuple[Path, str]]:
    root, out = Path(a.strata), []
    build = root / a.build
    for name in PROGRAMS:
        exe = build / f"{name}.exe"
        if exe.is_file():
            out.append((exe, exe.name))
        elif name in REQUIRED:
            sys.exit(f"{exe} is missing: build Strata first")
    if a.qwen4:
        exe = root / a.qwen4 / "strata.exe"
        if not exe.is_file():
            sys.exit(f"{exe} is missing: build it with -DSTRATA_GEOMETRY=q4_lite")
        out.append((exe, "qwen4/strata.exe"))
    dlls = Path(a.cuda) / "bin" / "x64"
    for pattern in CUDA_DLLS:
        got = sorted(dlls.glob(pattern))
        if not got:
            sys.exit(f"{pattern} is not in {dlls}")
        out += [(f, f.name) for f in got]
    out += [(Path(a.system) / n, n) for n in VC_DLLS]
    for name in TREE:
        for f in sorted((root / "terminal" / name).rglob("*")):
            rel = f.relative_to(root / "terminal")
            if f.is_file() and not SKIP & set(rel.parts) and not f.name.startswith("test_") and f.suffix not in (".pyc", ".bak"):
                out.append((f, rel.as_posix()))
    for name in EXTRA:
        src = root / "terminal" / name
        found = sorted(f for f in src.rglob("*") if f.is_file()) if src.is_dir() else [src]
        out += [(f, f.relative_to(root / "terminal").as_posix()) for f in found]
    out.append((root / "LICENSE", "LICENSE-Strata.txt"))
    out += [(f, f"notices/{f.name}") for f in sorted((root / "notices").glob("*.txt"))]
    cuda_licence = Path(a.cuda) / "LICENSE"
    if cuda_licence.is_file():
        out.append((cuda_licence, "LICENSE-CUDA.txt"))
    return out


def commit(root: str) -> str:
    def git(*args):
        return subprocess.run(["git", "-C", root, *args], capture_output=True, text=True, check=True).stdout.strip()
    if git("status", "--porcelain"):
        sys.exit(f"{root}: commit the changes first (the package names the commit it was built from)")
    return git("rev-parse", "HEAD")


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--strata", required=True, help="Strata's source folder")
    p.add_argument("--build", required=True, help="the build folder, under --strata")
    p.add_argument("--qwen4", default="", help="the build folder of the Qwen4-35B-A3B program, under --strata")
    p.add_argument("--cuda", required=True, help="the CUDA toolkit folder (its bin/x64 has the libraries)")
    p.add_argument("--system", default="C:/Windows/System32", help="where the Visual C++ runtime is")
    p.add_argument("--out", required=True)
    a = p.parse_args()
    head = commit(a.strata)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    todo = files(a)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for f, to in todo:
            z.write(f, to)
        z.writestr("SOURCE.txt", f"Strata for TaDaMoo\nsource: https://github.com/nuspy/Strata-GUI, branch tadamoo\ncommit: {head}\n"
                                 "upstream: https://github.com/Niko1221/Strata (MIT)\n")
    h = hashlib.sha256()
    with open(out, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    Path(str(out) + ".sha256").write_text(f"{h.hexdigest()}  {out.name}\n", encoding="utf-8")
    print(f"{out}: {len(todo)} files, {out.stat().st_size >> 20} MiB, sha256 {h.hexdigest()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
