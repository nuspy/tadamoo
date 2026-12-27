"""Starts TaDaMoo from this source tree with a pretend model and its own data folder, and opens it in the browser for the GUI editor. It never touches the installed TaDaMoo."""
import os
import socket
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def main() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    data = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "TaDaMoo-gui-editor"
    data.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "TADAMOO_DATA": str(data / "data"), "TADAMOO_CACHE": str(data / "cache"), "PYTHONDONTWRITEBYTECODE": "1"}
    url = f"http://127.0.0.1:{port}/"
    with open(data / "server.log", "wb") as log:
        server = subprocess.Popen([sys.executable, "-m", "serve.server", "--mock-engine", "--port", str(port)], cwd=ROOT, env=env, stdout=log, stderr=log)
        try:
            for _ in range(160):
                if server.poll() is not None:
                    break
                try:
                    urllib.request.urlopen(url, timeout=1).read(1)
                    break
                except OSError:
                    time.sleep(0.25)
            if server.poll() is not None:
                print("TaDaMoo non e' partito. Il motivo e' scritto in", data / "server.log")
                return 1
            print("Editor aperto nel browser:", url)
            print("In basso a sinistra: Inizia a modificare.")
            print("Quando hai finito chiudi questa finestra.")
            if "--no-browser" not in sys.argv:
                webbrowser.open(url + "?lang=it")
            return server.wait()
        except KeyboardInterrupt:
            return 0
        finally:
            if server.poll() is None:
                server.terminate()


if __name__ == "__main__":
    sys.exit(main())
