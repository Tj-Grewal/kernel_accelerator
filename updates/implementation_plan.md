# Implementation Plan: Fix Methodology Issues, Re-benchmark, and Update Report

## Problem Statement

Critical issues were identified in the project's measurement methodology. The AMDuProf profiler wrapper adds **~6 seconds of overhead per tool invocation**, masking the true tool execution times. Additionally, C++ tools report zero PMU metrics, single-run comparisons lack statistical confidence, and the plots have formatting issues.

### Key Discovery

Direct (un-profiled) tool execution reveals the **actual** tool times vs. what was reported:

| Tool | Direct Time | With AMDuProf | Overhead |
|------|------------|--------------|----------|
| Math Baseline | **52 ms** | 10,470 ms | 201× |
| Math AVX2 | **51 ms** | 10,659 ms | 209× |
| Math Iterative | **43 ms** | 10,378 ms | 241× |
| JSON Baseline | **26 ms** | 10,176 ms | 391× |
| JSON AVX2 | **18 ms** | 10,379 ms | 577× |
| IO Walker | **135 ms** | ~6,500 ms | 48× |
| DB Baseline (LIKE) | **926 ms** | ~6,500 ms | 7× |
| DB Scan | **678 ms** | ~6,500 ms | 9.6× |
| DB Block64k | **667 ms** | ~6,500 ms | 9.7× |
| DB Prefetch64 | **752 ms** | ~6,500 ms | 8.6× |

> [!IMPORTANT]
> The existing report's claim that "all tools take ~6.3s" is an artifact of AMDuProf overhead, not actual tool performance. The real tool times vary dramatically: JSON (18ms) is 51× faster than DB (926ms).

## Proposed Changes

### Phase 1: Measurement Infrastructure Fix

#### 1a. Create Standalone Tool Benchmark Script
Create a new Python script (`src/tool_benchmark.py`) that:
- Runs each tool binary **directly** (no AMDuProf) multiple times (N=10)
- Runs each tool binary **with AMDuProf** once for PMU data
- Reports both: actual wall time (median, mean, stdev from direct runs) + PMU metrics (from AMDuProf)
- Separates measurement concerns: wall time accuracy from counter accuracy

#### 1b. Modify `model_loader.py` Tool Runner
Add a **dual-mode** measurement approach:
- Record AMDuProf PMU metrics as before (for IPC, branch misses, LLC misses)
- **Also** separately measure tool wall time by running the tool once without AMDuProf (for accurate latency)
- Log both `tool_wall_ms` (accurate, without profiler) and `tool_uprof_wall_ms` (with profiler) in the CSV

#### 1c. Add `--no-uprof` Direct Timing Mode to Server
When the server runs tools in direct pipeline mode, skip AMDuProf entirely and just measure wall time. AMDuProf should only be used for one-off PMU characterization, not for latency-sensitive benchmarks.

---

### Phase 2: Re-benchmark with Statistical Rigor

#### 2a. Direct Tool Characterization (10 runs each, no AMDuProf)
Run each tool 10 times and report mean, median, stdev, min, max:
- eval_baseline.exe
- eval_avx2.exe
- eval_iterative.exe
- json_parse_baseline.exe
- json_parse_avx2.exe
- io_walker_baseline.exe
- db_lookup_baseline.exe (LIKE query)
- db_lookup_scan_baseline.exe
- db_lookup_scan_blocked4k.exe / blocked16k.exe / blocked64k.exe
- db_lookup_scan_prefetch64.exe / prefetch128.exe

#### 2b. AMDuProf PMU Characterization (3 runs each)
Run each tool 3 times with AMDuProf to get PMU counter statistics:
- Report mean±stdev for cycles, instructions, IPC, branch misses, LLC misses

#### 2c. Pipeline Benchmarks (if server can be loaded)
If the LLM model can be loaded, re-run:
- Multi-step LLM pipeline (3 runs)
- Direct pipeline (3 runs)
- Compare LLM vs direct latency with accurate tool timings

---

### Phase 3: Improved Plots

#### [MODIFY] `src/report_plots.py`
Complete rewrite of the plotting code to:
- Use professional figure sizes (width matched to LaTeX column width)
- Fix legend overlapping bars
- Use distinguishable colors with proper contrast
- Add error bars where we have multiple runs
- Add value labels on bars where useful
- Create new plots:
  - **True tool execution time comparison** (direct timing, no AMDuProf)
  - **AMDuProf overhead visualization** (direct vs profiled)
  - **Statistical distribution** (box plots or error bar charts for multi-run data)
  - **Microarchitectural fingerprint** (radar/spider chart: IPC, branch miss rate, LLC miss rate per tool)
  - **Pipeline breakdown** with accurate timings
  - **CPU pipeline utilization** (in-order vs OOO characteristic analysis)

---

### Phase 4: Report Update

#### [MODIFY] `report_update.tex`
Update the report with:
1. Corrected tool execution times (direct measurement)
2. Clear separation of wall-time data (direct) from PMU data (AMDuProf)
3. Statistical tables with mean±stdev from multi-run benchmarks
4. New insights from the true timing data (e.g., JSON is 51× faster than DB, not "the same")
5. AMDuProf overhead analysis section
6. CPU pipeline analysis (relating to in-order vs OOO course content)
7. Updated figures with professional formatting
8. Hardware specification table (AMD Ryzen 7 5800X, 8 cores, 3.8GHz base)

---

## Open Questions

> [!IMPORTANT]
> **Do you want me to start the LLM server to re-run full pipeline benchmarks (multi-step, scaling)?**
> This requires loading the Qwen2.5-7B model into GPU VRAM (~14GB). If your GPU is occupied or you'd rather not load the model, I can focus on tool-only benchmarks and use the existing pipeline data (which is accurately timed at the request level even if individual tool timings within it were distorted by AMDuProf).

> [!IMPORTANT]
> **Regarding the DB tool**: The DB baseline (`db_lookup_baseline.exe`) uses SQLite's built-in `LIKE` operator (926ms), while the scan variants (`db_lookup_scan_*.exe`) do manual C++ string matching (667-752ms). Should I treat the scan variants as the "real" DB tool going forward, or keep both?

## Verification Plan

### Automated Tests
1. Run `src/tool_benchmark.py` — should produce CSV with 10+ rows per tool variant
2. Run `src/report_plots.py` — should produce all figures without errors
3. Compile LaTeX report — should produce clean PDF

### Manual Verification
- Review plots for readability, no overlapping elements
- Verify numbers in report tables match CSV data
- Confirm error bars / stdev values are reasonable
