"""The program that stands before the setup (tools/windows/installer): it stops what runs from an earlier installation, names what still holds a file, and finds the setup
that is inside it. The checks run real processes in a folder made for the test (tools/windows/installer_tests); skipped where there is no .NET SDK or this is not Windows."""
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT / "tools" / "windows" / "installer_tests" / "TaDaMooInstallerTests.csproj"


@pytest.mark.skipif(sys.platform != "win32" or not shutil.which("dotnet"), reason="needs Windows and the .NET SDK")
def test_the_launcher_closes_what_belongs_to_the_installation_and_only_that(tmp_path):
    out = subprocess.run(["dotnet", "run", "--project", str(PROJECT), "-c", "Release"], capture_output=True, text=True, timeout=280)
    lines = [line for line in out.stdout.splitlines() if line.startswith(("ok", "FAIL"))]
    assert out.returncode == 0 and out.stdout.strip().splitlines()[-1] == "ALL OK" and len(lines) >= 15, out.stdout[-3000:] + out.stderr[-2000:]
