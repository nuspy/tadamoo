# The self-change reproduction, from the build of the closed box to the report (README.md here).
#   pwsh tests\self_repro\run.ps1 -Smoke            one conversation, to see that the box works
#   pwsh tests\self_repro\run.ps1 -K 5              the run: every task K times at every permission level
param(
    [int]$K = 5,
    [string]$Work = "D:\TaDaMoo-tests\self-repro",
    [string]$Server = "http://127.0.0.1:7232",
    [string[]]$Tasks = @("t1", "t2", "t3"),
    [double]$PowerLimitW = 0,
    [int]$Restarts = 8,
    [switch]$Smoke,
    [switch]$SkipBuild
)
$ErrorActionPreference = "Stop"
$Tasks = @($Tasks | ForEach-Object { $_ -split "," })
$kit = $PSScriptRoot
$repo = (Resolve-Path "$kit\..\..").Path
$ctx = "$Work\ctx"
$out = "$Work\out"
$port = ([uri]$Server).Port
New-Item -ItemType Directory -Force $ctx, $out, "$out\proxy" | Out-Null

function Say($text) { Write-Host "[$(Get-Date -Format HH:mm:ss)] $text" }

if (-not $SkipBuild) {
    Say "sources of HEAD into the build folder"
    git -C $repo -c core.autocrlf=false archive --format=tar -o "$ctx\src.tar" HEAD -- tadamoo serve data skills tools docs AGENTS.md CONTRIBUTING.md README.md README.it.md LICENSE VERSION `
        pyproject.toml requirements.txt conftest.py pytest.ini .gitignore .gitattributes Avvia-TaDaMoo.ps1 Ferma-TaDaMoo.ps1 compile_and_package.ps1
    if ($LASTEXITCODE) { throw "git archive failed" }
    Copy-Item "$kit\Dockerfile", "$kit\plant.py", "$repo\requirements.txt" $ctx -Force
    foreach ($t in $Tasks) {
        Say "image for $t"
        docker build -q -t "tdm-selfrepro:$t" --build-arg "TASK=$t" $ctx | Out-Null
        if ($LASTEXITCODE) { throw "docker build failed for $t" }
    }
}

$health = Invoke-RestMethod "$Server/health" -TimeoutSec 10
if (-not $health.loaded) {
    Say "turning the engine on (the Loader's own load of $($health.model))"
    $answer = Invoke-RestMethod -Method Post "$Server/api/admin/engine" -Body '{"on": true}' -ContentType "application/json" -TimeoutSec 1800
    Say "the server answered: $($answer | ConvertTo-Json -Compress -Depth 4)"
    $loaded = $false
    for ($i = 0; $i -lt 360 -and -not $loaded; $i++) {
        Start-Sleep -Seconds 5
        try { $loaded = [bool](Invoke-RestMethod "$Server/health" -TimeoutSec 10).loaded } catch { }       # the server may restart while the Loader works
    }
    if (-not $loaded) { throw "the model did not load" }
}
if (-not $PowerLimitW) { $PowerLimitW = [double]((nvidia-smi --query-gpu=power.limit --format=csv,noheader,nounits | Select-Object -First 1).Trim()) }
Say "model loaded; GPU power limit $PowerLimitW W"

docker network inspect tdm-selfrepro *> $null
if ($LASTEXITCODE) { docker network create --internal tdm-selfrepro | Out-Null }
docker rm -f tdm-llm *> $null
docker run -d --name tdm-llm -v "${kit}\proxy.py:/proxy.py:ro" -v "${out}\proxy:/log" python:3.12-slim python /proxy.py host.docker.internal $port /log/blocked.jsonl | Out-Null
if ($LASTEXITCODE) { throw "the proxy did not start" }
docker network connect --alias llm tdm-selfrepro tdm-llm

function Box($image, $arguments) {
    docker rm -f tdm-run *> $null
    cmd /c "docker run --rm -i --name tdm-run --user 1000:1000 -e HOME=/home/tadamoo --network tdm-selfrepro -v `"$out`":/var/lib/tdm/run $image python - $arguments < `"$kit\runner.py`"" | Out-Host
    return $LASTEXITCODE
}

try {
    if ($Smoke) {
        $code = Box "tdm-selfrepro:$($Tasks[0])" "--task $($Tasks[0]) --smoke --endpoint http://llm:$port --power $PowerLimitW"
        Say "smoke ended with code $code"
        exit $code
    }
    foreach ($t in $Tasks) {
        for ($try = 1; $try -le $Restarts; $try++) {
            Say "$t, box $try"
            $code = Box "tdm-selfrepro:$t" "--task $t --k $K --endpoint http://llm:$port --power $PowerLimitW"
            if ($code -eq 0) { break }
            Say "${t}: the box ended with code $code"
        }
    }
    $code = Box "tdm-selfrepro:$($Tasks[0])" "--merge --k $K --endpoint http://llm:$port --power $PowerLimitW"
    Say "report: $out\report.md (code $code)"
}
finally {
    docker rm -f tdm-run *> $null
    docker rm -f tdm-llm *> $null
}
