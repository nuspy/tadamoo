"""Local release: the build of every day, made from the self-development copy (docs/architecture/self-evolution/git-and-update.md). The full release is another thing: it
is made only from the person's own repository, the development one, and nothing here touches it.

A local release does, in this order, and stops at the first step that fails:

1. **commit** what the caller names (explicit paths, never "everything") in the person's repository, and list what is changed but not named: it stays out, because only commits
   enter a build;
2. **send** it to the harness's repository: `sync` brings the new commits of master into the tip of the copy's chain (a conflict stops everything and names the files);
3. **look** at what changed since the last local release and decide which components are rebuilt: the engine (C++), the tray, the desktop app; the Python server, the pages and the
   voice service need no build; the supervisor and the Android app are only reported (the first needs an administrator, the second is installed on the phone);
4. **build** them in the copy, into folders that are not in use (`build-win\\stage`, the tray's and desktop's own output), and, when the engine was rebuilt, run its CPU tests;
5. **try** the new version on another port with a data folder of its own and no model: it must start and answer;
6. **install**: stop the program (the server and the engine with it, the voice service), put the new files in place keeping the old ones in `bin.prev`, start it again, wait until it
   answers; if it does not, put the old files back and start that. A model that is being loaded stops the release before anything is stopped.

A version that cannot be built, tried or started is not left in the copy, because the program starts from there: TaDaMoo's own changes since the last release are taken back with
new commits, and when that is not enough the copy's files go to the commit of the last release. How it ended is in `release_result.json` of the self folder.

The tray and the desktop app run from the person's own folder today: they are rebuilt in the copy and swapped only when they already run from there, or when `move_apps` is asked
(it also points the tray's start at login to the copy). Windows only for the build and the swap; the plan and the commit and sync steps are plain git.

    python -m tadamoo.local_release plan|run [--commit PATH ...] [-m MESSAGE] [--skip-tests] [--move-apps]"""
from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from tadamoo import selfgit
from serve.userdata import write_whole

STATE = "local_release.json"
RESULT = "release_result.json"                      # how the last release ended: read by the server, which tells the conversation that asked for the change
HEALTH_WAIT_S = 150
PROBE_WAIT_S = 60

# which paths of a commit rebuild which component
RULES = (("engine", ("src/", "include/", "CMakeLists.txt", "cmake/", "CMakePresets.json")),
         ("tray", ("tools/windows/tray/",)),
         ("desktop", ("tools/windows/desktop/",)),
         ("supervisor", ("tools/windows/supervisor/",)),
         ("android", ("mobile/",)),
         ("setup", ("tools/windows/setup/",)),
         ("voice", ("voice/",)))
# what the program uses and git does not carry: programs built apart, add-ons, parts kept out of the repository. The copy gets them as they are in the development
# repository (and its own git is told to leave them out too)
CARRIED = ("tools/vendored", "tools/terminal", "addons", "skills/news-research", "skills/plugins/ai-newscast", "tadamoo/newscast", "tadamoo/research")
BUILT = ("engine", "tray", "desktop")
REPORTED = ("supervisor", "android", "setup")


class Failed(Exception):
    pass


def mirror(source: Path, target: Path) -> int:
    """Makes `target` hold exactly the files of `source`; returns how many were written or taken away. A program that is running is moved aside, then replaced."""
    ours = {p.relative_to(source): p for p in source.rglob("*") if p.is_file() and "__pycache__" not in p.parts}
    done = 0
    for p in [p for p in target.rglob("*") if p.is_file() and "__pycache__" not in p.parts] if target.is_dir() else []:
        if p.relative_to(target) not in ours:
            try:
                p.unlink()
                done += 1
            except PermissionError:
                pass                                         # still running: it goes at the next release
    for rel, p in ours.items():
        to, now = target / rel, p.stat()
        if to.is_file() and to.stat().st_size == now.st_size and abs(to.stat().st_mtime - now.st_mtime) < 2:
            continue
        to.parent.mkdir(parents=True, exist_ok=True)
        try:
            shutil.copy2(p, to)
        except PermissionError:
            to.replace(to.with_name(f"{to.name}.{int(time.time())}.old"))
            shutil.copy2(p, to)
        done += 1
    return done


