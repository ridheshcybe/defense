# SentinelFusion live demo: one command from the repo root.
#   powershell -ExecutionPolicy Bypass -File scripts\demo.ps1          # prepare (first time) + start
#   powershell -ExecutionPolicy Bypass -File scripts\demo.ps1 -Rebuild # retrain the demo model
param([switch]$Rebuild)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$py = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path $py)) { throw "Python venv not found at $py (see HANDOFF.md: how to run)." }

if ($Rebuild -or -not (Test-Path 'data\demo\registry.json')) {
    & $py -m api.demo prepare
    if ($LASTEXITCODE -ne 0) { throw 'demo preparation failed' }
}
if (-not (Test-Path 'frontend\node_modules')) { npm --prefix frontend install }

# API with the synthetic demo model and scenarios (environment only for that window).
$envLines = (& $py -m api.demo env --powershell) -join '; '
Start-Process powershell -ArgumentList '-NoExit', '-Command',
    "Set-Location '$root'; $envLines; & '$py' -m uvicorn api.main:app --port 8000"
# Web app.
Start-Process powershell -ArgumentList '-NoExit', '-Command',
    "Set-Location '$root'; npm --prefix frontend run dev -- --port 5173"

Start-Sleep -Seconds 6
Start-Process 'http://localhost:5173'
Write-Host ''
Write-Host 'SentinelFusion demo is starting in two new windows (API on :8000, web on :5173).'
Write-Host 'Sign in as analyst / admin / responder / manager (password: DEMO_PASSWORD in api/store.py).'
Write-Host 'Click "How it works" in the top bar, then "Play all scenarios". Close the two windows to stop.'
