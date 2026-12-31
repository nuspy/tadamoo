"""An A2A task that outlives its server, tried on the program really started with its real model: another program gives TaDaMoo a task of three steps, the server is ended in the
middle of it without a warning, a second server starts on the same data, and the task goes on by itself. Judged from the files the task made and from the protocol's answers.

    a2a_restart.py --config <config.json> --out <a new folder> [--port 7262]

The servers it starts have their own data, cache and ports; nothing of the person's data is read."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


class Server:
    def __init__(self, config: Path, out: Path, port: int) -> None:
        self.config, self.out, self.port, self.base = config, out, port, f"http://127.0.0.1:{port}"
        self.env = {**os.environ, "TADAMOO_DATA": str(out / "data"), "TADAMOO_CACHE": str(out / "cache"), "PYTHONDONTWRITEBYTECODE": "1"}
        self.n, self.proc = 0, None

    def start(self) -> None:
        self.n += 1
        exe = ROOT / "bin" / ("basalt.exe" if os.name == "nt" else "basalt")
        log = open(self.out / f"server-{self.n}.log", "wb")
        self.proc = subprocess.Popen([str(exe), "serve", "--config", str(self.config), "--port", str(self.port), "--engine-port", str(self.port + 1), "--listen-first"], cwd=ROOT,
                                     env=self.env, stdout=log, stderr=subprocess.STDOUT)
        self.wait(lambda: self.get("/.well-known/agent-card.json"), 120, "the server answers")

    def kill(self) -> None:
        """Ended at once with everything below it, as when the PC goes off."""
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(self.proc.pid)], capture_output=True)
        else:
            self.proc.kill()
        self.proc.wait(30)

    def ask(self, method: str, path: str, body=None, headers=None, timeout=60):
        req = urllib.request.Request(self.base + path, None if body is None else json.dumps(body).encode(), {"Content-Type": "application/json", **(headers or {})}, method=method)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())

    def get(self, path: str):
        return self.ask("GET", path)

    @staticmethod
    def wait(test, seconds: float, what: str):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            try:
                found = test()
                if found:
                    return found
            except OSError:
                pass
            time.sleep(0.5)
        raise SystemExit("never: " + what)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--port", type=int, default=7262)
    ap.add_argument("--minutes", type=float, default=8)
    a = ap.parse_args()
    a.out = a.out.resolve()
    work = a.out / "work"
    work.mkdir(parents=True)
    os.environ["TADAMOO_DATA"] = str(a.out / "data")
    from serve.a2a_server import KEYS
    from serve.outbox_guide import URI
    head = {"A2A-Version": "1.0", "Authorization": "Bearer " + KEYS.create("prova")}
    server, checks, t0 = Server(a.config, a.out, a.port), [], time.monotonic()

    def judge(name: str, good: bool, more: str = "") -> None:
        checks.append(bool(good))
        print(f"{'OK ' if good else 'NO '} [{time.monotonic() - t0:6.1f}s] {name}{': ' + more if more else ''}", flush=True)

    one, two, count = (work / n for n in ("one.txt", "two.txt", "runs.txt"))
    text = (f"Do these three steps in order, each with a call of its own, and nothing else. 1: append the line 'run' to the file {count} (create it if missing) and write the word ONE in {one}. "
            f"2: run a command that waits 45 seconds. 3: write the word TWO in {two}. Then answer with the word FINISHED.")
    server.start()
    try:
        server.wait(lambda: server.get("/health").get("status") in ("ok", "ready"), 240, "the model is loaded")
        judge("the server is up with its model", True)
        task = server.ask("POST", "/a2a/message:send", {"message": {"messageId": "1", "role": "ROLE_USER", "parts": [{"text": text}]}, "configuration": {"returnImmediately": True},
                                                        "metadata": {URI: {"deliver": True}}}, head)["task"]
        judge("the task is taken at once, and its answer says the Outbox exists", task["status"]["state"] == "TASK_STATE_WORKING" and URI in task.get("metadata", {}))
        server.wait(one.is_file, 180, "the first step")
        time.sleep(6)
        judge("the first step is done, the third is not", one.is_file() and not two.is_file())
        server.kill()
        judge("the server is gone", server.proc.poll() is not None)
        server.start()
        now = server.ask("GET", f"/a2a/tasks/{task['id']}", headers=head)
        judge("the second server knows the task, and it is working", now["status"]["state"] == "TASK_STATE_WORKING", now["status"]["state"])
        end = server.wait(lambda: (lambda t: t if t["status"]["state"] != "TASK_STATE_WORKING" else None)(server.ask("GET", f"/a2a/tasks/{task['id']}?historyLength=50", headers=head)),
                          a.minutes * 60, "the end of the task")
        (a.out / "task.json").write_text(json.dumps(end, ensure_ascii=False, indent=1), encoding="utf-8")
        judge("the task is completed", end["status"]["state"] == "TASK_STATE_COMPLETED", str(end["status"].get("message", {}).get("parts", ""))[:200])
        judge("the third step is done", two.is_file() and two.read_text(encoding="utf-8", errors="replace").strip().upper() == "TWO")
        runs = count.read_text(encoding="utf-8", errors="replace").split() if count.is_file() else []
        judge("the first step was not done twice", len(runs) == 1, f"{len(runs)} lines")
        left = server.ask("GET", "/api/outbox", headers=head)["messages"]
        judge("the result is in the Outbox of the program that asked", [m["task"] for m in left] == [task["id"]], left[0]["text"][:120] if left else "nothing")
        judge("a stranger does not see it", server.get("/api/outbox/count")["pending"] == 1)
        server.ask("POST", "/api/outbox/ack", {"ids": [m["id"] for m in left]}, head)
        judge("once confirmed nothing waits", server.ask("GET", "/api/outbox", headers=head)["messages"] == [])
        help_ = server.ask("POST", "/a2a/message:send", {"message": {"role": "ROLE_USER", "parts": [{"data": {"skill": "outbox"}}]}}, head)["task"]
        judge("the outbox skill explains itself at once", "# TaDaMoo's Outbox" in help_["artifacts"][0]["parts"][0]["text"])
    finally:
        server.kill()
    print(f"{sum(checks)} of {len(checks)} are right")
    return 0 if all(checks) else 1


if __name__ == "__main__":
    sys.exit(main())
