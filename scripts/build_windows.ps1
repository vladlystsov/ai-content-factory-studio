$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$python = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    throw "Virtual environment not found. Run scripts\setup.ps1 first."
}

Write-Host "[1/3] Building frontend ..."
Push-Location (Join-Path $root "web")
try {
    npm run build
} finally {
    Pop-Location
}

Write-Host "[2/3] Installing desktop extras (pywebview, pyinstaller) ..."
& $python -m pip install --disable-pip-version-check -r requirements-desktop.txt

Write-Host "[3/3] Building Windows bundle with PyInstaller ..."
& $python -m PyInstaller --noconfirm --clean "packaging\acf_studio.spec"

$target = Join-Path $root "dist\ACF Studio\ACF Studio.exe"
if (-not (Test-Path $target)) {
    throw "Build finished but $target was not created."
}
Write-Host "Built: $target"
