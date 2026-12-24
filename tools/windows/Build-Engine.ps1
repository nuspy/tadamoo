<#
.SYNOPSIS
    Builds the engine (basalt, basalt-bench, basalt-device, basalt-vision) and its tests in a source tree: the programs land in build-win\stage. Used by the local release
    (tadamoo/local_release.py) on the harness's copy; it never installs: the programs stay in stage until the release replaces the ones in bin.
.PARAMETER Root
    The source tree to build. Default: the folder this script's repository lives in.
.PARAMETER Jobs
    Parallel jobs.
#>
param(
    [string]$Root = (Split-Path -Parent (Split-Path -Parent $PSScriptRoot)),
    [int]$Jobs = 16
)
$ErrorActionPreference = 'Stop'
Set-Location $Root
. (Join-Path $Root 'tools\windows\vsenv.ps1')
foreach ($v in 'CL', '_CL_') { Remove-Item "env:$v" -ErrorAction SilentlyContinue }
$cuda = $env:CUDA_PATH.Replace('\', '/')
$Build = Join-Path $Root 'build-win'
$stage = Join-Path $Build 'stage'
(Get-Process -Id $PID).PriorityClass = 'BelowNormal'
cmake -S . -B $Build -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_CUDA_ARCHITECTURES=120 -DCMAKE_C_COMPILER=cl `
    -DCMAKE_CXX_COMPILER=cl "-DCMAKE_CUDA_COMPILER=$cuda/bin/nvcc.exe" "-DCUDAToolkit_ROOT=$cuda" -DBUILD_TESTING=ON `
    "-DBASALT_BIN_DIR=$($stage.Replace('\', '/'))" "-DBASALT_MODELS=all" -DBASALT_PYTHON_ENV=OFF     # the copy's .venv runs the program in use: a build never changes it
if ($LASTEXITCODE) { Write-Host "CONFIGURE FAILED $LASTEXITCODE"; exit 1 }
# the tests are built with the programs: the release runs them before it installs
cmake --build $Build --parallel $Jobs
if ($LASTEXITCODE) { Write-Host "BUILD FAILED $LASTEXITCODE"; exit 2 }
Write-Host "BUILD OK: the programs and the tests"
