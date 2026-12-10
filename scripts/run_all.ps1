# Full end-to-end run of the Support Incident Triage Lab (Windows PowerShell 5.1+).
# Usage:  powershell -ExecutionPolicy Bypass -File scripts\run_all.ps1
# Everything runs locally: moto (AWS emulation), embedded PostgreSQL, SFTP, FastAPI.

$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
Set-Location $root
$env:PYTHONUTF8 = "1"
$py = Join-Path $root ".venv\Scripts\python.exe"

function Invoke-Step([string]$name, [scriptblock]$block) {
    Write-Host ""
    Write-Host "=== $name ===" -ForegroundColor Cyan
    & $block
    if ($LASTEXITCODE -ne 0) { throw "step failed: $name (exit $LASTEXITCODE)" }
}

if (-not (Test-Path $py)) { python -m venv .venv }
Invoke-Step "install python deps" { & $py -m pip install -q -r requirements.txt }
if (-not (Test-Path "node_modules\.bin\newman.cmd")) { Invoke-Step "install newman" { npm install --silent } }
# Browser for the INC-004 drill; optional - the drill falls back to a static check without it.
& $py -m playwright install chromium 2>$null | Out-Null

Invoke-Step "check-env" { & $py -m triage_lab check-env }
Invoke-Step "start-services" { & $py -m triage_lab start-services }
try {
    Invoke-Step "seed" { & $py -m triage_lab seed }
    Invoke-Step "ingest (SFTP -> S3 -> DynamoDB -> PostgreSQL)" { & $py -m triage_lab ingest }
    Invoke-Step "incident drills" { & $py -m triage_lab drill --all }
    New-Item -ItemType Directory -Force evidence\postman, evidence\pytest | Out-Null
    Invoke-Step "newman full collection (fixed build)" {
        npx newman run postman/MobilityTrack.postman_collection.json `
            -e postman/MobilityTrack.local.postman_environment.json `
            -r cli,json,junit `
            --reporter-json-export evidence/postman/newman_full.json `
            --reporter-junit-export evidence/postman/newman_full.xml `
            --color off --disable-unicode
    }
    Invoke-Step "pytest" { & $py -m pytest -q --junitxml evidence/pytest/junit.xml }
    Invoke-Step "report" { & $py -m triage_lab report }
}
finally {
    Write-Host ""
    Write-Host "=== stop-services ===" -ForegroundColor Cyan
    & $py -m triage_lab stop-services
}
Write-Host ""
Write-Host "Done. Evidence is in .\evidence" -ForegroundColor Green
