<#
.SYNOPSIS
    The local release: commit what is named, send it to the harness's copy, rebuild what changed there, try it, then stop TaDaMoo, put the new files in place and start it again.
    The full release is another thing (only from the development repository). See docs/local-release.md.
.PARAMETER Plan
    Only says what a release would do now.
.PARAMETER Commit
    Paths of this repository to commit first (never "everything"); with -Message.
.PARAMETER Message
    The commit message.
.PARAMETER SkipTests
    Do not run the engine's CPU tests after building it.
.PARAMETER MoveApps
    Also move the tray icon and the desktop app to run from the copy (and the tray's start at login).
#>
param([switch]$Plan, [string[]]$Commit = @(), [string]$Message = '', [switch]$SkipTests, [switch]$MoveApps)
$py = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
$argv = @('-m', 'tadamoo.local_release', $(if ($Plan) { 'plan' } else { 'run' }))
foreach ($c in $Commit) { $argv += @('--commit', $c) }
if ($Message) { $argv += @('-m', $Message) }
if ($SkipTests) { $argv += '--skip-tests' }
if ($MoveApps) { $argv += '--move-apps' }
Set-Location $PSScriptRoot
& $py @argv
exit $LASTEXITCODE
