"""A change of TaDaMoo by itself, from the person's yes to the program that runs with it, tried on a disposable copy: a good change, one that breaks at once and one that breaks only
when the program is really started. The server is stopped and started for real, on its own port and data; the person's copy, program and supervisor are not touched.

    self_release.py --out <a new folder> [--port 7264]"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
MARK = '"service": "tadamoo",'


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--port", type=int, default=7264)
    a = ap.parse_args()
    out, base = a.out.resolve(), f"http://127.0.0.1:{a.port}"
    out.mkdir(parents=True)
    env = {**os.environ, "TADAMOO_DATA": str(out / "data"), "TADAMOO_CACHE": str(out / "cache"), "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"}
    os.environ.update({k: env[k] for k in ("TADAMOO_DATA", "TADAMOO_CACHE")})
    from serve.self_study import Studies
    from tadamoo import local_release, selfgit, selflimits, selfstudy
    own, copy_path = out / "data" / "self", out / "copy"
    selfgit.write_settings(own, copy_path, ROOT)
    copy = selfgit.Copy(copy_path, ROOT)
    copy.create()
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(copy_path / ".venv")], check=True)
    (copy_path / ".venv" / "Lib" / "site-packages" / "packages.pth").write_text(str(ROOT / ".venv" / "Lib" / "site-packages"), encoding="utf-8")
    python, engine, server, log = copy_path / ".venv" / "Scripts" / "python.exe", ROOT / "bin" / "basalt.exe", [None], open(out / "server.log", "ab")
    (copy_path / "bin").mkdir(exist_ok=True)
    (copy_path / "bin" / "basalt.exe").write_bytes(engine.read_bytes())
    (copy_path / "tadamoo_config.json").write_text('{"version": 2, "models": [], "server": {}}', encoding="utf-8")      # a file git does not carry
    checks, t0, starts = [], time.monotonic(), []

    def judge(name: str, good: bool, more: str = "") -> None:
        checks.append(bool(good))
        print(f"{'OK ' if good else 'NO '} [{time.monotonic() - t0:5.1f}s] {name}{': ' + more if more else ''}", flush=True)

    def health(port: int = a.port):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=4) as r:
                return json.load(r)
        except Exception:                                                              # noqa: BLE001
            return None

    def supervisor(argv, cwd=None, env_=None, say=print, timeout=0, **kw) -> int:
        """In the place of the person's supervisor: only the server of this trial."""
        assert argv[0].endswith("TaDaMooSupervisor.exe"), argv
        if argv[1] == "stop" and server[0] is not None:
            subprocess.run(["taskkill", "/PID", str(server[0].pid), "/T", "/F"], capture_output=True)
            server[0].wait(30)
        elif argv[1] == "start":
            starts.append(copy.head())
            server[0] = subprocess.Popen([str(python), "-m", "serve.server", "--engine-bin", str(copy_path / "bin" / "basalt.exe"), "--config", str(copy_path / "tadamoo_config.json"),
                                          "--port", str(a.port), "--engine-port", str(a.port + 1), "--standby", "--no-load-at-start"], cwd=copy_path, env=env, stdout=log, stderr=log)
        return 0

    class Trial(local_release.LocalRelease):
        def _supervisor_root(self) -> str:
            return str(copy_path)

        def _helper(self) -> None: ...                       # the desktop helper is the person's

        def carry(self) -> None: ...                         # what git does not carry is not needed here

        def _wait_health(self, up: bool) -> bool:            # a program that ended does not come up: no need to wait for it
            if up and server[0].poll() is None:
                end = time.time() + 90
                while time.time() < end and server[0].poll() is None and not health():
                    time.sleep(0.5)
            return bool(health()) == up

    said = []

    runs = []

    def release():
        def work():
            try:
                Trial(own, ROOT, port=a.port, say=said.append, exec_=supervisor).run()
            except local_release.Failed:
                pass
        runs.append(threading.Thread(target=work, daemon=True))
        runs[-1].start()
        return {"state": "started"}
    studies, limits = Studies(own, lambda f: None), selflimits.Limits(own)
    here, end_of = [], studies._follow

    def follow(key):                                                  # a server that was stopped goes on by itself; for one that was not, this process stands for it
        pid = server[0].pid
        runs[-1].join()
        if server[0].pid == pid:
            end_of(key)
    studies.release, studies._follow, studies.deliver = release, follow, lambda *args, **kw: here.append(str(args))

    def ask(method: str, path: str, body=None):
        req = urllib.request.Request(base + path, None if body is None else json.dumps(body).encode(), {"Content-Type": "application/json"}, method=method)
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read())

    def patch(path: str, old: str, new: str) -> str:
        """The change as one diff, written on the copy's files as they are now."""
        file = copy_path / path
        text = file.read_bytes().decode("utf-8")
        assert old in text, (path, old)
        file.write_bytes(text.replace(old, new).encode("utf-8"))
        diff = subprocess.run(["git", "-C", str(copy_path), "diff", "--", path], capture_output=True).stdout.decode("utf-8")
        file.write_bytes(text.encode("utf-8"))
        subprocess.run(["git", "-C", str(copy_path), "status"], capture_output=True)
        return diff

    def accept(name: str, path: str, diff: str):
        """The person's yes to a proposal: returns how it ended, as the server wrote it."""
        key = limits.report("missing", name, name.replace(" ", "_"), session=sid)["key"]
        folder = selfstudy.folder_of(own, key)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / selfstudy.PATCH).write_text(diff, encoding="utf-8", newline="\n")
        (folder / selfstudy.FILE).write_text(json.dumps({"key": key, "proposal": {"title": name, "changes": [{"path": path}], "capability": {"id": name.replace(" ", "-"), "what": name}}}),
                                             encoding="utf-8")
        studies.decide(key, "accept")
        end = time.monotonic() + 240
        while time.monotonic() < end:
            inst = studies.install_of(key) or {}
            if (inst.get("release") or {}).get("state") in ("done", "failed") or inst.get("state") == "failed":
                return inst
            if server[0].poll() is None and health():
                ask("GET", "/api/agent/sessions")
            time.sleep(0.5)
        return studies.install_of(key) or {}

    def told(text: str) -> bool:
        return any(text in d.get("message", "") and d.get("target") == sid for d in ask("GET", "/api/agent/deliveries")["deliveries"])
    try:
        local_release.LocalRelease(own, ROOT)._remember(copy.head(), [])
        supervisor(["TaDaMooSupervisor.exe", "start"])
        while not health():
            time.sleep(0.5)
            assert server[0].poll() is None, "the server ended: see server.log"
        first = server[0].pid
        sid = ask("POST", "/api/agent/sessions", {})["session"]["id"]
        judge("the program runs from the disposable copy", "trial" not in health())

        good = accept("a mark in the health answer", "serve/handler.py", patch("serve/handler.py", MARK, MARK + ' "trial": 1,'))
        judge("a good change is in use after a restart", good.get("release", {}).get("state") == "done" and (health() or {}).get("trial") == 1 and server[0].pid != first, str(good.get("release")))
        judge("its conversation is told", told("is in use now"))

        now, count = server[0].pid, len(starts)
        bad = accept("breaks at once", "serve/server.py", patch("serve/server.py", "from __future__ import annotations", "from __future__ import annotations\nraise SystemExit('broken')"))
        judge("a version that fails its try stops nothing", server[0].pid == now and len(starts) == count and (health() or {}).get("trial") == 1)
        judge("the conversation is told that it is not in use", len(here) == 1 and "breaks at once" in here[0], str(here)[:200])
        judge("it is taken back from the copy", "broken" not in (copy_path / "serve" / "server.py").read_text(encoding="utf-8") and not any("breaks" in c["subject"] for c in copy.changes()),
              str(bad.get("reason") or bad.get("release"))[:160])

        late = accept("breaks when started", "serve/server.py", patch("serve/server.py", "from __future__ import annotations",
                      f"from __future__ import annotations\nimport sys as _s\nif '{a.port}' in _s.argv:\n    raise SystemExit('broken late')"))
        judge("a version that does not start gives way to the one of before", late.get("state") == "failed" and (health() or {}).get("trial") == 1 and server[0].pid != now, str(late.get("reason"))[:160])
        judge("the good change is still in the chain, the broken ones are not", [c["subject"].split(": ")[1] for c in copy.changes()] == ["a-mark-in-the-health-answer"], str(copy.changes()))
        judge("the conversation is told that the version of before runs", told("the version of before is running"))
    finally:
        supervisor(["TaDaMooSupervisor.exe", "stop"])
        (out / "release.log").write_text("\n".join(said), encoding="utf-8")
    print(f"{sum(checks)} of {len(checks)} are right")
    return 0 if all(checks) else 1


if __name__ == "__main__":
    sys.exit(main())
