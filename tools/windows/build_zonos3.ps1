<#
.SYNOPSIS
    Builds the ZONOS3-Mini native server and its two reference encoders (zonos3.cpp, the ggml/CUDA runtime Zyphra ships for machines without
    Mini-SGLang) and installs them in the zonos3 engine's environment, voice-engines\zonos3\bin, where voice/callbridge/engines/zonos3_tts_helper.py
    starts them.
.DESCRIPTION
    A maintainer step, like the other engines' environments. The source is the Zyphra/ZONOS3-Mini checkout at the commit below (Apache-2.0), kept
    beside the other engines' code in voice-engines\zonos3-repo with its three submodules at the commits it pins. Its configure step applies the
    project's ggml patches with `git apply`; a submodule taken from an archive is not a git worktree, and inside another repository `git apply
    --check` passes without patching anything, so the ggml folder becomes a repository of its own first. Only the three programs the engine
    runs are built, for the GPU architecture given.
    Needs: Visual Studio with the v143 toolset (tools\windows\vsenv.ps1), the CUDA toolkit, CMake, Ninja and a Rust toolchain (the text normaliser).
.PARAMETER Source
    The ZONOS3-Mini checkout. Default: voice-engines\zonos3-repo next to the venvs folder.
.PARAMETER Venvs
    The engines' venvs folder. Default: %APPDATA%\TaDaMoo\voice-engines (the voice service's default, voice.json `venvs_dir` overrides it).
.PARAMETER Arch
    CUDA architecture (only for -Backend cuda), 89 for an RTX 40, 120 for an RTX 50. Default: the one of the NVIDIA card of this PC (python -m serve.hw_profile --arch).
.EXAMPLE
    .\tools\windows\build_zonos3.ps1
#>
param(
    [string]$Venvs = (Join-Path $env:APPDATA 'TaDaMoo\voice-engines'),
    [string]$Source = '',
    [string]$Arch = '',
    [ValidateSet('', 'cuda', 'vulkan', 'cpu')]
    [string]$Backend = '',
    [string]$BuildRoot = ''
)

Set-StrictMode -Version 2
$ErrorActionPreference = 'Stop'

if (-not $Backend) {                                       # the backend of the card of this PC (serve/hw_profile.py): CUDA, Vulkan on an AMD card, else the CPU
    Push-Location (Join-Path $PSScriptRoot '..\..')
    try { $Backend = ("$(& (Join-Path (Get-Location) '.venv\Scripts\python.exe') -m serve.hw_profile --backend)").Trim() } finally { Pop-Location }
    if ($LASTEXITCODE -ne 0 -or -not $Backend) { throw 'Cannot read the card of this PC: give -Backend cuda, vulkan or cpu.' }
}
if ($Backend -eq 'cuda' -and -not $Arch) {                 # the card of this PC (serve/hw_profile.py): kernels are built for it, not for one fixed architecture
    Push-Location (Join-Path $PSScriptRoot '..\..')
    try { $Arch = (& (Join-Path (Get-Location) '.venv\Scripts\python.exe') -m serve.hw_profile --arch 2>$null) } finally { Pop-Location }
    if ($LASTEXITCODE -ne 0 -or -not $Arch) { throw 'No NVIDIA card found to build for: give -Arch (for example 8.9).' }
    $Arch = "$Arch".Trim()
    $Arch = $Arch.Replace('.', '')                          # this build takes it without the dot (89, 120)
}

# Zyphra/ZONOS3-Mini main at 2026-12-07; the weights are Zyphra/ZONOS3-Mini on Hugging Face at 2921b882 (serve/voice_catalog.py).
$Commit = '77a3bafdeb2eb2b99d1c15d2bf3339b6062bfc74'
$Targets = @('zonos3-server', 'zac-encoder-cli', 'spk-encoder-cli')

if (-not $Source) { $Source = Join-Path $Venvs 'zonos3-repo' }
if (-not (Test-Path (Join-Path $Source 'servers\ggml\CMakeLists.txt'))) {
    throw "No ZONOS3-Mini checkout at $Source. Clone https://github.com/Zyphra/ZONOS3-Mini at $Commit there, with its submodules."
}
$ggml = Join-Path $Source 'servers\ggml'
foreach ($sub in 'servers\ggml\ggml\CMakeLists.txt', 'third_party\zyphra-textnorm\Cargo.toml') {
    if (-not (Test-Path (Join-Path $Source $sub))) { throw "Submodule missing: $sub (git submodule update --init in $Source)." }
}
if (-not (Test-Path (Join-Path $ggml 'ggml\.git'))) {
    git -C (Join-Path $ggml 'ggml') init -q
    if ($LASTEXITCODE -ne 0) { throw 'git init of the ggml folder failed.' }
}

. (Join-Path $PSScriptRoot 'vsenv.ps1')
$build = Join-Path ($(if ($BuildRoot) { $BuildRoot } else { $ggml })) "build-$Backend"
$flags = @(switch ($Backend) {
    'cuda'   { @('-DGGML_CUDA=ON', "-DCMAKE_CUDA_ARCHITECTURES=$Arch") }
    'vulkan' { if (-not $env:VULKAN_SDK) { throw 'The Vulkan backend needs the Vulkan SDK (the VULKAN_SDK variable).' }; @('-DGGML_VULKAN=ON') }
    default  { @() }
})
cmake -S $ggml -B $build -G Ninja @flags -DCMAKE_BUILD_TYPE=Release
if ($LASTEXITCODE -ne 0) { throw 'CMake configure failed.' }
cmake --build $build --target @Targets
if ($LASTEXITCODE -ne 0) { throw 'Build failed.' }

$bin = Join-Path $Venvs 'zonos3\bin'
New-Item -ItemType Directory -Force $bin | Out-Null
foreach ($t in $Targets) { Copy-Item (Join-Path $build "$t.exe") $bin -Force }
Copy-Item (Join-Path $build 'bin\*.dll') $bin -Force
Write-Host "ZONOS3-Mini runtime installed in $bin ($($Targets -join ', '))"
