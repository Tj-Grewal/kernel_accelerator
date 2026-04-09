# beyond-gpu-kernels
A microarchitectural performance study of the CPU-side bottlenecks in LLM agentic workflows. This project profiles tool-calling kernels (JSON parsing, SQLite lookups, and OS tasks) to quantify LLC misses, branch mispredictions, and IPC during the GPU-to-CPU transition.

## Windows 10 Setup (RTX 3090, Python 3.10.x)

This repository now supports Windows-first setup with a local environment rooted in this project directory.

### 1) Create and populate local Python environment

Run from the repository root:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\setup_windows.ps1
```

This creates `.venv` in the repository root and installs dependencies for CUDA 12.1 PyTorch.

### 2) Build C++ tools on Windows

Install one of the following before building:

- LLVM (`clang++` in PATH), or
- MSYS2/MinGW (`g++` in PATH)

Then run:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\build_tools_windows.ps1
```

This builds:

- `tools/calculator/eval_baseline.exe`
- `tools/calculator/eval_avx2.exe` (optional)
- `tools/calculator/eval_iterative.exe` (optional)
- `tools/io_walker/io_walker_baseline.exe`
- `tools/db_retrieval/db_lookup_baseline.exe`
- `tools/db_retrieval/db_lookup_scan_baseline.exe` (optional)
- `tools/db_retrieval/db_lookup_scan_blocked4k.exe` (optional)
- `tools/db_retrieval/db_lookup_scan_blocked16k.exe` (optional)
- `tools/db_retrieval/db_lookup_scan_blocked64k.exe` (optional)
- `tools/db_retrieval/db_lookup_scan_prefetch32.exe` (optional)
- `tools/db_retrieval/db_lookup_scan_prefetch64.exe` (optional)
- `tools/db_retrieval/db_lookup_scan_prefetch128.exe` (optional)
- `tools/db_retrieval/db_lookup_scan_prefetch256.exe` (optional)
- `tools/json_parser/json_parse_baseline.exe` (optional)
- `tools/json_parser/json_parse_avx2.exe` (optional)

### 3) Generate workloads and run smoke validation

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\run_validation_windows.ps1
```

The DB payload generator is intentionally skipped by default because it can create a very large file.
The JSON payload generator produces `workloads/single_step/json_stress_payload.json`.

### 4) Run the API server

```powershell
.\.venv\Scripts\python.exe .\src\main.py
```

Then run client test prompts in another terminal:

```powershell
.\.venv\Scripts\python.exe .\src\test.py
```

### Multi-step workflow profiling (Milestone 3)

- Multi-step prompt: `workloads/multi_step/multi_step_prompt.txt`
- JSON-augmented prompt: `workloads/multi_step/multi_step_prompt_plus_json.txt`
- Multi-step results: `results/cpu_profiling_multistep.csv`

Run the test harness (defaults to the JSON-augmented multi-step workflow):

```powershell
.\.venv\Scripts\python.exe .\src\test.py
```

### Targeted optimization variants (Milestone 4 reach)

Use `tool_variants` to switch the DB tool to the scan/prefetch implementations:

```json
{
	"tool_variants": {"query_database": "prefetch32"}
}
```

Available DB prefetch variants: `prefetch32`, `prefetch64`, `prefetch128`, `prefetch256`.

Blocked DB scan variants:

```json
{
	"tool_variants": {"query_database": "block16k"}
}
```

For the AVX2 math variant:

```json
{
	"tool_variants": {"evaluate_math_file": "avx2"}
}
```

For the iterative math variant:

```json
{
	"tool_variants": {"evaluate_math_file": "iterative"}
}
```

For the JSON parser AVX2 variant:

```json
{
	"tool_variants": {"parse_json_payload": "avx2"}
}
```

### Scaling comparison harness (Milestone 5 reach)

Run concurrent requests and log tail latency to `results/scaling_summary.csv`:

```powershell
\.\.venv\Scripts\python.exe .\src\scaling_benchmark.py --prompt-file workloads\multi_step\multi_step_prompt.txt --requests 20 --concurrency 4 --repeats 3 --max-tool-steps 3
```

When `--repeats > 1`, the script appends per-run rows with `[run N]` suffixes plus one pooled aggregate row using the original `--test-name`.

### Full report rerun (build + benchmarks + scaling + plots)

If the model server is already running on `localhost:2000`, you can rerun the full report experiment suite in one command:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\rerun_full_windows.ps1
```

## Notes on Profiling Metrics

- On Linux with `pypapi`, Python-level PMU counters are collected (cycles, instructions, branch misses, L3 misses).
- On Windows, the server and tools run with a compatibility fallback where hardware counters are set to `0` unless a PMU backend is available.
- End-to-end flow, tool routing, and CSV logging remain functional across both OS targets.

### Optional Windows ETW capture (WPR)

If you have Windows Performance Toolkit installed, you can capture CPU traces with:

```powershell
powershell -ExecutionPolicy Bypass -File .\profiling\wpr_wrapper.ps1 -Output results\cpu_profile.etl -Profile CPU -Command ".\.venv\Scripts\python.exe .\src\test.py"
```

Open the resulting `.etl` in Windows Performance Analyzer for timeline and callstack analysis.
