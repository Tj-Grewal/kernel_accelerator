param(
    [string]$Output = "results\\cpu_profile.etl",
    [string]$Profile = "CPU",
    [string]$Command = ""
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

if (-not (Get-Command wpr -ErrorAction SilentlyContinue)) {
    throw "wpr.exe was not found. Install Windows Performance Toolkit (Windows ADK)."
}

Write-Host "Starting WPR profile: $Profile"
wpr -start $Profile -filemode | Out-Host

try {
    if ($Command -and $Command.Trim().Length -gt 0) {
        Write-Host "Running command: $Command"
        Invoke-Expression $Command
    } else {
        Write-Host "No command provided. Press Enter to stop profiling..."
        [void](Read-Host)
    }
}
finally {
    Write-Host "Stopping WPR trace to $Output"
    wpr -stop $Output | Out-Host
}
