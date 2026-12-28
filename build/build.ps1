# Build HeyIKAssistant (PyInstaller onedir) and HeyIK-Setup.exe (Inno Setup).
# Run from the repo root on Windows 10/11 x64 with Python 3.11+.

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

Write-Host "Installing Windows build dependencies..."
python -m pip install --upgrade pip
python -m pip install -r requirements-windows.txt
python -m pip install pyinstaller

Write-Host "Generating icons and cue sounds..."
python scripts\generate_assets.py

if (-not (Test-Path "assistant\assets\silero_vad.onnx")) {
    Write-Host "Fetching Silero VAD model..."
    python scripts\fetch_silero_vad.py
}

Write-Host "Running tests..."
python -m pytest

Write-Host "Building PyInstaller onedir bundle..."
if (Test-Path "dist\HeyIKAssistant") { Remove-Item -Recurse -Force "dist\HeyIKAssistant" }
python -m PyInstaller --noconfirm --clean build\hey_ik.spec

$iscc = @(
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
    "${env:ProgramFiles}\Inno Setup 6\ISCC.exe",
    "ISCC.exe"
) | Where-Object { $_ -eq "ISCC.exe" -or (Test-Path $_) } | Select-Object -First 1

if (-not $iscc) {
    throw "Inno Setup 6 (ISCC.exe) was not found. Install it from https://jrsoftware.org/isinfo.php"
}

Write-Host "Compiling installer with $iscc ..."
& $iscc "build\installer.iss"

Write-Host "Done. Installer: $Root\dist\HeyIK-Setup.exe"
