<#
.SYNOPSIS
    Builds causal-conv1d with its CUDA kernels from source into the decision environment (%APPDATA%\TaDaMoo\voice-engines\decision).
.DESCRIPTION
    The decision engines (Qwen3.5, LFM2, Granite 4.0 hybrid) have a short convolution in the layers that replace attention. With causal-conv1d installed
    they run it as one CUDA kernel; without it they fall back to a slow PyTorch loop. No wheel exists for this PyTorch/CUDA on Windows, so it is built here
    for one GPU architecture only. The settings are the ones build_mmcv.ps1 needs: the VS 14.44 toolset (a newer one makes nvcc's cudafe++ crash), C++17,
    LEAN_AND_MEAN. Run `python -m serve.voice_engines_env install --engine decision` first: it makes the environment and installs the packages.
    Needs: Visual Studio with the v143 toolset, the CUDA toolkit, Ninja.
.PARAMETER Python
    The decision environment's Python. Default: %APPDATA%\TaDaMoo\voice-engines\decision\Scripts\python.exe.
.PARAMETER Arch
    CUDA architecture, as TORCH_CUDA_ARCH_LIST. Default: the one of the NVIDIA card of this PC (python -m serve.hw_profile --arch).
.PARAMETER VcVars
    vcvarsall.bat of Visual Studio. Default: found with vswhere.
.PARAMETER CudaHome
    The CUDA toolkit. Default: the CUDA_PATH variable.
.PARAMETER Work
    A folder for the source. Default: a new folder under %TEMP%.
.EXAMPLE
    .\tools\windows\build_causal_conv1d.ps1
#>
param(
    [string]$Python = (Join-Path $env:APPDATA 'TaDaMoo\voice-engines\decision\Scripts\python.exe'),
    [string]$Arch = '',
    [string]$VcVars = '',
    [string]$CudaHome = $env:CUDA_PATH,
    [string]$Work = ''
)

Set-StrictMode -Version 2
$ErrorActionPreference = 'Stop'

if (-not $Arch) {                                          # the card of this PC (serve/hw_profile.py): kernels are built for it, not for one fixed architecture
    Push-Location (Join-Path $PSScriptRoot '..\..')
    try { $Arch = (& (Join-Path (Get-Location) '.venv\Scripts\python.exe') -m serve.hw_profile --arch 2>$null) } finally { Pop-Location }
    if ($LASTEXITCODE -ne 0 -or -not $Arch) { throw 'No NVIDIA card found to build for: give -Arch (for example 8.9).' }
    $Arch = "$Arch".Trim()
}

if (-not (Test-Path $Python)) { throw "No decision environment at ${Python}: run 'python -m serve.voice_engines_env install --engine decision' first." }
if (-not $CudaHome -or -not (Test-Path (Join-Path $CudaHome 'bin\nvcc.exe'))) { throw 'No CUDA toolkit: set -CudaHome or CUDA_PATH.' }
if (-not $VcVars) {
    $vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
    if (-not (Test-Path $vswhere)) { throw 'No Visual Studio found: give -VcVars.' }
    $install = & $vswhere -latest -products * -property installationPath
    $VcVars = Join-Path $install 'VC\Auxiliary\Build\vcvarsall.bat'
}
if (-not (Test-Path $VcVars)) { throw "No vcvarsall.bat at $VcVars" }
if (-not $Work) { $Work = Join-Path $env:TEMP ('causal-conv1d-build-' + [guid]::NewGuid().ToString('N').Substring(0, 8)) }
New-Item -ItemType Directory -Force -Path $Work | Out-Null

& $Python -m pip download 'causal-conv1d==1.7.0' --no-binary ':all:' --no-deps --no-build-isolation -d $Work
if ($LASTEXITCODE) { throw 'The causal-conv1d source could not be downloaded.' }
$archive = Get-ChildItem $Work -Filter 'causal_conv1d-1.7.0*.tar.gz' | Select-Object -First 1
& (Join-Path $env:SystemRoot 'System32\tar.exe') -xzf $archive.FullName -C $Work
$src = Join-Path $Work 'causal_conv1d-1.7.0'

# one architecture instead of the list setup.py builds for (CUDA 13 no longer knows the old ones, and each one more is minutes of compiling)
$sm = $Arch.Replace('.', '')
$patch = @"
import re, sys
path = sys.argv[1]
text = open(path, encoding='utf-8').read()
seen = []
def swap(m):
    indent = m.group(1)
    if seen:
        return indent + 'pass'
    seen.append(1)
    return indent + 'cc_flag.append("-gencode")\n' + indent + 'cc_flag.append("arch=compute_$sm,code=sm_$sm")'
text = re.sub(r'([ \t]+)cc_flag\.append\("-gencode"\)\n[ \t]+cc_flag\.append\("arch=compute_\d+,code=sm_\d+"\)', swap, text)
open(path, 'w', encoding='utf-8').write(text)
"@
$patchFile = Join-Path $Work 'patch_setup.py'
Set-Content $patchFile $patch -Encoding ASCII
& $Python $patchFile (Join-Path $src 'setup.py')

$bat = Join-Path $Work 'build.bat'
@"
@echo off
call "$VcVars" x64 -vcvars_ver=14.44
set "_CL_=/std:c++17 /DWIN32_LEAN_AND_MEAN"
set "CL="
set "DISTUTILS_USE_SDK=1"
set "CAUSAL_CONV1D_FORCE_BUILD=TRUE"
set "NVCC_PREPEND_FLAGS=-allow-unsupported-compiler -std=c++17 -DWIN32_LEAN_AND_MEAN -Xcompiler /Zc:preprocessor"
set "TORCH_CUDA_ARCH_LIST=$Arch"
set "CUDA_HOME=$CudaHome"
set "MAX_JOBS=$([Environment]::ProcessorCount)"
"$Python" -m pip install "$src" --no-build-isolation
"@ | Set-Content $bat -Encoding ASCII
cmd /c $bat
if ($LASTEXITCODE) { throw "The causal-conv1d build failed (code $LASTEXITCODE)." }
& $Python -c "import causal_conv1d; from causal_conv1d import causal_conv1d_fn; print('causal-conv1d ok')"

# mamba-ssm: only its Triton kernels (selective_state_update, the chunked scan of Mamba-2); the CUDA extension of Mamba-1 is not built
& $Python -m pip download 'mamba-ssm==2.3.2.post1' --no-binary ':all:' --no-deps --no-build-isolation -d $Work
if ($LASTEXITCODE) { throw 'The mamba-ssm source could not be downloaded.' }
$archive = Get-ChildItem $Work -Filter 'mamba_ssm-2.3.2*.tar.gz' | Select-Object -First 1
& (Join-Path $env:SystemRoot 'System32	ar.exe') -xzf $archive.FullName -C $Work
$mamba = Get-ChildItem $Work -Directory -Filter 'mamba_ssm-2.3.2*' | Select-Object -First 1
$scan = Join-Path $mamba.FullName 'mamba_ssm\ops\selective_scan_interface.py'
$text = [IO.File]::ReadAllText($scan)
$text = $text.Replace("`nimport selective_scan_cuda`n", "`ntry:`n    import selective_scan_cuda`nexcept ImportError:        # the Mamba-1 kernel is not built: Mamba-2 does not use it`n    selective_scan_cuda = None`n")
[IO.File]::WriteAllText($scan, $text)
$env:MAMBA_SKIP_CUDA_BUILD = 'TRUE'
& $Python -m pip install $mamba.FullName --no-build-isolation --no-deps
if ($LASTEXITCODE) { throw "The mamba-ssm installation failed (code $LASTEXITCODE)." }
& $Python -c "from mamba_ssm.ops.triton.ssd_combined import mamba_chunk_scan_combined; from mamba_ssm.ops.triton.selective_state_update import selective_state_update; print('mamba-ssm ok')"
