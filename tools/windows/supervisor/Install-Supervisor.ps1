<#
.SYNOPSIS
    Installs the TaDaMoo supervisor as the Windows service "TaDaMooSupervisor" (shown as "TaDaMoo Supervisor") and registers the tray icon.
    Run once from an elevated PowerShell.

.DESCRIPTION
    1. builds TaDaMooSupervisor.exe and TaDaMooTray.exe (bin\out in their folders);
    2. stops and deletes the old service named "TaDaMoo" (NSSM, or the supervisor under its old name) when there is one;
    3. creates the TaDaMooSupervisor service, or points an existing one at the new build. The service runs as the person's own account
       (it starts the server in the person's folders): Windows asks the account's password once, in its own dialog;
    4. starts the service and starts the tray icon in the person's own, not elevated, session.
    5. registers the desktop helper (scheduled task at this user's logon) that opens pages, files and windows on the desktop for the service.
    -NoBuild skips step 1.
#>
param([switch]$NoBuild)
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$windows = Split-Path -Parent $here
$sup = Join-Path $here 'bin\out\TaDaMooSupervisor.exe'
$tray = Join-Path $windows 'tray\bin\out\TaDaMooTray.exe'
$name = 'TaDaMooSupervisor'
$display = 'TaDaMoo Supervisor'
$old = 'TaDaMoo'

$principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'Run this from an elevated PowerShell (the service is changed once).' }

if (-not $NoBuild) {
    dotnet build -c Release -o (Join-Path $here 'bin\out') $here
    if ($LASTEXITCODE) { throw 'the supervisor did not build' }
    dotnet build -c Release -o (Join-Path $windows 'tray\bin\out') (Join-Path $windows 'tray')
    if ($LASTEXITCODE) { throw 'the tray icon did not build' }
}
# an installed copy carries the programs published beside the desktop app (the setup runs this with -NoBuild)
$published = Join-Path $windows 'desktop\publish'
if (-not (Test-Path $sup) -and (Test-Path (Join-Path $published 'TaDaMooSupervisor.exe'))) { $sup = Join-Path $published 'TaDaMooSupervisor.exe' }
if (-not (Test-Path $tray) -and (Test-Path (Join-Path $published 'TaDaMooTray.exe'))) { $tray = Join-Path $published 'TaDaMooTray.exe' }
foreach ($f in $sup, $tray) { if (-not (Test-Path $f)) { throw "$f is missing" } }

$account = "$env:USERDOMAIN\$env:USERNAME"

# The password is checked against the account before the service is made (New-Service does not check it, and a wrong one would fail at the first start): the
# window opens again until the password is right, and stops only when the person cancels it. $Ask returns a credential or $null (cancelled); $Check says if it is right.
function Get-CheckedCredential([scriptblock]$Ask, [scriptblock]$Check) {
    while ($true) {
        $cred = & $Ask
        if (-not $cred) { return $null }
        $why = ''
        try { if (& $Check $cred) { return $cred }; $why = 'the password is not right for this account' } catch { $why = $_.Exception.Message }
        Write-Warning "$why. Try again, or cancel to leave the service uninstalled."
    }
}

function Test-AccountPassword([pscredential]$Cred) {
    Add-Type -AssemblyName System.DirectoryServices.AccountManagement
    $domain, $name = $Cred.UserName -split '\\', 2
    if (-not $name) { $name = $domain; $domain = $env:COMPUTERNAME }
    $local = $domain -in '.', $env:COMPUTERNAME
    $ctx = if ($local) { New-Object System.DirectoryServices.AccountManagement.PrincipalContext('Machine', $env:COMPUTERNAME) }
           else { New-Object System.DirectoryServices.AccountManagement.PrincipalContext('Domain', $domain) }
    try { return $ctx.ValidateCredentials($name, $Cred.GetNetworkCredential().Password) } finally { $ctx.Dispose() }
}
$was = Get-CimInstance Win32_Service -Filter "Name='$old'" -ErrorAction SilentlyContinue
if ($was) {
    if ($was.StartName -and $was.StartName -notmatch '^(LocalSystem|NT AUTHORITY\\)') { $account = $was.StartName -replace '^\.\\', "$env:COMPUTERNAME\" }
    if ($was.State -ne 'Stopped') { Stop-Service $old -Force }
    sc.exe delete $old | Out-Null
    if ($LASTEXITCODE) { throw "sc.exe delete $old failed" }
    Write-Host "The old service $old is deleted."
}

$existing = Get-CimInstance Win32_Service -Filter "Name='$name'" -ErrorAction SilentlyContinue
if ($existing) {
    # An existing service is pointed at this build through WMI: the path with its quotes goes as a value, not through a command line that a shell may cut.
    if ($existing.State -ne 'Stopped') { Stop-Service $name -Force }
    $done = Invoke-CimMethod -InputObject $existing -MethodName Change -Arguments @{ DisplayName = $display; PathName = "`"$sup`" --service" }
    if ($done.ReturnValue) {
        $why = @{ 2 = 'access denied'; 3 = 'dependent services are running'; 5 = 'the service cannot accept the command'; 8 = 'unknown failure'; 14 = 'the service is marked for deletion'; 15 = 'the account of the service is not valid' }[[int]$done.ReturnValue]
        throw "changing the $display service to $sup failed: Win32_Service.Change returned $($done.ReturnValue)$(if ($why) { " ($why)" })"
    }
    Write-Host "The $display service now points at $sup."
} else {
    $cred = Get-CheckedCredential -Ask { Get-Credential -UserName $account -Message "The account the $display service runs as (the server starts in its folders)" } -Check { param($c) Test-AccountPassword $c }
    if (-not $cred) { throw "cancelled: the $display service was not installed" }
    New-Service -Name $name -DisplayName $display -BinaryPathName "`"$sup`" --service" -StartupType Automatic -Credential $cred `
        -Description 'Starts TaDaMoo at boot, starts it again when it falls, and takes the tray icon''s commands.' | Out-Null
}
Start-Service $name
& $sup status

# the icon belongs to the person's session, not to this elevated shell: explorer starts it with the person's normal rights
Start-Process explorer.exe -ArgumentList "`"$tray`""
# the desktop helper: opens pages, files and windows on the person's desktop for the service (scheduled task at this user's logon)
$root = Split-Path -Parent (Split-Path -Parent $windows)
$py = Join-Path $root '.venv\Scripts\python.exe'
if (Test-Path $py) { Push-Location $root; & $py -m tadamoo.desktop.helper --register; Pop-Location }
else { Write-Warning "no .venv in $root`: register the desktop helper later with: python -m tadamoo.desktop.helper --register" }
Write-Host "The supervisor runs as the $display service; the tray icon starts now and at every login."