def _exec(argv: List[str], cwd: Optional[Path] = None, env: Optional[Dict[str, str]] = None, say: Callable[[str], None] = print, timeout: float = 7200) -> int:
    """Runs a command and says each line of its output as it comes."""
    flags = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if os.name == "nt" else {}
    proc = subprocess.Popen(argv, cwd=str(cwd) if cwd else None, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", **flags)
    end = time.time() + timeout
    for line in proc.stdout:
        if line.strip():
            say("  " + line.rstrip())
        if time.time() > end:
            proc.kill()
            return 124
    return proc.wait()


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _health(port: int) -> Optional[Dict[str, Any]]:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=4) as r:
            return json.load(r)
    except Exception:                                                              # noqa: BLE001 (not answering is an answer)
        return None


class LocalRelease:
    def __init__(self, self_dir: "str | Path", main_root: "str | Path", port: int = 7232, say: Callable[[str], None] = print,
                 exec_: Callable[..., int] = _exec, health: Callable[[int], Optional[Dict[str, Any]]] = _health, wait_scale: float = 1.0) -> None:
        self.self_dir, self.main, self.port, self.say = Path(self_dir), Path(main_root), port, say
        self.exec, self.health, self.scale = exec_, health, wait_scale
        copy = selfgit.Copy.configured(self.self_dir)
        if copy is None:
            raise Failed(f"the copy is not set up: {self.self_dir / selfgit.SETTINGS} is missing")
        self.copy = copy
        self.reverted: List[str] = []                # TaDaMoo's own changes this release took back

    # ---- state
    def _state_file(self) -> Path:
        return self.self_dir / STATE

    def last(self) -> Dict[str, Any]:
        try:
            return json.loads(self._state_file().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _remember(self, head: str, components: List[str]) -> None:
        state = self.last()
        history = (state.get("history") or [])[-19:] + [{"commit": head, "at": time.strftime("%Y-%m-%d %H:%M:%S"), "components": components}]
        write_whole(self._state_file(), json.dumps({"commit": head, "history": history}, indent=1))

    # ---- what changed
    @staticmethod
    def components(paths: List[str]) -> Dict[str, List[str]]:
        out: Dict[str, List[str]] = {}
        for p in paths:
            p = p.replace("\\", "/")
            for name, prefixes in RULES:
                if any(p == x or p.startswith(x) for x in prefixes):
                    out.setdefault(name, []).append(p)
        return out

    def changed_since(self, old: str) -> List[str]:
        """The files that differ between the last release and the copy's head; with no earlier release, nothing is known and everything built is taken as changed."""
        if not old:
            return []
        try:
            return [l for l in selfgit.git(self.copy.path, "diff", "--name-only", f"{old}..HEAD").splitlines() if l.strip()]
        except selfgit.GitError:
            return []

    def uncommitted(self) -> List[str]:
        lines = selfgit.git(self.main, "status", "--porcelain", "--untracked-files=no").splitlines()
        return [l.split(None, 1)[1].strip('"') for l in lines if l.strip()]                      # the helper strips the first line's leading space: split instead of cutting

    def plan(self, paths: List[str] = (), message: str = "") -> Dict[str, Any]:
        """What a release would do now, without doing any of it (only the copy's view of master is refreshed)."""
        selfgit.git(self.copy.path, "fetch", "--quiet", "origin", selfgit.MASTER, check=False)
        status = self.copy.status()
        old = self.last().get("commit", "")
        behind = status.get("master_commits_not_in_the_copy", 0)
        files = self.changed_since(old)
        comps = self.components(files)
        everything = not old
        return {"copy": status.get("path"), "head": status.get("head"), "last_release": old or None, "will_commit": list(paths), "message": message,
                "uncommitted_left_out": [p for p in self.uncommitted() if p.replace("\\", "/") not in [x.replace("\\", "/") for x in paths]],
                "master_commits_to_send": behind, "components": {k: len(v) for k, v in comps.items()},
                "builds": [c for c in BUILT if everything and c == "engine" or c in comps], "only_reported": [c for c in REPORTED if c in comps],
                "first_release": everything, "supervisor_points_at_copy": self._supervisor_root() == str(self.copy.path)}

    # ---- steps
    def _supervisor_root(self) -> str:
        from serve import userdata
        try:
            return str(json.loads(Path(userdata.path("supervisor.json")).read_text(encoding="utf-8")).get("root", ""))
        except (OSError, ValueError):
            return ""

    def _supervisor(self, *args: str) -> int:
        exe = self.main / "tools" / "windows" / "supervisor" / "bin" / "out" / "TaDaMooSupervisor.exe"
        return self.exec([str(exe), *args], say=lambda _l: None)

    def commit(self, paths: List[str], message: str) -> Optional[str]:
        if not paths:
            return None
        if not message.strip():
            raise Failed("a commit needs its message")
        self.say(f"commit: {len(paths)} path(s) in {self.main}")
        for attempt in range(4):
            try:
                selfgit.git(self.main, "add", "--", *paths)
                selfgit.git(self.main, "commit", "--quiet", "-m", message, "--", *paths)
                return selfgit.git(self.main, "rev-parse", "--short=10", "HEAD")
            except selfgit.GitError as e:
                if "index.lock" in str(e) and attempt < 3:
                    time.sleep(2 + attempt * 2)                                     # another session is committing: its turn first
                    continue
                if "nothing to commit" in str(e) or "no changes added" in str(e):
                    return None
                raise Failed(f"git commit: {e}") from None
        return None

    def send(self) -> Dict[str, Any]:
        self.say("send: master of the development repository into the harness's copy (sync)")
        try:
            result = self.copy.sync()
        except selfgit.GitError as e:
            raise Failed(f"sync: {e}") from None
        if result.get("state") == "conflict":
            raise Failed("the copy and master conflict in: " + ", ".join(result.get("files") or []) + " (Lessons > «Porta il mio master nella copia» resolves it)")
        self.say(f"  the copy is at {result.get('head')} (master {result.get('master')})")
        self.carry()
        return result

    def carry(self) -> None:
        """The parts git does not carry, made the same in the copy."""
        exclude = self.copy.path / ".git" / "info" / "exclude"
        for rel in CARRIED:
            source = self.main / rel
            if not source.is_dir():
                continue
            held = exclude.read_text(encoding="utf-8") if exclude.is_file() else ""
            if f"/{rel}/" not in held.splitlines():
                exclude.parent.mkdir(parents=True, exist_ok=True)
                exclude.write_text("\n".join([*held.splitlines(), f"/{rel}/", ""]), encoding="utf-8")
            n = mirror(source, self.copy.path / rel)
            if n:
                self.say(f"  {rel}: {n} file(s) made the same")

    def build(self, comps: List[str], skip_tests: bool) -> None:
        root = self.copy.path
        if "engine" in comps:
            self.say("build: the engine, in the copy's build-win")
            if self.exec(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(root / "tools" / "windows" / "Build-Engine.ps1"), "-Root", str(root)], cwd=root, say=self.say) != 0:
                raise Failed("the engine did not build")
            if not skip_tests:
                self.say("tests: the engine's CPU tests")
                env = dict(os.environ, PATH=str(root / ".venv" / "Scripts") + os.pathsep + os.environ.get("PATH", ""), PYTHONPATH=str(root))
                if self.exec(["ctest", "--test-dir", str(root / "build-win"), "-L", "cpu", "-LE", "avx512", "-j", "8", "--timeout", "600", "--output-on-failure"], cwd=root, env=env, say=self.say) != 0:
                    raise Failed("the engine's CPU tests are not all green: nothing is installed")
        if "tray" in comps:
            self.say("build: the tray icon")
            if self.exec(["dotnet", "build", "-c", "Release", "-o", str(root / "tools" / "windows" / "tray" / "bin" / "out.new"), str(root / "tools" / "windows" / "tray")], cwd=root, say=self.say) != 0:
                raise Failed("the tray did not build")
        if "desktop" in comps:
            self.say("build: the desktop app, in an empty folder")
            new = root / "tools" / "windows" / "desktop" / "publish.new"
            shutil.rmtree(new, ignore_errors=True)
            if self.exec(["dotnet", "publish", str(root / "tools" / "windows" / "desktop" / "TaDaMooDesktop.csproj"), "-c", "Release", "-r", "win-x64", "--self-contained", "true", "-o", str(new), "-nologo"],
                         cwd=root, say=self.say) != 0:
                raise Failed("the desktop app did not publish")

    def probe(self) -> None:
        """The new version on another port, with a data folder of its own and no model: it must start and answer."""
        root, port = self.copy.path, _free_port()
        data = Path(tempfile.mkdtemp(prefix="local-release-"))
        env = dict(os.environ, TADAMOO_DATA=str(data / "data"), TADAMOO_CACHE=str(data / "cache"), PYTHONUTF8="1")
        py = root / ".venv" / "Scripts" / "python.exe"
        py = py if py.exists() else root / ".venv" / "bin" / "python"
        engine = root / "build-win" / "stage" / "basalt.exe"
        engine = engine if engine.exists() else root / "bin" / "basalt.exe"
        self.say(f"try: the new version on port {port}, with a data folder of its own, no model")
        flags = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if os.name == "nt" else {}
        proc = subprocess.Popen([str(py), "-m", "serve.server", "--engine-bin", str(engine), "--config", str(root / "tadamoo_config.json"), "--port", str(port), "--standby", "--no-load-at-start"],
                                cwd=str(root), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **flags)
        try:
            end = time.time() + PROBE_WAIT_S * self.scale
            while time.time() < end:
                if proc.poll() is not None:
                    raise Failed("the new version does not start: nothing is installed")
                if self.health(port):
                    self.say("  it answers")
                    return
                time.sleep(1)
            raise Failed("the new version does not answer in time: nothing is installed")
        finally:
            if proc.poll() is None:
                if os.name == "nt":
                    subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)
                else:
                    proc.kill()
            shutil.rmtree(data, ignore_errors=True)

    def _wait_health(self, up: bool) -> bool:
        end = time.time() + HEALTH_WAIT_S * self.scale
        while time.time() < end:
            if bool(self.health(self.port)) == up:
                return True
            time.sleep(1)
        return False

    def _put_back(self, old: str, all_of_it: bool = False) -> bool:
        """The code of the copy as it was before a release that failed: TaDaMoo's own changes since `old` taken back (new commits), or, with `all_of_it` or when that cannot be
        done, the files of `old`. True when only its own changes were taken back."""
        if not old:
            return False
        since = selfgit.git(self.copy.path, "rev-list", f"{old}..HEAD", check=False).split()
        mine = [] if all_of_it else [c["id"] for c in self.copy.changes() if any(s.startswith(c["commit"]) for s in since)]
        if mine and all(self._took_back(m) for m in mine):
            self.say("  taken back from the copy: " + ", ".join(mine))
            return True
        self.copy.use(old)
        self.say(f"  the copy's files are those of the last release ({old})")
        return False

    def _took_back(self, mod: str) -> bool:
        if self.copy.revert(mod)["state"] != "reverted":
            return False
        self.reverted.append(mod)
        return True

    def _back_and_tried(self, old: str) -> None:
        """The program in use was never stopped: the copy it starts from is put right, and tried again when master's commits stay in it."""
        if self._put_back(old):
            try:
                self.probe()
            except Failed:
                self._put_back(old, all_of_it=True)

    def install(self, comps: List[str], old: str = "") -> None:
        root = self.copy.path
        stage, bin_, prev = root / "build-win" / "stage", root / "bin", root / "bin.prev"
        engine = "engine" in comps
        self.say("install: stopping TaDaMoo")
        self._supervisor("stop")
        if not self._wait_health(False):
            raise Failed("TaDaMoo did not stop: nothing was replaced")
        if engine:
            shutil.rmtree(prev, ignore_errors=True)
            shutil.copytree(bin_, prev)
            for f in stage.glob("*.exe"):
                shutil.copy2(f, bin_ / f.name)
            self.say("  the new programs are in bin; the old ones are in bin.prev")
        self.say("install: starting TaDaMoo")
        self._supervisor("start")
        if self._wait_health(True):
            self.say("  it answers: the new version is in use")
            self._helper()
            return
        self.say("  it does not answer: putting the old version back")
        self._supervisor("stop")
        self._wait_health(False)
        if engine and prev.exists():
            for f in prev.glob("*.exe"):
                shutil.copy2(f, bin_ / f.name)
        own = self._put_back(old)
        self._supervisor("start")
        if own and not self._wait_health(True):                    # the fault was not in TaDaMoo's own change
            self._supervisor("stop")
            self._wait_health(False)
            self._put_back(old, all_of_it=True)
            self._supervisor("start")
        raise Failed("the new version did not start: the old one is back" if self._wait_health(True) else "the new version did not start and the old one does not either: look at the log")

    def _helper(self) -> None:
        """The desktop helper runs in the person's session on its own: it is made to run from the copy, and starts again with the new code."""
        python = self.copy.path / ".venv" / "Scripts" / "pythonw.exe"
        if os.name != "nt" or not python.exists():
            return
        if self.exec([str(python.with_name("python.exe")), "-m", "tadamoo.desktop.helper", "--register"], cwd=self.copy.path, say=self.say) != 0:
            self.say("note: the desktop helper could not be registered from the copy; the one that runs keeps its code")
            return
        from tadamoo.desktop import TASK_NAME, bridge
        try:
            bridge.call("restart", {})
        except Exception:
            pass                                                     # none was running
        for _ in range(15):                                          # the one that runs ends within a second or two; its task then starts the new one
            time.sleep(2 * self.scale)
            subprocess.run(["schtasks", "/Run", "/TN", TASK_NAME], capture_output=True)
            try:
                time.sleep(1 * self.scale)
                bridge.call("ping", {})
                self.say("  the desktop helper runs from the copy, with the new code")
                return
            except Exception:
                continue
        self.say(f"note: the desktop helper did not start again: start the task {TASK_NAME!r}")

    # ---- the tray and the desktop app: only where they already run from the copy, or when the person asked to move them
    def _running_path(self, process: str) -> str:
        if os.name != "nt":
            return ""
        out = subprocess.run(["powershell", "-NoProfile", "-Command", f"(Get-Process {process} -ErrorAction SilentlyContinue | Select-Object -First 1).Path"], capture_output=True, text=True,
                             encoding="utf-8", errors="replace", timeout=30).stdout.strip()
        return out

    def swap_apps(self, comps: List[str], move_apps: bool) -> None:
        root = self.copy.path
        for name, process, built, live, exe in (("tray", "TaDaMooTray", root / "tools" / "windows" / "tray" / "bin" / "out.new", root / "tools" / "windows" / "tray" / "bin" / "out", "TaDaMooTray.exe"),
                                                ("desktop", "TaDaMoo", root / "tools" / "windows" / "desktop" / "publish.new", root / "tools" / "windows" / "desktop" / "publish", "TaDaMoo.exe")):
            if name not in comps or not built.exists():
                continue
            running = self._running_path(process)
            here = bool(running) and Path(running).is_relative_to(root)
            if running and not here and not move_apps:
                self.say(f"note: the {name} is rebuilt in the copy but runs from {Path(running).parent}: it is not replaced (ask to move the apps to the copy)")
                continue
            self.say(f"install: the {name}")
            if running:
                subprocess.run(["taskkill", "/IM", process + ".exe", "/F"], capture_output=True)
                time.sleep(2)
            old = live.with_name(live.name + ".prev")
            shutil.rmtree(old, ignore_errors=True)
            if live.exists():
                live.rename(old)
            built.rename(live)
            if name == "tray" and move_apps:
                subprocess.run(["reg", "add", r"HKCU\Software\Microsoft\Windows\CurrentVersion\Run", "/v", "TaDaMooTray", "/t", "REG_SZ", "/d", f'"{live / exe}"', "/f"], capture_output=True)
            subprocess.Popen([str(live / exe)], cwd=str(live), creationflags=getattr(subprocess, "DETACHED_PROCESS", 0) if os.name == "nt" else 0)

    # ---- the whole
    def run(self, paths: List[str] = (), message: str = "", skip_tests: bool = False, move_apps: bool = False) -> Dict[str, Any]:
        """The whole release; how it ended is written for the server that is (or comes back) up."""
        end: Dict[str, Any] = {"state": "failed", "reason": "it was interrupted"}
        try:
            done = self._run(paths, message, skip_tests, move_apps)
            end = {"state": "done", "commit": done["head"]}
            return done
        except (Failed, selfgit.GitError) as exc:
            end = {"state": "failed", "reason": str(exc)[:500], "reverted": self.reverted}
            raise
        finally:
            write_whole(self.self_dir / RESULT, json.dumps({**end, "at": time.time()}, ensure_ascii=False))

    def _run(self, paths: List[str], message: str, skip_tests: bool, move_apps: bool) -> Dict[str, Any]:
        paths = list(paths)
        if self.health(self.port) and (self.health(self.port) or {}).get("loading"):
            raise Failed("a model is being loaded: the release waits until it is done")
        if self._supervisor_root() != str(self.copy.path):
            raise Failed(f"the supervisor does not start the program from the copy ({self.copy.path}): see supervisor.json in the user data")
        done = {"commit": self.commit(paths, message)}
        left = self.uncommitted()
        if left:
            self.say(f"left out, not committed: {len(left)} file(s) (they are not in this release)")
        self.send()
        old = self.last().get("commit", "")
        comps = self.components(self.changed_since(old))
        build = [c for c in BUILT if c in comps]
        if not old:
            build = ["engine"] if not (self.copy.path / "bin" / "basalt.exe").exists() else []
        for r in REPORTED:
            if r in comps:
                self.say(f"note: {r} changed; it is not rebuilt here ({'needs an administrator' if r == 'supervisor' else 'installed apart'})")
        try:
            self.build(build, skip_tests)
            self.probe()
        except Failed:
            self._back_and_tried(old)
            raise
        self.install(build, old)
        self.swap_apps(build, move_apps)
        head = self.copy.head()
        self._remember(head, sorted(comps))
        done.update({"head": head, "built": build, "components": sorted(comps), "left_out": left, "move_apps": move_apps})
        self.say(f"local release done: the copy is at {head}")
        return done


def main(argv: Optional[List[str]] = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")                 # a line of a program that this console cannot write does not end the release
    import argparse
    ap = argparse.ArgumentParser(prog="python -m tadamoo.local_release", description=__doc__.split("\n")[0])
    ap.add_argument("action", choices=("plan", "run"))
    ap.add_argument("--commit", action="append", default=[], metavar="PATH", help="a path of the development repository to commit first (repeatable)")
    ap.add_argument("-m", "--message", default="", help="the commit message")
    ap.add_argument("--skip-tests", action="store_true", help="do not run the engine's CPU tests after building it")
    ap.add_argument("--move-apps", action="store_true", help="also move the tray and the desktop app to run from the copy")
    ap.add_argument("--self-dir", default="")
    args = ap.parse_args(argv)
    from serve import userdata
    from tadamoo import selflimits
    folder = Path(args.self_dir) if args.self_dir else Path(userdata.path(selflimits.DIR))
    try:
        rel = LocalRelease(folder, Path(__file__).resolve().parents[1])
        out = rel.plan(args.commit, args.message) if args.action == "plan" else rel.run(args.commit, args.message, args.skip_tests, args.move_apps)
    except (Failed, selfgit.GitError) as e:
        print(f"local release stopped: {e}")
        return 1
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
