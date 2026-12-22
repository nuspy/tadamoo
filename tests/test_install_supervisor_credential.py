"""Install-Supervisor.ps1 asks for the service account's password again until it is right, and stops only when the person cancels."""
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "tools" / "windows" / "supervisor" / "Install-Supervisor.ps1"

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="the script is Windows PowerShell")


def functions() -> str:
    text = SCRIPT.read_text(encoding="utf-8-sig")
    start = text.index("function Get-CheckedCredential")
    return text[start:text.index("$was = Get-CimInstance")]


def run(body: str) -> str:
    code = functions() + "\n" + body
    done = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", code], capture_output=True, text=True, errors="replace", timeout=120)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def test_a_wrong_password_is_asked_again_until_it_is_right():
    out = run("""
$script:n = 0
$ask = { $script:n++; "try$($script:n)" }
$check = { param($c) $c -eq 'try3' }
$got = Get-CheckedCredential -Ask $ask -Check $check 
"$got asked=$($script:n)"
""")
    assert out.splitlines()[-1] == "try3 asked=3"
    assert out.count("WARNING: the password is not right") == 2        # each wrong one is told


def test_cancelling_stops_the_asking_and_returns_nothing():
    out = run("""
$script:n = 0
$ask = { $script:n++; if ($script:n -lt 3) { 'bad' } else { $null } }
$check = { param($c) $false }
$got = Get-CheckedCredential -Ask $ask -Check $check 
"null=$($null -eq $got) asked=$($script:n)"
""")
    assert out.splitlines()[-1] == "null=True asked=3"


def test_an_account_that_cannot_be_checked_is_asked_again_not_a_crash():
    out = run("""
$script:n = 0
$ask = { $script:n++; if ($script:n -lt 2) { 'x' } else { $null } }
$check = { param($c) throw 'the domain cannot be contacted' }
$got = Get-CheckedCredential -Ask $ask -Check $check 
"null=$($null -eq $got) asked=$($script:n)"
""")
    assert out.splitlines()[-1] == "null=True asked=2"
    assert "the domain cannot be contacted" in out                      # the reason is shown, then it asks again


def test_a_password_that_is_not_the_account_s_is_refused():
    out = run("""
$secure = New-Object System.Security.SecureString
'not-a-real-password'.ToCharArray() | ForEach-Object { $secure.AppendChar($_) }
$cred = New-Object pscredential('.\\no-such-account-zz9', $secure)
Test-AccountPassword $cred
""")
    assert out == "False"
