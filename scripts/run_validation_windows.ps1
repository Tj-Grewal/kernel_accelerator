$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$python = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    throw "Missing local venv python at .venv\\Scripts\\python.exe. Run scripts/setup_windows.ps1 first."
}

Write-Host "Generating single-step payloads..."
& $python .\workloads\single_step\generate_math_stress.py
& $python .\workloads\single_step\generate_fs_stress.py
& $python .\workloads\single_step\generate_json_stress.py

Write-Host "Skipping DB payload generation by default (can be very large)."
Write-Host "To generate DB payload: .\.venv\Scripts\python.exe .\workloads\single_step\generate_db_stress.py"

Write-Host "Running C++ tool smoke tests..."
& .\tools\calculator\eval_baseline.exe .\workloads\single_step\math_stress_payload.txt
& .\tools\io_walker\io_walker_baseline.exe .\workloads\single_step\mock_fs_payload
& .\tools\json_parser\json_parse_baseline.exe .\workloads\single_step\json_stress_payload.json
