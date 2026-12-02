<#
.SYNOPSIS
    Puts the TaDaMoo supervisor in NSSM's place as the "TaDaMoo" service and registers the tray icon.
    Run once from an elevated PowerShell; the account and password of the existing service stay as they are.

.DESCRIPTION
    1. builds TaDaMooSupervisor.exe and TaDaMooTray.exe (bin\out in their folders);
    2. stops the TaDaMoo service (the server unloads its model first) and points it at TaDaMooSupervisor.exe --service;
    3. starts the service again and starts the tray icon in the person's own, not elevated, session.
    -NoBuild skips step 1.
#>
param([switch]$NoBuild)
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$windows = Split-Path -Parent $here
$sup = Join-Path $here 'bin\out\TaDaMooSupervisor.exe'
$tray = Join-Path $windows 'tray\bin\out\TaDaMooTray.exe'

$principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'Run this from an elevated PowerShell (the service is changed once).' }

if (-not $NoBuild) {
    dotnet build -c Release -o (Join-Path $here 'bin\out') $here
    if ($LASTEXITCODE) { throw 'the supervisor did not build' }
    dotnet build -c Release -o (Join-Path $windows 'tray\bin\out') (Join-Path $windows 'tray')
    if ($LASTEXITCODE) { throw 'the tray icon did not build' }
}
foreach ($f in $sup, $tray) { if (-not (Test-Path $f)) { throw "$f is missing" } }

if (Get-Service TaDaMoo -ErrorAction SilentlyContinue) {
    Stop-Service TaDaMoo
    sc.exe config TaDaMoo binPath= "`"$sup`" --service" | Out-Null
    if ($LASTEXITCODE) { throw 'sc.exe config failed' }
} else {
    throw 'there is no TaDaMoo service to take over: install TaDaMoo as a service first (docs/windows-service.md)'
}
Start-Service TaDaMoo
& $sup status

# the icon belongs to the person's session, not to this elevated shell: explorer starts it with the person's normal rights
Start-Process explorer.exe -ArgumentList "`"$tray`""
Write-Host 'The supervisor runs as the TaDaMoo service; the tray icon starts now and at every login.'
