$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Write-Host "[1/4] Creating virtual environment .venv ..."
    if (Get-Command py -ErrorAction SilentlyContinue) {
        & py -3 -m venv .venv
    } else {
        & python -m venv .venv
    }
}

$python = Join-Path $root ".venv\Scripts\python.exe"
Write-Host "[2/4] Installing Python dependencies ..."
& $python -m pip install --upgrade pip
& $python -m pip install -r requirements-dev.txt

if (-not (Test-Path ".env")) {
    Write-Host "[3/4] Creating .env from .env.example ..."
    Copy-Item ".env.example" ".env"
} else {
    Write-Host "[3/4] Keeping existing .env"
}

Write-Host "[4/4] Installing and building frontend ..."
Push-Location (Join-Path $root "web")
try {
    npm install --no-audit --no-fund
    npm run build
} finally {
    Pop-Location
}

Write-Host "Done. Start the app with: powershell -ExecutionPolicy Bypass -File scripts\run.ps1"
