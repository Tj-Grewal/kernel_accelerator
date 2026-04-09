# Milestone 3-5 Update (April 3, 2026)

## Review of Current State

- The FastAPI server in `src/model_loader.py` loads Qwen2.5-7B on GPU, captures CPU windows around tokenization/serialization, and intercepts tool calls for math, I/O walk, and DB lookup.
- C++ tools exist for compute-bound parsing (`tools/calculator/evaluator.cpp`), I/O traversal (`tools/io_walker/io_walker.cpp`), and SQLite scan (`tools/db_retrieval/db_lookup.cpp`).
- Workloads are generated under `workloads/single_step`, and baseline results are logged to `results/cpu_profiling_log.csv`.

## Milestone 3: Multi-Step Workflow Profiling

### What Was Implemented

- Added a multi-step agent loop to `/generate` so the model can chain tool calls in a single request.
- Added a new CSV log for multi-step runs: `results/cpu_profiling_multistep.csv`.
- Added a curated multi-step prompt in `workloads/multi_step/multi_step_prompt.txt`.
- Updated `src/test.py` to run the multi-step workload by default.

### How It Works

- Each request can now specify `max_tool_steps`.
- The server loops: generate -> parse tool -> execute -> append tool output -> generate next step.
- The log captures total CPU counters, total tool wall time, and a JSON step trace.

### How To Run

1. Start the server:
   ```powershell
   .\.venv\Scripts\python.exe .\src\main.py
   ```
2. Run the multi-step prompt:
   ```powershell
   .\.venv\Scripts\python.exe .\src\test.py
   ```
3. Inspect `results/cpu_profiling_multistep.csv`.

## Milestone 4 (Reach): Targeted Optimizations

### What Was Implemented

- Added an alternate DB scan tool in `tools/db_retrieval/db_lookup_scan.cpp`.
- Prefetch-enabled variants are compiled with `-DUSE_PREFETCH` and explicit distances (`PREFETCH_DISTANCE=64/128`) to approximate software prefetch hints on the string scan.
- `tool_variants` can select between baseline, scan, and prefetch-distance variants at runtime.
- Added an AVX2 token-classification math variant (`tools/calculator/evaluator_avx2.cpp`) and build target (`eval_avx2.exe`).

### Suggested Next Experiments

- Add SIMD tokenization or delimiter scanning in the math parser (e.g., AVX2 comparisons for digit/whitespace classification).
- Rebuild the math parser to avoid recursion and reduce branch mispredicts.
- Evaluate larger scan buffers and prefetch distances for the DB scan tool to quantify cache-miss sensitivity.

## Milestone 5 (Reach): Scaling Comparison

### What Was Implemented

- Added `src/scaling_benchmark.py` to issue concurrent requests and log p50/p95/p99 latency.
- Results are stored in `results/scaling_summary.csv` for tail latency analysis.

### Example Command

```powershell
.\.venv\Scripts\python.exe .\src\scaling_benchmark.py --prompt-file workloads\multi_step\multi_step_prompt.txt --requests 20 --concurrency 4 --max-tool-steps 3
```

## Architecture Notes and Research-Inspired Improvements

- Tool-call kernels behave more like RPC and analytics primitives than ML kernels; focus on memory latency and branch behavior.
- For multi-step flows, the overhead of prompt assembly, JSON parsing, and tool re-entry can dominate GPU compute.
- Optimizations to explore: micro-batching tool calls, prefetch in scan loops, cache-friendly record layout, and SIMD-friendly parsing.

## Files Changed/Added

- `src/model_loader.py`: multi-step loop, tool variants, new CSV logging.
- `src/test.py`: multi-step test flow.
- `workloads/multi_step/multi_step_prompt.txt`: multi-step prompt.
- `workloads/multi_step/placeholder.md`: notes for multi-step workloads.
- `tools/db_retrieval/db_lookup_scan.cpp`: scan + prefetch DB tool.
- `scripts/build_tools_windows.ps1`: builds scan and prefetch variants.
- `src/scaling_benchmark.py`: scaling harness.
- `README.md`: updated instructions.

## Run Log (April 3, 2026)

- Built tools with `scripts/build_tools_windows.ps1` (compiler: g++).
- Verified DB payload exists at `workloads/single_step/mock_db_payload.db`; generation skipped.
- Started the API server using `beyond-gpu-kernels/.venv/Scripts/python.exe src/main.py`.
- Initial multi-step attempt failed while the model weights were still downloading; re-run after startup completed.
- Multi-step test succeeded (metrics_valid: True).
- Scaling baseline completed cleanly (20/20 success).
- Scaling prefetch128 completed cleanly (20/20 success).
- Math baseline and math AVX2 single-step tests completed (metrics_valid: True).

## Final Report (April 3, 2026)

### Experimental Setup

- Model: Qwen2.5-7B-Instruct on CUDA (`src/model_loader.py`).
- Workload: Multi-step prompt (DB -> math -> I/O) from `workloads/multi_step/multi_step_prompt.txt`.
- Tool variants: baseline, DB prefetch128, and math AVX2.
- Concurrency: 4 workers for scaling runs, 20 requests each.

### Results

**Multi-step workflow (single run)**

- Request wall time: 30,337.53 ms
- Tool wall time (sum): 19,059.86 ms
- Tool steps: 3 (query_database, evaluate_math_file, walk_directory)
- IPC: 1.509
- Branch mispredictions: 16,188,297
- LLC misses: 126,260,449

**Scaling baseline vs prefetch128 (20 requests, concurrency=4)**

- Baseline: p50 51,659.05 ms, p95 58,447.49 ms, p99 58,447.74 ms, mean 50,308.75 ms.
- Prefetch128: p50 49,246.95 ms, p95 56,511.39 ms, p99 56,580.31 ms, mean 48,661.25 ms.
- Delta (prefetch128 vs baseline): p50 -4.7%, p95 -3.3%, p99 -3.2%, mean -3.3%.

**Math tool baseline vs AVX2 (single-step)**

- Baseline: 10,292.59 ms, IPC 0.375, branch misses 3,428,481, LLC misses 72,781,299.
- AVX2: 10,464.19 ms, IPC 1.413, branch misses 2,356,314, LLC misses 28,711,463.

### Findings

- The multi-step workflow shows tool execution dominating wall time (~63% of request wall time), consistent with the tool-kernel bottleneck hypothesis.
- Prefetch128 improves tail latency by ~3-5% across p50/p95/p99 vs baseline in the same concurrency regime.
- The AVX2 token-classification variant reduces branch misses and LLC misses substantially, but overall wall time is slightly higher in this run, suggesting the pre-pass overhead competes with parsing gains; more runs needed for statistical confidence.
