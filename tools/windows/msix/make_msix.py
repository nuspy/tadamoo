"""Makes the Microsoft Store package of TaDaMoo from a stage folder of compile_and_package.ps1 (docs/microsoft-store.md).

    python tools/windows/msix/make_msix.py --stage dist/stage-harness/TaDaMoo [--out dist/msix] [--no-pack]

The package is not signed: Microsoft signs it when it is published. The identity is tools/windows/msix/identity.json, to be filled with the values Partner Center gives.
Nothing outside --out is written, and the stage folder is only read."""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
# what of the stage folder is only for building the program or for the ordinary setup; all the rest goes in, because the program reads its own files in many places
LEAVE = ("src", "include", "cmake", "deploy", "android", "esp32", "setup", "logs", "third_party", "build", "build-win")
DROP = ("addons/tor", "tools/windows/*.obj", "tools/windows/*_test.exe", "tools/windows/*_probe.exe", "tools/windows/desktop/publish/TaDaMooSetup*", "tools/windows/desktop/publish/TaDaMooInstaller*", "tools/windows/desktop/publish/TaDaMooSupervisor*",
        "tools/windows/desktop/publish/TaDaMooTray*", "serve/tests", "voice/tests", "voice/venv")
LOGOS = {"StoreLogo": (50, 50), "Square44x44Logo": (44, 44), "Square150x150Logo": (150, 150), "Wide310x150Logo": (310, 150)}
SCALES = (100, 200, 400)


def package_version(version: dict) -> str:
    """Four numbers, the last one 0: the Store keeps it for itself."""
    return f"{int(version['version'])}.{int(version['subversion'])}.{int(version.get('patch') or 0)}.0"


def manifest(template: str, identity: dict, version: str) -> str:
    for key in ("name", "publisher", "publisher_display_name", "display_name"):
        if not str(identity.get(key) or "").strip():
            raise SystemExit(f"identity.json: '{key}' is empty")
    if not re.fullmatch(r"[A-Za-z0-9.-]{3,50}", identity["name"]):
        raise SystemExit("identity.json: 'name' takes 3 to 50 letters, digits, dots and dashes, as Partner Center shows it")
    if not identity["publisher"].startswith("CN="):
        raise SystemExit("identity.json: 'publisher' starts with CN=, as Partner Center shows it")
    out = template
    for key, value in {**identity, "version": version}.items():
        out = out.replace("{" + key + "}", escape(str(value), {'"': "&quot;"}))
    return out


