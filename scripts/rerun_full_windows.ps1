$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$pythonCandidates = @(
    (Join-Path $root ".venv\Scripts\python.exe"),
    (Join-Path (Split-Path -Parent $root) ".venv\Scripts\python.exe")
)

$python = $null
foreach ($candidate in $pythonCandidates) {
    if (Test-Path $candidate) {
        $python = $candidate
        break
    }
}

if (-not $python) {
    throw "Could not find python in .venv under repo root or parent workspace root."
}

Write-Host "Using python: $python"

try {
    $health = Invoke-RestMethod -Uri "http://localhost:2000/health" -Method Get -TimeoutSec 5
    if ($health.status -ne "ok") {
        throw "Model server is not ready. /health status=$($health.status)"
    }
    Write-Host "Model server is ready on port 2000"
} catch {
    throw "Model server is not reachable at http://localhost:2000/health. Start it first via src/main.py"
}

Write-Host "[1/5] Building C++ tools"
powershell -ExecutionPolicy Bypass -File .\scripts\build_tools_windows.ps1
if ($LASTEXITCODE -ne 0) {
    throw "Build step failed."
}

Write-Host "[2/5] Running standalone tool benchmark (direct + AMDuProf)"
& $python .\src\tool_benchmark.py --fresh --runs 10 --uprof-runs 5 --warmup-runs 2 --uprof-warmup-runs 1
if ($LASTEXITCODE -ne 0) {
    throw "tool_benchmark.py failed."
}

Write-Host "[3/5] Running report-grade multi-step and direct-pipeline reruns"
& $python .\src\rerun_report_experiments.py --repeats 3 --token120 120 --token24 24
if ($LASTEXITCODE -ne 0) {
    throw "rerun_report_experiments.py failed."
}

Write-Host "[4/5] Running scaling reruns (baseline and prefetch128)"
& $python .\src\scaling_benchmark.py --prompt-file workloads\multi_step\multi_step_prompt_plus_json.txt --requests 20 --concurrency 4 --repeats 3 --max-tool-steps 4 --tool-profile-mode direct --test-name "ReportFinal Scaling Baseline Direct"
if ($LASTEXITCODE -ne 0) {
    throw "scaling_benchmark.py baseline run failed."
}

& $python .\src\scaling_benchmark.py --prompt-file workloads\multi_step\multi_step_prompt_plus_json.txt --requests 20 --concurrency 4 --repeats 3 --max-tool-steps 4 --tool-profile-mode direct --test-name "ReportFinal Scaling Prefetch128 Direct" --tool-variants query_database=prefetch128
if ($LASTEXITCODE -ne 0) {
    throw "scaling_benchmark.py prefetch run failed."
}

Write-Host "[5/5] Regenerating report figures"
& $python .\src\report_plots.py
if ($LASTEXITCODE -ne 0) {
    throw "report_plots.py failed."
}

Write-Host "Full rerun complete. Outputs are in results/ and results/figures/."
