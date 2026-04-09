param(
    [string]$PythonExe = "python"
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$venvPath = Join-Path $root ".venv"

Write-Host "[1/4] Creating local venv at $venvPath"
if (-not (Test-Path $venvPath)) {
    & $PythonExe -m venv $venvPath
}

$venvPython = Join-Path $venvPath "Scripts\python.exe"

Write-Host "[2/4] Upgrading pip"
& $venvPython -m pip install --upgrade pip

Write-Host "[3/4] Installing runtime dependencies"
& $venvPython -m pip install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu121
& $venvPython -m pip install transformers accelerate sentencepiece fastapi uvicorn pydantic requests pandas matplotlib

Write-Host "[4/4] Setup complete"
Write-Host "Use: .\.venv\Scripts\python.exe src\main.py"