def run(argv: list, **kw) -> None:
    done = subprocess.run([str(a) for a in argv], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", **kw)
    if done.returncode:
        raise SystemExit(f"{Path(str(argv[0])).name} failed ({done.returncode}):\n" + "\n".join((done.stdout or "").splitlines()[-25:]))


def makeappx() -> Path:
    kits = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Windows Kits" / "10" / "bin"
    found = sorted(kits.glob("10.*/x64/makeappx.exe"), key=lambda p: [int(n) for n in p.parent.parent.name.split(".")])
    if not found:
        raise SystemExit("makeappx.exe not found: install the Windows SDK")
    return found[-1]


def copy_tree(src: Path, dst: Path, no_dirs: list, no_files: list) -> None:
    """robocopy copies the many small files side by side; its codes under 8 are successes."""
    done = subprocess.run(["robocopy", str(src), str(dst), "/E", "/MT:16", "/R:2", "/W:1", "/NFL", "/NDL", "/NP", "/NJH", "/XD", *map(str, no_dirs), "/XF", *no_files],
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if done.returncode >= 8:
        raise SystemExit("robocopy failed:\n" + done.stdout.decode("utf-8", "replace")[-1500:])


def copy_program(stage: Path, app: Path, refresh: bool) -> None:
    copy_tree(stage, app, [stage / n for n in LEAVE] + ["__pycache__"], ["*.pyc", "*.pdb"])
    if refresh:                                                       # the tracked files as they are committed now, over the ones of an older stage folder
        wanted = [p.name for p in stage.iterdir() if p.name not in LEAVE and p.name != "VERSION" and subprocess.run(["git", "-C", str(ROOT), "cat-file", "-e", f"HEAD:{p.name}"], capture_output=True).returncode == 0]
        tar = subprocess.run(["git", "-C", str(ROOT), "archive", "HEAD", *wanted], stdout=subprocess.PIPE, check=True).stdout
        with tarfile.open(fileobj=BytesIO(tar)) as t:
            t.extractall(app, filter="data")
    for pattern in DROP:
        for p in app.glob(pattern):
            shutil.rmtree(p) if p.is_dir() else p.unlink()
    (app / "store-edition").write_text("The Microsoft Store edition: see tadamoo/edition.py\n", encoding="ascii")


def python_inside(stage: Path, app: Path, work: Path) -> None:
    """A whole Python in `.venv`, where the program looks for it, with nothing pointing outside: python.exe in Scripts finds its library in the folder above it."""
    uv = Path(sys.executable).with_name("uv.exe")
    uv = uv if uv.is_file() else Path(shutil.which("uv") or "")
    if not uv.is_file():
        raise SystemExit("uv not found: pip install -r requirements.txt")
    pythons = work / "python"
    run([uv, "python", "install", "3.13", "--install-dir", pythons, "--no-bin", "--no-registry"])
    base = next(p for p in sorted(pythons.glob("cpython-3.13.*"), reverse=True) if (p / "python.exe").is_file())
    venv = app / ".venv"
    copy_tree(base, venv, [base / "Lib" / "test", base / "Lib" / "idlelib", base / "include", base / "libs", base / "Scripts", "__pycache__"], ["*.pdb", "EXTERNALLY-MANAGED"])
    scripts = venv / "Scripts"
    shutil.rmtree(scripts, ignore_errors=True)
    scripts.mkdir()
    for f in [p for p in venv.iterdir() if p.suffix.lower() in (".exe", ".dll")]:
        shutil.move(str(f), scripts / f.name)
    wheels = stage / "setup" / "wheels"
    run([uv, "pip", "install", "--python", scripts / "python.exe", "--break-system-packages", "--link-mode", "copy", "--no-index", "--find-links", wheels, "-r", app / "requirements.txt"])
    shutil.rmtree(venv / "Lib/site-packages/docx/templates/default-docx-template", ignore_errors=True)      # an unpacked example nothing opens, with folders named _rels
    # the launchers uv writes hold the path of this build: the program starts modules with python.exe and needs only the real programs
    for f in scripts.glob("*.exe"):
        if f.name.lower() not in ("python.exe", "pythonw.exe", "uv.exe", "uvx.exe"):
            f.unlink()
    run([scripts / "python.exe", "-m", "compileall", "-q", "-j", "0", "--invalidation-mode", "unchecked-hash", "-s", app, app / "serve", app / "tadamoo", venv / "Lib"], env={**os.environ, "PYTHONUTF8": "1"})
    where = subprocess.run([str(scripts / "python.exe"), "-I", "-c", "import sys, numpy, lxml, onnxruntime; print(sys.prefix); print(numpy.__file__)"], capture_output=True, text=True)
    if where.returncode or any(not Path(line).resolve().is_relative_to(venv.resolve()) for line in where.stdout.split("\n") if line.strip()):
        raise SystemExit("the Python inside the package does not stand on its own:\n" + where.stdout + where.stderr)


def logos(app: Path) -> None:
    from PIL import Image
    mark = Image.open(ROOT / "assets" / "tadamoo-mark.png").convert("RGBA")
    out = app / "msix"
    out.mkdir(exist_ok=True)

    def draw(w: int, h: int, name: str, fill: float = 0.8) -> None:
        side = max(1, round(min(w, h) * fill))
        im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        im.alpha_composite(mark.resize((side, side), Image.LANCZOS), ((w - side) // 2, (h - side) // 2))
        im.save(out / name)
    for name, (w, h) in LOGOS.items():
        draw(w, h, f"{name}.png")
        for s in SCALES:
            draw(w * s // 100, h * s // 100, f"{name}.scale-{s}.png")
    for size in (16, 24, 32, 48, 256):                                # the taskbar and the Start menu: no plate behind the icon
        draw(size, size, f"Square44x44Logo.targetsize-{size}.png", 1.0)
        draw(size, size, f"Square44x44Logo.targetsize-{size}_altform-unplated.png", 1.0)


def icon_index(makepri: Path, app: Path, work: Path) -> None:
    """resources.pri: which icon goes with which size. Only the icons are indexed, and every size stays in this one package."""
    root, config = work / "icons", work / "priconfig.xml"
    shutil.rmtree(root, ignore_errors=True)
    shutil.copytree(app / "msix", root / "msix")
    run([makepri, "createconfig", "/cf", config, "/dq", "en-US", "/o"])
    text = config.read_text(encoding="utf-8-sig")
    config.write_text(re.sub(r"<packaging>.*?</packaging>", "", text, flags=re.S), encoding="utf-8")
    run([makepri, "new", "/pr", root, "/cf", config, "/mn", app / "AppxManifest.xml", "/of", app / "resources.pri", "/o"])


def refused(app: Path) -> list:
    """The names a package cannot hold: letters outside ASCII, and folders called _rels, which the package format keeps for itself (makeappx says so only at the end)."""
    return [os.path.relpath(os.path.join(d, n), app) for d, dirs, files in os.walk(app) for n in dirs + files if not n.isascii() or n.lower() == "_rels"]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--stage", type=Path, required=True)
    ap.add_argument("--out", type=Path, default=ROOT / "dist" / "msix")
    ap.add_argument("--identity", type=Path, default=HERE / "identity.json")
    ap.add_argument("--refresh", action="store_true", help="the committed program files over the ones of the stage folder")
    ap.add_argument("--no-pack", action="store_true", help="only the folder, without the .msix")
    a = ap.parse_args()
    stage, out = a.stage.resolve(), a.out.resolve()
    if not (stage / "serve").is_dir() or not (stage / "tools/windows/desktop/publish/TaDaMoo.exe").is_file():
        raise SystemExit(f"{stage} is not a stage folder of compile_and_package.ps1")
    identity = json.loads(a.identity.read_text(encoding="utf-8-sig"))
    version = package_version(json.loads((stage / "VERSION").read_text(encoding="utf-8-sig")))
    text = manifest((HERE / "AppxManifest.template.xml").read_text(encoding="utf-8"), identity, version)
    app = out / "TaDaMoo"
    if app.exists():
        if not (app / "store-edition").is_file():
            raise SystemExit(f"{app} was not made by this script: move it away")
        shutil.rmtree(app)
    app.mkdir(parents=True)
    print("== the program", flush=True)
    (app / "store-edition").write_text("", encoding="ascii")
    copy_program(stage, app, a.refresh)
    print("== Python, whole", flush=True)
    python_inside(stage, app, out)
    print("== icons and manifest", flush=True)
    logos(app)
    (app / "AppxManifest.xml").write_text(text, encoding="utf-8")
    odd = refused(app)
    if odd:
        raise SystemExit("file names the Store refuses:\n" + "\n".join(odd[:20]))
    if a.no_pack:
        return
    print("== the package", flush=True)
    kit, package = makeappx(), out / f"TaDaMoo_{version}_x64.msix"
    icon_index(kit.with_name("makepri.exe"), app, out)
    run([kit, "pack", "/o", "/h", "SHA256", "/d", app, "/p", package])
    print(f"{package}  {package.stat().st_size / 1e6:.0f} MB")
    if identity["publisher"] == "CN=TaDaMoo-Test":
        print("NOTE: the identity is the test one. Put Partner Center's values in identity.json before uploading.")


if __name__ == "__main__":
    main()
