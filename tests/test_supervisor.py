"""The supervisor (tools/windows/supervisor) run for real in console mode, with a stand-in server: a crash is started again, a clean exit stays
stopped, Stop holds until Start, Restart starts it again, the autostart choice is kept, and the commands travel on the named pipe. It needs
Windows and the built exe (dotnet build -c Release -o bin/test in tools/windows/supervisor); otherwise it is skipped. The real server is never
touched: the stand-in listens nowhere, the port is one nobody uses, and the test's supervisor and its commands use a pipe of their own
(TADAMOO_SUPERVISOR_PIPE), because the usual one belongs to the supervisor that runs the real server."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

EXE = Path(__file__).resolve().parents[1] / "tools" / "windows" / "supervisor" / "bin" / "test" / "TaDaMooSupervisor.exe"     # a build of its own: bin/out is the one that runs the server
pytestmark = pytest.mark.skipif(sys.platform != "win32" or not EXE.exists(), reason="Windows and the built supervisor")

FAKE = r'''
import sys, time, pathlib
d = pathlib.Path(sys.argv[1])
n = len(list(d.glob("start-*")))
(d / f"start-{n}").write_text("x")
mode = (d / "mode").read_text().strip() if (d / "mode").exists() else "run"
if mode == "crash":
    sys.exit(3)
if mode == "clean":
    sys.exit(0)
while True:
    time.sleep(0.2)
'''


PIPE = f"test-{os.getpid()}"


def ask(*args):
    out = subprocess.run([str(EXE), *args], capture_output=True, text=True, timeout=120, env={**os.environ, "TADAMOO_SUPERVISOR_PIPE": PIPE})
    return json.loads(out.stdout.strip().splitlines()[-1])


def wait(cond, secs=20):
    end = time.time() + secs
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.3)
    return False


@pytest.fixture
def sup(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    work = tmp_path / "work"
    work.mkdir()
    (tmp_path / "fake.py").write_text(FAKE)
    (data / "supervisor.json").write_text(json.dumps({"autostart": True, "root": str(tmp_path), "exe": sys.executable,
                                                       "args": f'"{tmp_path / "fake.py"}" "{work}"', "port": 59871}))
    env = {**os.environ, "TADAMOO_DATA": str(data), "TADAMOO_SUPERVISOR_PIPE": PIPE}
    proc = subprocess.Popen([str(EXE), "--console"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
    try:
        assert wait(lambda: ask("status").get("running") is True)
        yield work, data
    finally:
        proc.send_signal(subprocess.signal.CTRL_BREAK_EVENT)
        try:
            proc.wait(15)
        except subprocess.TimeoutExpired:
            proc.kill()


def starts(work):
    return len(list(work.glob("start-*")))


def test_the_commands_the_crash_and_the_clean_exit(sup):
    work, data = sup
    assert wait(lambda: starts(work) == 1)
    st = ask("stop")
    assert st["state"] == "stopped_by_you" and st["running"] is False
    time.sleep(3)
    assert starts(work) == 1                                            # stopped by the person: not started again
    assert ask("start")["want_running"] is True
    assert wait(lambda: starts(work) == 2 and ask("status")["running"])
    assert ask("restart")["want_running"] is True
    assert wait(lambda: starts(work) == 3 and ask("status")["running"])

    (work / "mode").write_text("crash")                                 # the next start falls at once: started again after 2, 5... s
    ask("restart")
    assert wait(lambda: ask("status")["falls"] >= 2, 30)
    assert starts(work) >= 5 and ask("status")["last_exit"] == 3

    (work / "mode").write_text("clean")
    assert wait(lambda: ask("status")["state"] == "stopped", 40)        # a clean exit stays stopped
    n = starts(work)
    time.sleep(4)
    assert starts(work) == n

    assert ask("autostart", "off")["autostart"] is False
    assert json.loads((data / "supervisor.json").read_text())["autostart"] is False
    assert (data / "supervisor" / "supervisor.log").read_text(encoding="utf-8").count("server fell") >= 2


def test_the_elevated_helper_runs_a_program_answers_meanwhile_and_stops_on_time_or_on_cancel(sup):
    import threading
    from tadamoo import elevated
    work, _ = sup
    got = elevated.run(argv=[sys.executable, "-c", "import os, sys; print(os.getcwd()); print(os.environ['PROBE']); print('err', file=sys.stderr); sys.exit(4)"],
                       cwd=str(work), env={**os.environ, "PROBE": "yes"})
    assert got["exit_code"] == 4 and got["stdout"].split() == [str(work), "yes"] and got["stderr"].strip() == "err"
    assert elevated.run(command_line=f'"{sys.executable}" -c "print(7*6)"')["stdout"].strip() == "42"

    long = threading.Thread(target=lambda: elevated.run(argv=[sys.executable, "-c", "import time; time.sleep(4)"]))
    long.start()
    time.sleep(0.5)
    t0 = time.time()
    assert ask("status")["running"] is True and time.time() - t0 < 3          # a run in progress does not hold the other calls
    long.join()

    late = elevated.run(argv=[sys.executable, "-c", "import time; time.sleep(30)"], timeout=1)
    assert late["timed_out"] is True and late["exit_code"] == -1
    stop = threading.Event()
    threading.Timer(1.0, stop.set).start()
    t0 = time.time()
    gone = elevated.run(argv=[sys.executable, "-c", "import time; time.sleep(30)"], cancel=stop)
    assert gone["cancelled"] is True and time.time() - t0 < 10


def test_at_the_admin_level_a_command_goes_through_the_supervisor_when_this_process_is_not_elevated(sup, monkeypatch, tmp_path):
    from tadamoo import elevated, exec_level
    from tadamoo.sandbox import ProcessSandbox
    from tadamoo.tools.execute import find_runtimes, run_code
    calls = []
    real = elevated.run
    monkeypatch.setattr(elevated, "available", lambda: True)
    monkeypatch.setattr(exec_level, "is_elevated", lambda: False)
    monkeypatch.setattr(elevated, "run", lambda *a, **k: calls.append(k) or real(*a, **k))
    exec_level.configure(lambda: "admin")
    try:
        res = ProcessSandbox(tmp_path).run("echo through", timeout=30)
        assert res["success"] and res["stdout"].strip() == "through" and "/c" in calls[-1]["command_line"]
        out = run_code("python", "print(6*7)", tmp_path, find_runtimes(sys.executable), timeout=30)
        assert out["success"] and out["stdout"].strip() == "42" and len(calls) == 2
        exec_level.configure(lambda: "free")
        assert ProcessSandbox(tmp_path).run("echo here", timeout=30)["stdout"].strip() == "here" and len(calls) == 2
    finally:
        exec_level.configure(None)
