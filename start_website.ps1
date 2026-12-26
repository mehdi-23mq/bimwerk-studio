$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$python = Join-Path $projectRoot ".venv\Scripts\python.exe"
$frontend = Join-Path $projectRoot "frontend"
$nodePrograms = Join-Path $env:LOCALAPPDATA "Programs"

if (!(Test-Path $python)) {
    throw "Die virtuelle Python-Umgebung fehlt. Führe zuerst 'py -m venv .venv' und 'pip install -r requirements.txt' aus."
}

$nodeCommand = Get-Command node.exe -ErrorAction SilentlyContinue
if (!$nodeCommand) {
    $portableNode = Get-ChildItem -Path $nodePrograms -Directory -Filter "node-v*-win-x64" -ErrorAction SilentlyContinue |
        Sort-Object Name -Descending |
        Select-Object -First 1
    if ($portableNode -and (Test-Path (Join-Path $portableNode.FullName "node.exe"))) {
        $env:PATH = "$($portableNode.FullName);$env:PATH"
    }
}

$npmCommand = Get-Command npm.cmd -ErrorAction SilentlyContinue
if (!$npmCommand) {
    throw "Node.js wurde nicht gefunden. Installiere Node.js LTS und starte dieses Skript erneut."
}

Push-Location $frontend
try {
    if (!(Test-Path (Join-Path $frontend "node_modules"))) {
        & $npmCommand.Source install
        if ($LASTEXITCODE -ne 0) {
            throw "npm install ist fehlgeschlagen."
        }
    }
    & $npmCommand.Source run build
    if ($LASTEXITCODE -ne 0) {
        throw "Der Website-Build ist fehlgeschlagen."
    }
}
finally {
    Pop-Location
}

Set-Location $projectRoot
& $python -m uvicorn api:app --host 127.0.0.1 --port 8000
