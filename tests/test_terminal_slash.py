"""The slash commands of the terminal module (tools/terminal/PSLLMKit), in Windows PowerShell 5.1 and in PowerShell 7, with fake keys for the menu and the line editor and a
server with no model for the commands (tests/terminal_slash_check.ps1). Skipped where there is no PowerShell."""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SHELLS = [s for s in (shutil.which("pwsh"), shutil.which("powershell")) if s]
MODULE = Path(os.environ.get("TADAMOO_TERMINAL_MODULE") or ROOT / "tools" / "terminal" / "PSLLMKit")      # the module of nuspy/API-CLI, which the setup takes from its tag


@pytest.fixture(scope="module")
def server():
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    tmp = tempfile.mkdtemp(prefix="tdm-slash-")
    env = {**os.environ, "TADAMOO_DATA": tmp + "/data", "TADAMOO_CACHE": tmp + "/cache"}
    proc = subprocess.Popen([sys.executable, "-m", "serve.server", "--mock-engine", "--port", str(port)], cwd=str(ROOT), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    url = f"http://127.0.0.1:{port}"
    try:
        for _ in range(80):
            try:
                urllib.request.urlopen(url + "/", timeout=1).read(1)
                break
            except OSError:
                time.sleep(0.25)
        else:
            pytest.skip("the mock server did not start")
        yield url
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=20)
        except Exception:
            proc.kill()
        shutil.rmtree(tmp, ignore_errors=True)


@pytest.fixture()
def fake():
    sys.path.insert(0, str(ROOT / "tests"))
    import fake_terminal_server
    server = fake_terminal_server.serve()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


@pytest.mark.skipif(not SHELLS or not MODULE.is_dir(), reason="no PowerShell, or no copy of the terminal module (TADAMOO_TERMINAL_MODULE)")
@pytest.mark.parametrize("shell", SHELLS)
def test_the_menu_the_line_editor_and_the_commands_in_each_powershell(shell, server, fake):
    out = subprocess.run([shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "tests" / "terminal_slash_check.ps1"),
                          "-Module", str(MODULE), "-Server", server, "-Fake", fake], capture_output=True, text=True, timeout=600, encoding="utf-8")
    line = next((l for l in out.stdout.splitlines() if l.startswith("JSON:")), "")
    assert line, out.stdout[-1500:] + out.stderr[-1500:]
    results = json.loads(line[5:])
    assert [r["name"] + ": " + r["error"] for r in results if not r["ok"]] == []
    assert len(results) == 29, [r["name"] for r in results]


def test_the_server_colours_an_answer_for_the_terminal(server):
    body = {"text": "# Ciao" + chr(10) * 2 + "**forte**", "width": 60, "accent": "#2E7BFF"}
    request = urllib.request.Request(server + "/api/cli/render", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    got = json.loads(urllib.request.urlopen(request, timeout=30).read())
    assert chr(27) + "[" in got["ansi"] and "Ciao" in got["ansi"] and "forte" in got["ansi"]
