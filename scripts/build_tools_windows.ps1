$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$clang = Get-Command clang++ -ErrorAction SilentlyContinue
if (-not $clang) {
    $gpp = Get-Command g++ -ErrorAction SilentlyContinue
    if (-not $gpp) {
        throw "Could not find clang++ or g++ in PATH. Install LLVM or MSYS2/MinGW and retry."
    }
    $cxx = "g++"
} else {
    $cxx = "clang++"
}

Write-Host "Using compiler: $cxx"

& $cxx -std=c++17 -O3 .\tools\calculator\evaluator.cpp -o .\tools\calculator\eval_baseline.exe
if ($LASTEXITCODE -ne 0) { throw "Failed to build calculator tool." }

& $cxx -std=c++17 -O3 -mavx2 .\tools\calculator\evaluator_avx2_v2.cpp -o .\tools\calculator\eval_avx2.exe
if ($LASTEXITCODE -ne 0) { throw "Failed to build AVX2 calculator tool (v2)." }

& $cxx -std=c++17 -O3 .\tools\calculator\evaluator_iterative.cpp -o .\tools\calculator\eval_iterative.exe
if ($LASTEXITCODE -ne 0) { throw "Failed to build iterative calculator tool." }

& $cxx -std=c++17 -O3 .\tools\noop\noop_baseline.cpp -o .\tools\noop\noop_baseline.exe
if ($LASTEXITCODE -ne 0) {
    Write-Warning "No-op baseline build failed (optional; used for PMU overhead subtraction)."
}

& $cxx -std=c++17 -O3 .\tools\io_walker\io_walker.cpp -o .\tools\io_walker\io_walker_baseline.exe
if ($LASTEXITCODE -ne 0) { throw "Failed to build io_walker tool." }

& $cxx -std=c++17 -O3 .\tools\db_retrieval\db_lookup.cpp -lsqlite3 -o .\tools\db_retrieval\db_lookup_baseline.exe
if ($LASTEXITCODE -ne 0) {
    Write-Warning "DB tool build failed (likely missing sqlite3 headers/libs). Python fallback will be used at runtime."
}

& $cxx -std=c++17 -O3 .\tools\db_retrieval\db_lookup_scan.cpp -lsqlite3 -o .\tools\db_retrieval\db_lookup_scan_baseline.exe
if ($LASTEXITCODE -ne 0) {
    Write-Warning "DB scan tool build failed (missing sqlite3 headers/libs or compiler flags)."
}

& $cxx -std=c++17 -O3 -DBLOCK_SIZE=4096 .\tools\db_retrieval\db_lookup_scan_blocked.cpp -lsqlite3 -o .\tools\db_retrieval\db_lookup_scan_blocked4k.exe
if ($LASTEXITCODE -ne 0) {
    Write-Warning "DB blocked scan 4K build failed (missing sqlite3 headers/libs or compiler flags)."
}

& $cxx -std=c++17 -O3 -DBLOCK_SIZE=16384 .\tools\db_retrieval\db_lookup_scan_blocked.cpp -lsqlite3 -o .\tools\db_retrieval\db_lookup_scan_blocked16k.exe
if ($LASTEXITCODE -ne 0) {
    Write-Warning "DB blocked scan 16K build failed (missing sqlite3 headers/libs or compiler flags)."
}

& $cxx -std=c++17 -O3 -DBLOCK_SIZE=65536 .\tools\db_retrieval\db_lookup_scan_blocked.cpp -lsqlite3 -o .\tools\db_retrieval\db_lookup_scan_blocked64k.exe
if ($LASTEXITCODE -ne 0) {
    Write-Warning "DB blocked scan 64K build failed (missing sqlite3 headers/libs or compiler flags)."
}

& $cxx -std=c++17 -O3 -DUSE_PREFETCH -DPREFETCH_DISTANCE=64 .\tools\db_retrieval\db_lookup_scan.cpp -lsqlite3 -o .\tools\db_retrieval\db_lookup_scan_prefetch64.exe
if ($LASTEXITCODE -ne 0) {
    Write-Warning "DB prefetch tool build failed (missing sqlite3 headers/libs or compiler flags)."
}

& $cxx -std=c++17 -O3 -DUSE_PREFETCH -DPREFETCH_DISTANCE=32 .\tools\db_retrieval\db_lookup_scan.cpp -lsqlite3 -o .\tools\db_retrieval\db_lookup_scan_prefetch32.exe
if ($LASTEXITCODE -ne 0) {
    Write-Warning "DB prefetch-32 tool build failed (missing sqlite3 headers/libs or compiler flags)."
}

& $cxx -std=c++17 -O3 -DUSE_PREFETCH -DPREFETCH_DISTANCE=128 .\tools\db_retrieval\db_lookup_scan.cpp -lsqlite3 -o .\tools\db_retrieval\db_lookup_scan_prefetch128.exe
if ($LASTEXITCODE -ne 0) {
    Write-Warning "DB prefetch-128 tool build failed (missing sqlite3 headers/libs or compiler flags)."
}

& $cxx -std=c++17 -O3 -DUSE_PREFETCH -DPREFETCH_DISTANCE=256 .\tools\db_retrieval\db_lookup_scan.cpp -lsqlite3 -o .\tools\db_retrieval\db_lookup_scan_prefetch256.exe
if ($LASTEXITCODE -ne 0) {
    Write-Warning "DB prefetch-256 tool build failed (missing sqlite3 headers/libs or compiler flags)."
}

& $cxx -std=c++17 -O3 .\tools\json_parser\json_parse.cpp -o .\tools\json_parser\json_parse_baseline.exe
if ($LASTEXITCODE -ne 0) {
    Write-Warning "JSON parser tool build failed."
}

& $cxx -std=c++17 -O3 -mavx2 -DUSE_AVX2 .\tools\json_parser\json_parse.cpp -o .\tools\json_parser\json_parse_avx2.exe
if ($LASTEXITCODE -ne 0) {
    Write-Warning "JSON parser AVX2 tool build failed."
}

Write-Host "Build complete."
