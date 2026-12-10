# Builds the engine and puts it in bin\ only when every test that needs no GPU passes.
#
#   .\tools\windows\build_engine.ps1 [-Build D:\path\build] [-Jobs 12] [-Models all|"qwen4exp;deepseek41"] [-NoInstall]
#
# The programs are linked into <build>\stage (BASALT_BIN_DIR), never straight into bin\, which a running server uses.
# Then: the engine's CPU tests (ctest -L cpu, which includes every Basalt-Plus feature test the configure insists on),
# the converter's and the tools' tests, and the server's. Only when all pass are the new programs copied into bin\; a
# program in use there is renamed to <name>.old first (Windows lets a running program's file be renamed), so the next
# start of the engine takes the new one. Any failure stops the script and leaves bin\ as it was.
param(
    [string]$Build = '',
    [int]$Jobs = 8,
    [string]$Models = 'all',
    [switch]$NoInstall
)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
if (-not $Build) { $Build = Join-Path $root 'build-win' }
$stage = Join-Path $Build 'stage'
$exes = 'basalt.exe', 'basalt-bench.exe', 'basalt-probe.exe', 'basalt-vision.exe'
Set-Location $root
. (Join-Path $root 'tools\windows\vsenv.ps1')
foreach ($v in 'CL', '_CL_') { Remove-Item "env:$v" -ErrorAction SilentlyContinue }
$cuda = $env:CUDA_PATH -replace '\\', '/'
New-Item -ItemType Directory -Force $stage | Out-Null
(Get-Process -Id $PID).PriorityClass = 'BelowNormal'

Write-Host '== configure and build'
cmake -S . -B $Build -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_CUDA_ARCHITECTURES=120 -DCMAKE_C_COMPILER=cl `
    -DCMAKE_CXX_COMPILER=cl "-DCMAKE_CUDA_COMPILER=$cuda/bin/nvcc.exe" "-DCUDAToolkit_ROOT=$cuda" -DBUILD_TESTING=ON `
    "-DBASALT_BIN_DIR=$($stage -replace '\\', '/')" "-DBASALT_MODELS=$Models"
if ($LASTEXITCODE) { throw "configure failed ($LASTEXITCODE): a Basalt-Plus feature test may be missing (see the message above)" }
cmake --build $Build --parallel $Jobs
if ($LASTEXITCODE) { throw "build failed ($LASTEXITCODE): bin\ is unchanged" }
# the tests run at normal priority: what they start inherits it, and a browser test at a low priority loses its timing to the rest of the machine
(Get-Process -Id $PID).PriorityClass = 'Normal'

Write-Host '== the engine''s CPU tests'
ctest --test-dir $Build -L cpu -j $Jobs --output-on-failure --timeout 900
if ($LASTEXITCODE) { throw "engine tests failed: bin\ is unchanged" }

Write-Host '== the tools'' and the server''s tests'
$py = Join-Path $root '.venv\Scripts\python.exe'
$env:PYTHONUTF8 = '1'
& $py -m pytest -q -p no:cacheprovider tools serve/tests --no-header --ignore-glob='serve/tests/test_*_page.py'
if ($LASTEXITCODE) { throw "tools or server tests failed: bin\ is unchanged" }
# the page tests, many in a real browser, in a process of their own: what earlier tests leave running does not slow them.
# The ones that fail are run once more, in a new process: a test that fails twice stops the script; one that passes the second time is named.
$pages = Get-ChildItem (Join-Path $root 'serve/tests') -Filter 'test_*_page.py' | ForEach-Object FullName
$cache = Join-Path $Build 'pytest-pages'
& $py -m pytest -q -o "cache_dir=$cache" --cache-clear $pages --no-header
if ($LASTEXITCODE) {
    Write-Host '== the page tests that failed, once more'
    & $py -m pytest -q -o "cache_dir=$cache" --lf -rA $pages --no-header
    if ($LASTEXITCODE) { throw "page tests failed twice: bin\ is unchanged" }
    Write-Host 'PAGE TESTS PASSED ON THE SECOND RUN (listed above as PASSED)'
}

if ($NoInstall) { 'ALL TESTS PASSED (not installed: -NoInstall)'; return }
Write-Host '== install into bin\'
foreach ($f in $exes) {
    $new = Join-Path $stage $f
    if (-not (Test-Path $new)) { continue }
    $dst = Join-Path $root "bin\$f"
    if (Test-Path $dst) {
        try { Copy-Item $new $dst -Force -ErrorAction Stop; continue }
        catch { Move-Item $dst "$dst.old" -Force }   # in use: the running program keeps the renamed file
    }
    Copy-Item $new $dst -Force
}
'ALL TESTS PASSED, installed into bin\'
