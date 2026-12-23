<#
.SYNOPSIS
    Builds mmcv 2.0.1 with its CUDA ops from source into the avatar environment (%APPDATA%\TaDaMoo\voice-engines\avatar).
.DESCRIPTION
    mmpose and mmdet (DWPose, used by the avatar) need `mmcv>=2.0.0rc4,<2.1.0` with `mmcv._ext`; mmcv-lite does not have it and no wheel exists
    for the PyTorch/CUDA of the avatar environment. The build needs the settings below (voice/avatar/SETUP-VENV.md explains each one):
    the VS 14.44 toolset (a newer one makes nvcc's cudafe++ crash), C++17, LEAN_AND_MEAN, the GPU architecture, and three source patches
    (`#include <torch/script.h>` becomes `<torch/types.h>`). Run `python -m serve.voice_engines_env install --engine avatar` first: it creates
    the environment and installs the packages this build is added to.
    Needs: Visual Studio with the v143 toolset, the CUDA toolkit, Ninja.
.PARAMETER Python
    The avatar environment's Python. Default: %APPDATA%\TaDaMoo\voice-engines\avatar\Scripts\python.exe.
.PARAMETER Backend
    cuda (an NVIDIA card: the operations are compiled for the GPU) or cpu (they are compiled without CUDA, for MuseTalk on the processor: slower, not real time).
    Default: cuda on a PC with an NVIDIA card, else cpu (python -m serve.hw_profile --backend; an AMD card also gets cpu: mmcv has no Vulkan or DirectML operations).
.PARAMETER Arch
    CUDA architecture, as TORCH_CUDA_ARCH_LIST. Default: the one of the NVIDIA card of this PC (python -m serve.hw_profile --arch).
.PARAMETER VcVars
    vcvarsall.bat of Visual Studio. Default: found with vswhere.
.PARAMETER CudaHome
    The CUDA toolkit. Default: the CUDA_PATH variable.
.PARAMETER Work
    A folder for the source. Default: a new folder under %TEMP%.
.EXAMPLE
    .\tools\windows\build_mmcv.ps1
#>
param(
    [string]$Python = (Join-Path $env:APPDATA 'TaDaMoo\voice-engines\avatar\Scripts\python.exe'),
    [string]$Arch = '',
    [ValidateSet('', 'cuda', 'cpu')]
    [string]$Backend = '',
    [string]$VcVars = '',
    [string]$CudaHome = $env:CUDA_PATH,
    [string]$Work = ''
)

Set-StrictMode -Version 2
$ErrorActionPreference = 'Stop'

if (-not $Backend) {                                       # the backend of the card of this PC (serve/hw_profile.py); mmcv has only CUDA and CPU
    Push-Location (Join-Path $PSScriptRoot '..\..')
    try { $Backend = ("$(& (Join-Path (Get-Location) '.venv\Scripts\python.exe') -m serve.hw_profile --backend)").Trim() } finally { Pop-Location }
    if ($LASTEXITCODE -ne 0 -or -not $Backend) { throw 'Cannot read the card of this PC: give -Backend cuda or cpu.' }
    if ($Backend -ne 'cuda') { $Backend = 'cpu' }
}
if ($Backend -eq 'cuda' -and -not $Arch) {                 # the card of this PC (serve/hw_profile.py): kernels are built for it, not for one fixed architecture
    Push-Location (Join-Path $PSScriptRoot '..\..')
    try { $Arch = (& (Join-Path (Get-Location) '.venv\Scripts\python.exe') -m serve.hw_profile --arch 2>$null) } finally { Pop-Location }
    if ($LASTEXITCODE -ne 0 -or -not $Arch) { throw 'No NVIDIA card found to build for: give -Arch (for example 8.9).' }
    $Arch = "$Arch".Trim()
}

if (-not (Test-Path $Python)) { throw "No avatar environment at ${Python}: run 'python -m serve.voice_engines_env install --engine avatar' first." }
if ($Backend -eq 'cuda' -and (-not $CudaHome -or -not (Test-Path (Join-Path $CudaHome 'bin\nvcc.exe')))) { throw 'No CUDA toolkit: set -CudaHome or CUDA_PATH.' }
if (-not $VcVars) {
    $vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
    if (-not (Test-Path $vswhere)) { throw 'No Visual Studio found: give -VcVars.' }
    $install = & $vswhere -latest -products * -property installationPath
    $VcVars = Join-Path $install 'VC\Auxiliary\Build\vcvarsall.bat'
}
if (-not (Test-Path $VcVars)) { throw "No vcvarsall.bat at $VcVars" }
if (-not $Work) { $Work = Join-Path $env:TEMP ('mmcv-build-' + [guid]::NewGuid().ToString('N').Substring(0, 8)) }
New-Item -ItemType Directory -Force -Path $Work | Out-Null

& $Python -m pip uninstall -y mmcv-lite mmcv | Out-Null
& $Python -m pip download 'mmcv==2.0.1' --no-binary ':all:' --no-deps --no-build-isolation -d $Work
if ($LASTEXITCODE) { throw 'The mmcv source could not be downloaded.' }
$archive = Get-ChildItem $Work -Filter 'mmcv-2.0.1*.tar.gz' | Select-Object -First 1
tar -xzf $archive.FullName -C $Work
$src = Join-Path $Work 'mmcv-2.0.1'
foreach ($f in 'spconv_utils.h', 'spconv_ops_cuda.cu', 'sparse_pool_ops_cuda.cu') {
    Get-ChildItem $src -Recurse -Filter $f | ForEach-Object {
        (Get-Content $_.FullName -Raw).Replace('#include <torch/script.h>', '#include <torch/types.h>') | Set-Content $_.FullName -NoNewline
    }
}

$cudaLines = if ($Backend -eq 'cuda') {
@"
set "FORCE_CUDA=1"
set "NVCC_PREPEND_FLAGS=-allow-unsupported-compiler -std=c++17 -DWIN32_LEAN_AND_MEAN -Xcompiler /Zc:preprocessor"
set "TORCH_CUDA_ARCH_LIST=$Arch"
set "CUDA_HOME=$CudaHome"
"@
} else {
@"
set "FORCE_CUDA=0"
"@
}
$bat = Join-Path $Work 'build.bat'
@"
@echo off
call "$VcVars" x64 -vcvars_ver=14.44
set "_CL_=/std:c++17 /DWIN32_LEAN_AND_MEAN"
set "CL="
set "MMCV_WITH_OPS=1"
set "DISTUTILS_USE_SDK=1"
$cudaLines
set "MAX_JOBS=$([Environment]::ProcessorCount)"
"$Python" -m pip install "$src" --no-build-isolation
"@ | Set-Content $bat -Encoding ASCII
cmd /c $bat
if ($LASTEXITCODE) { throw "The mmcv build failed (code $LASTEXITCODE)." }
& $Python -c "import mmcv._ext; print('mmcv ops ok')"
