# Complete Analysis: "Beyond the GPU" Student Project

## Table of Contents
1. [What Is This Course About?](#1-what-is-this-course-about)
2. [What Is This Project About?](#2-what-is-this-project-about)
3. [The Code: What Was Built](#3-the-code-what-was-built)
4. [The Data: What Was Measured](#4-the-data-what-was-measured)
5. [Validation: Do the Numbers Make Sense?](#5-validation-do-the-numbers-make-sense)
6. [Issues and Red Flags](#6-issues-and-red-flags)
7. [Report Quality Assessment](#7-report-quality-assessment)

---

## 1. What Is This Course About?

This is a **graduate-level Computer Systems Architecture** course (CMPT 450/750 at SFU). The course teaches students how modern CPUs work at the hardware level—not just programming, but the actual *internal mechanisms* of processors. Here's what each assignment covered:

### Assignment 1: gem5 Basics and Performance Modeling
> **In Plain English:** Students used **gem5**, a software simulator that pretends to be a real CPU. They ran small programs ("microbenchmarks") on simulated CPUs of different power levels—from a simple in-order CPU (executes one instruction at a time, in sequence) to a monster out-of-order CPU with a 2,000-instruction window (can look ahead at 2,000 instructions and rearrange them for speed). They also varied the memory system from "infinitely fast" to "realistic slow DRAM." The goal: understand how CPU design choices and memory speed interact to affect performance.
>
> **Key Concepts Taught:** CPU pipeline types (in-order vs. out-of-order), cache hierarchies (L1/L2), DRAM technologies (DDR3, HBM), IPC (Instructions Per Cycle), and Region-of-Interest (ROI) profiling methodology.

### Assignment 2: Branch Predictor Design
> **In Plain English:** Every time a CPU encounters an `if` statement, it must *guess* which path the code will take (the "branch prediction"). A wrong guess wastes ~15-20 cycles of work. Students implemented and compared progressively sophisticated predictors—from dumb ("always predict taken") to smart (TAGE, a multi-table predictor used in real Intel/AMD chips). They measured accuracy across real SPEC2017 benchmark traces.
>
> **Key Concepts Taught:** Branch prediction (bimodal, global, local, tournament, TAGE), saturating counters, branch history registers, and predictor sizing trade-offs.

### Assignment 3: Hardware Prefetcher Design
> **In Plain English:** When the CPU needs data from slow main memory (~100ns), it stalls. A **prefetcher** tries to *predict* which data will be needed next and fetch it early. Students implemented stride prefetchers (detect patterns like "accessing every 8th byte") and Global History Buffer (GHB) prefetchers. They measured how many prefetches were useful vs. wasted.
>
> **Key Concepts Taught:** Memory hierarchy, cache miss latency, prefetch accuracy/timeliness/coverage, stride detection, feedback-directed prefetching.

### Assignment 4: Matrix Multiplication and Convolutions
> **In Plain English:** Matrix multiplication is the fundamental operation in neural networks and scientific computing. Students implemented three different "dataflows" (loop orderings: inner product, outer product, Gustavson's) and explored how **tiling** (breaking matrices into cache-sized blocks), **parallelism** (OpenMP threading), and **sparse formats** (BCSR) affect performance. They also implemented convolutions (the image-processing kernel used in CNNs) and showed that convolutions can be reformulated as matrix multiplications (im2col).
>
> **Key Concepts Taught:** Data reuse, cache blocking/tiling, spatial vs. temporal locality, OpenMP parallelism, sparse matrix formats, GEMM optimization, im2col transformation.

### Assignment 5: Hardware Accelerator Design (SALAM/gem5)
> **In Plain English:** Students designed a **custom hardware accelerator** for neural network inference (MNIST handwritten digit classification) using gem5-SALAM. They built accelerator datapaths for ReLU, argmax, and matrix multiplication, then connected them via either cache-coherent memory or DMA (Direct Memory Access) with scratchpads. They varied unroll factors and memory sizes to study the energy-performance tradeoff.
>
> **Key Concepts Taught:** Hardware/software co-design, accelerator architecture, DMA vs. cache-based data movement, scratchpad memory, loop unrolling, energy modeling, System-on-Chip (SoC) design.

### Why This Matters for the Project
The course built a ladder from "measure CPU performance" → "understand branch prediction" → "understand memory prefetching" → "optimize compute kernels" → "design custom accelerators." The project was meant to be equivalent to **Assignments 4 + 5 combined**—i.e., it should demonstrate deep understanding of microarchitectural analysis and optimization.

---

## 2. What Is This Project About?

### The Core Research Question

> **"When an AI agent (LLM) calls tools—like parsing JSON, querying a database, or walking a filesystem—what happens at the CPU microarchitectural level, and where are the bottlenecks?"**

This is inspired by the paper [arXiv:2511.00739](https://arxiv.org/abs/2511.00739): *"A CPU-Centric Perspective on Agentic AI"* by Raj, Wang, and Krishna. The key insight from that paper is:

- In agentic AI workflows (where an LLM calls external tools), **CPU tool processing can dominate up to ~90.6% of end-to-end latency**, not GPU inference.
- The CPU bottleneck comes from branch-heavy parsing, cache-unfriendly data access patterns, and I/O overhead.

### What the Students Proposed

The students proposed to:
1. **Deploy a local LLM** (Qwen2.5-7B) as an "agent" that calls tools
2. **Build C++ tool kernels** representing three workload archetypes:
   - **Compute-bound:** Recursive math expression parser (branch-heavy)
   - **I/O-bound:** Filesystem directory traversal (system-call-heavy)
   - **Memory-bound:** SQLite database full-table scan (cache-unfriendly)
3. **Profile the CPU** using hardware performance counters (PAPI) to measure IPC, LLC misses, and branch mispredictions during tool execution
4. **Compare** single-step vs. multi-step tool invocations
5. **Optimize** with SIMD (AVX2), software prefetching, and cache blocking

### Project Structure (5 Milestones)
| Milestone | Description | Status |
|-----------|-------------|--------|
| M1 | Infrastructure: deploy LLM, build profiling harness | ✅ Completed |
| M2 | Single-step tool characterization | ✅ Completed |
| M3 | Multi-step workflow profiling | ✅ Completed |
| M4 | Targeted optimizations (SIMD, prefetch, blocking) | ✅ Completed (reach) |
| M5 | Scaling comparison under concurrency | ✅ Completed (reach) |

---

## 3. The Code: What Was Built

### Architecture Overview

```
┌────────────────────────────────────────────────────────┐
│                  Python ASGI Server                      │
│            (src/model_loader.py - FastAPI)                │
│                                                          │
│  ┌──────────┐   ┌──────────┐   ┌─────────────────┐      │
│  │ /generate │   │ /health  │   │ /last-run       │      │
│  │ endpoint  │   │ endpoint │   │ endpoint        │      │
│  └─────┬─────┘   └──────────┘   └─────────────────┘      │
│        │                                                  │
│   ┌────▼─────┐                                           │
│   │ Qwen LLM │◄─── GPU (via HuggingFace transformers)   │
│   │   7B     │     16-bit, device_map="auto"             │
│   └────┬─────┘                                           │
│        │ Tool-call JSON detected in output                │
│   ┌────▼──────────────────────────────────────┐          │
│   │ Tool Router + PAPI Counter Isolation      │          │
│   │ (pauses Python counters, runs C++ binary) │          │
│   └────┬──────────────────────────────────────┘          │
└────────┼─────────────────────────────────────────────────┘
         │ subprocess.run()
    ┌────▼────────────────────────────────────┐
    │        C++ Tool Binaries                 │
    │                                          │
    │  eval_baseline.exe  (math parser)        │
    │  eval_avx2.exe      (SIMD math)          │
    │  eval_iterative.exe (stack-based math)   │
    │  io_walker_baseline.exe (fs traversal)   │
    │  db_lookup_baseline.exe (SQLite scan)    │
    │  db_lookup_scan_*.exe (prefetch/blocked) │
    │  json_parse_baseline.exe (JSON parser)   │
    │  json_parse_avx2.exe (SIMD JSON)         │
    └──────────────────────────────────────────┘
```

### The C++ Tools in Detail

#### 1. Math Expression Evaluator (`evaluator.cpp`)
A **recursive descent parser** that evaluates arithmetic expressions like `((3 + 5) * 2 - 1) / 4`. The parser uses mutual recursion:
- `parseExpression()` → handles `+` and `-`
- `parseTerm()` → handles `*` and `/`  
- `parseFactor()` → handles numbers and `(parentheses)`

Each function calls the one below it, creating deep call stacks (branch-heavy). A stress payload with 200,000 operations forces massive branch misprediction because the mix of operators (`+`, `-`, `*`, `/`, `(`) is randomized—the branch predictor cannot learn the pattern.

**Variants:**
- `eval_avx2.exe`: Adds an AVX2 SIMD pre-pass that classifies characters (digit vs. operator) 32 bytes at a time
- `eval_iterative.exe`: Replaces recursion with an explicit stack, reducing call-stack overhead

#### 2. Directory Walker (`io_walker.cpp`)
Uses C++17 `std::filesystem::recursive_directory_iterator` to crawl a synthetic directory tree (~5,000 files across 5 levels of depth). Each iteration triggers OS system calls to read inode metadata, making this I/O-bound. The CPU spends most of its time stalled waiting for the kernel to return file metadata.

#### 3. SQLite Database Scanner (`db_lookup.cpp`)
Executes `SELECT COUNT(*), SUM(LENGTH(log_message)) FROM server_logs WHERE log_message LIKE '%CRITICAL ERROR%'` against a ~500MB database with 5 million rows. The `LIKE '%..%'` pattern forces SQLite to do byte-by-byte string comparison (no index acceleration), which means:
- Sequential memory access pattern (prefetcher-friendly—it can predict the next cache line)
- But massive branch misprediction because each character comparison branches unpredictably

**Variants:**
- `db_lookup_scan.cpp`: Pulls rows individually with `sqlite3_step()` into C++ and does the string match manually with `memcmp`
- Software prefetch variants with `__builtin_prefetch()` at distances of 64 and 128 bytes ahead
- Blocked scan variants that process the string in chunks of 4KB, 16KB, or 64KB to improve cache line reuse

#### 4. JSON Parser (`json_parse.cpp`)
A hand-written JSON parser that:
1. Counts structural characters (`{`, `}`, `[`, `]`, `:`, `,`, `"`)
2. Parses the full document tracking objects, arrays, strings, numbers, bools, and nulls
3. The AVX2 variant uses `_mm256_cmpeq_epi8` to compare 32 bytes simultaneously against each structural character, using `_mm256_movemask_epi8` + `__builtin_popcount` to count matches

### The Profiling Harness

The `model_loader.py` server (1,131 lines) is the main brain:
- **PAPI integration**: On Linux, it uses `pypapi` to directly read CPU hardware performance counters (total cycles, total instructions, branch mispredictions, LLC misses). On Windows, it falls back to zero values.
- **AMD µProf integration**: On Windows with AMD hardware, it can wrap tool execution with AMD's profiling tool to capture PMU data
- **Tool routing**: The LLM's output is parsed for tool-call JSON. If the model emits `<tool_call>{"name": "query_database", "arguments": {"db_path": "..."}}`, the router intercepts it, runs the C++ binary, and feeds the result back.
- **Multi-step loop**: Can chain up to N tool calls per request (generate → parse → execute → append result → generate again)
- **Direct pipeline mode**: Bypasses the LLM entirely to run tools in sequence, measuring pure tool overhead without LLM orchestration time
- **CSV logging**: Every run is logged with timestamps, counter values, wall times, and step traces

---

## 4. The Data: What Was Measured

### Legacy Single-Step Results (March 19-23)

| Workload | CPU Time (ms) | IPC | Branch Misses | LLC Misses |
|----------|--------------|-----|---------------|------------|
| Base Token Generation | 22.38 | 2.343 | 47,595 | 31,054 |
| Math Tool | 20.70 | 1.866 | 497,257 | 120,212 |
| I/O Walker | 21.61 | 1.663 | 164,528 | 72,276 |
| DB Query | 24.97 | 2.057 | 16,996,029 | 92,226 |

> [!WARNING]
> These "legacy" numbers measured only a narrow Python CPU window (~20ms), **not** the full tool execution time. This was discovered and fixed—the actual tool wall times are ~6-10 seconds each.

### Updated Single-Step Results (April 3-5, with AMDuProf)

| Workload | Wall Time (ms) | IPC | Branch Misses | LLC Misses |
|----------|---------------|-----|---------------|------------|
| Math Baseline | 10,470 | 0.454 | 4,142,711 | 55,882,613 |
| Math AVX2 | 10,659 | 0.557 | 4,548,491 | 65,251,982 |
| Math Iterative | 10,378 | 0.564 | 3,574,497 | 49,899,519 |
| JSON Baseline | 10,176 | 0.645 | 4,367,753 | 62,023,400 |
| JSON AVX2 | 10,379 | 0.821 | 4,166,167 | 48,776,855 |
| DB Scan Baseline | 10,254 | 2.367 | 12,920,713 | 67,176,742 |
| DB Blocked 4K | 10,588 | 1.514 | 8,526,597 | 84,231,749 |
| DB Blocked 16K | 10,025 | 1.759 | 14,265,127 | 107,465,248 |
| DB Blocked 64K | 9,835 | 1.063 | 5,201,285 | 73,244,328 |

### Multi-Step Results (Test 20: DB → JSON → Math → I/O)

| Metric | Value |
|--------|-------|
| Request wall time | 42,896 ms (~43 sec) |
| Tool wall time (sum) | 25,593 ms (~26 sec) |
| Python window | 26 ms |
| IPC | 1.241 |
| Branch mispredictions | 21,673,909 |
| LLC misses | 294,059,959 |

Tool execution = ~59.7% of total request wall time.

### Pipeline Mode (Direct vs. LLM-Routed)

| Mode | Request Wall (ms) | Tool Wall (ms) | Python Window (ms) |
|------|-------------------|-----------------|---------------------|
| LLM tool routing | 42,896 | 25,593 | 26.20 |
| Direct pipeline | 26,051 | 26,049 | 0.00 |

Direct pipeline is ~39% faster because it skips all LLM inference (GPU forward passes between tool steps).

### Scaling Results (20 requests, concurrency 4)

| Metric | Baseline (ms) | Prefetch128 (ms) | Delta |
|--------|--------------|-------------------|-------|
| P50 | 51,659 | 49,247 | -4.67% |
| P95 | 58,448 | 56,511 | -3.31% |
| P99 | 58,448 | 56,580 | -3.19% |
| Mean | 50,309 | 48,661 | -3.28% |

---

## 5. Validation: Do the Numbers Make Sense?

### ✅ Things That Check Out

1. **Tool wall times are consistent**: Every tool takes ~6.3-6.5 seconds per invocation across dozens of runs. This is remarkably stable and suggests the workloads are properly sized.

2. **Multi-step total ≈ sum of parts**: 4 tools × ~6.4s = ~25.6s tool time. The measured 25,593ms matches perfectly.

3. **LLM overhead is real**: The ~17s gap between 43s total and 26s tool time represents 3-4 GPU inference rounds (~3-5s each for LLM generation), which is plausible for a 7B model.

4. **Direct pipeline ≈ pure tool time**: Direct pipeline (26,051ms) ≈ tool wall (26,049ms), confirming zero LLM overhead. The 2ms difference is Python routing overhead.

5. **DB has most branch misses**: The DB scan's byte-by-byte `LIKE` comparison across millions of randomized strings produces massive branch misprediction. The ~13-17M branch misses are consistent with the workload design.

6. **Prefetch improvement is modest but credible**: A 3-5% improvement from software prefetching on an already-prefetcher-friendly sequential scan is a realistic magnitude.

7. **IPC degradation pattern is correct**: 
   - Baseline token generation: IPC 2.34 (high—simple Python/tokenizer work)
   - Math parser: IPC 0.45-0.56 (low—branch-heavy recursion stalls the pipeline)
   - DB scan: IPC 1.06-2.37 (varies—sequential access but branch-heavy matching)
   - I/O walker: low IPC (kernel-space blocking)

### ⚠️ Things That Are Questionable

1. **Wildly varying PMU counters across concurrent runs**: In the scaling benchmark data, branch mispredictions range from **778,331 to 1,829,969,464** (a 2,350× range!) across nominally identical runs. LLC misses range from **27M to 294M** (a 10× range). This suggests severe PMU sampling noise, especially when the process is being time-sliced by the OS scheduler under concurrency.

2. **Some IPC values are suspiciously low (0.001, 0.12, 0.256)**: Several concurrent runs show IPC values below 0.5, which would mean the CPU is completing fewer than 1 instruction every 2-4 cycles. While possible under extreme contention, these values are likely PMU measurement artifacts—the counters may be capturing cycles from context switches or other processes.

3. **All tool wall times are suspiciously identical (~6.3-6.5s)**: Every tool takes almost exactly the same time (DB: 6.3s, Math: 6.3s, JSON: 6.4s, I/O: 6.3s). This is *extremely* unlikely given they do completely different work. The likely explanation: **the AMDuProf wrapper adds ~6s of overhead**, and the actual tool execution time is much shorter. The tools themselves report execution in nanoseconds (via `std::chrono`), but the `subprocess.run()` call includes process creation, uProf instrumentation startup, and teardown.

4. **The "updated" report_update.tex table shows IPC values of 0.831 and 0.865 for DB and I/O**: These are reasonable for pure tool execution but conflict with the same-day earlier measurements showing IPC of 2.057 for DB. The discrepancy is explained by the timing semantics fix—the updated measurements include the full request wall time (including GPU inference waiting), which dilutes the IPC.

---

## 6. Issues and Red Flags

### 🔴 Critical Issues

#### Issue 1: C++ Tools Report Zero Metrics (No Internal PMU)
The C++ tool binaries (`evaluator.cpp`, `io_walker.cpp`, `db_lookup.cpp`) all report `instructions: 0, branch_misses: 0, l3_misses: 0` in their JSON output. They only report `cycles` which is actually **wall-clock nanoseconds**, not CPU cycles:
```cpp
values[0] = ns;    // This is nanoseconds, NOT cycles
values[1] = 0;     // instructions always 0
values[2] = 0;     // branch_misses always 0
values[3] = 0;     // l3_misses always 0
```
The tools were designed to use PAPI counters internally (on Linux), but on Windows they have no PMU integration. **All the PMU data in the results comes from either the Python-level PAPI (Linux) or AMDuProf wrapper (Windows), NOT from the C++ tools themselves.** This is a significant methodology limitation.

#### Issue 2: PMU Data Source Is Unclear
The project was developed on Windows but the PAPI library only works on Linux. On Windows:
- The `PAPI_AVAILABLE` flag is `False`
- All Python-level counters return 0
- The only PMU source is AMD µProf, which wraps the *entire subprocess* (including process creation overhead)

The report tables present PMU numbers without clarifying which backend produced them. The legacy March data appears to be from a Linux machine (PAPI available), while the April data is from Windows (AMDuProf). **These are not directly comparable.**

#### Issue 3: Inconsistent Hardware Across Report Versions
- `report.tex` mentions "two NVIDIA Tesla V100S GPUs (32GB VRAM each)"
- `final_report.tex` says "Qwen2.5-7B-Instruct loaded on CUDA (single GPU)"
- `project-requirements.md` mentions "24GB RTX 4090 GPU"
- `README.md` says "RTX 3090, Python 3.10.x"

The hardware changed between report versions but this is never explicitly acknowledged.

### 🟡 Moderate Concerns

#### Issue 4: All Tool Wall Times Are ~6.3s (Possible AMDuProf Overhead)
As noted above, this uniformity across fundamentally different workloads is suspicious. The AMDuProf startup/teardown time likely dominates the measurement. A simple filesystem walk of 5,000 files should take milliseconds, not 6+ seconds.

#### Issue 5: Missing Control for Process Startup Overhead
Each tool is invoked via `subprocess.run()`, which on Windows involves:
1. Creating a new process (kernel object allocation)
2. Loading the executable image
3. Dynamic linker resolution
4. If AMDuProf: attaching the profiler, configuring PMU, starting sampling
5. Actual work
6. AMDuProf teardown
7. Process exit

None of this overhead is isolated or measured separately. For a tool whose actual work takes ~100ms, this overhead could be 60× the actual computation.

#### Issue 6: "Branch Mispredictions" for DB Query Changed 100×
- Legacy: 16,996,029 branch misses in 24.97ms
- Updated (direct scan, single-step): 5,201,285 – 14,265,127 branch misses in 9.8-10.6s
- Updated (multi-step): 21,673,909 branch misses total across 4 tools

The legacy value of ~17M branch misses in 25ms would imply **680 million branch mispredictions per second**—an extraordinarily high rate. At a 3GHz clock, that's one misprediction every ~4.4 cycles, which would mean *every branch* is being mispredicted. This is plausible for the `LIKE` comparison but the 25ms timing window is too short to have actually completed the DB scan.

#### Issue 7: Limited Statistical Rigor
The optimization comparisons (AVX2, iterative, blocked) are based on **single runs**. The report acknowledges this ("repetition is needed for confidence") but then draws conclusions from single data points. Assignment 4 explicitly required "run at least 3 times and report the average."

#### Issue 8: The JSON and Math AVX2 Variants Are Slower Despite Better IPC
The AVX2 math variant: 10,659ms (baseline: 10,470ms = **1.8% slower**)  
The AVX2 JSON variant: 10,379ms (baseline: 10,176ms = **2.0% slower**)

If the AMDuProf overhead is ~6s, the actual tool times are ~4.5s each. A 200ms difference on a 4.5s workload is ~4.4%, which could be explained by AMDuProf measurement noise or the additional SIMD pre-pass overhead. The report correctly notes this but doesn't investigate further.

### 🟢 Minor Observations

#### Issue 9: No `report.bib` or `report.bbl` File
References are manually typed in the `.tex` files using `\begin{thebibliography}` instead of BibTeX. This is acceptable but unusual for a conference-style paper.

#### Issue 10: Placeholder/Stub Files
- `profiling/counter_config.json` contains only `{"pmu": true}` (12 bytes)
- `profiling/parse_perf_data.py` contains only `# placeholder` (15 bytes)
- `profiling/perf_wrapper.sh` contains only `#` (2 bytes)
- These suggest the Linux profiling path was planned but never completed.

#### Issue 11: The Report Title and Hardware Don't Match README
The `report_update.tex` says "Windows Runtime Update Addendum" while the original `report.tex` describes a Linux-first setup with PAPI. The README says "Windows 10 Setup (RTX 3090, Python 3.10.x)." The hardware and OS context shifts across documents without clear documentation.

---

## 7. Report Quality Assessment

### What the Report Does Well
1. **Clear research motivation**: The connection between agentic AI and CPU bottlenecks is well-articulated
2. **Comprehensive tool suite**: Building 4 different tool archetypes (compute, I/O, memory, JSON) with multiple variants shows genuine engineering effort
3. **Real data**: The CSV logs contain actual measurements from real hardware runs
4. **Proper experimental structure**: Milestones 1-5 follow a logical progression
5. **Direct pipeline comparison**: This is a clever control experiment that isolates LLM orchestration overhead

### What the Report Does Poorly
1. **No error bars or confidence intervals**: Single-run comparisons for optimization variants
2. **Inadequate methodology explanation**: Which PMU backend produced which numbers? How is the measurement window defined on Windows vs. Linux?
3. **Missing hardware specification section**: CPU model, core count, cache sizes, memory capacity, DRAM speed—none are stated
4. **The AVX2 results contradict the hypothesis**: The report claims SIMD helps but the data shows it doesn't reduce wall time. This deserves deeper analysis, not just a footnote
5. **No connection to course material**: The project doesn't reference gem5 simulation, branch predictor theory, or prefetcher design from the course assignments. It reads as a standalone systems-measurement paper rather than a course project
6. **The report_update.tex is only an addendum**: It's 126 lines covering timing fixes and re-validation. The final_report.tex at 283 lines is the substantially more complete document but still lacks depth

### Relevance to Course Material

| Course Topic | Project Coverage |
|-------------|------------------|
| gem5 simulation | ❌ Not used |
| CPU pipeline models (in-order vs OOO) | ⚠️ Mentioned implicitly via IPC, not analyzed |
| Branch prediction | ✅ Branch misses measured but not analyzed with predictor theory |
| Cache hierarchy / prefetching | ✅ LLC misses measured; software prefetch attempted |
| Matrix multiplication / tiling | ❌ Not relevant to project topic |
| Hardware accelerator design | ❌ Not relevant to project topic |
| OpenMP parallelism | ❌ Not used |
| Cache blocking | ✅ Blocked DB scan attempted |
| SIMD/AVX2 | ✅ AVX2 variants for JSON and math |
| Energy modeling | ❌ Not attempted |

The project's topic (agentic AI CPU profiling) is **novel and interesting** but has limited overlap with the course's core simulator-based and hardware-design curriculum. It's essentially a **systems benchmarking** project rather than a **computer architecture** project. For Assignments 4+5 equivalence, one would expect to see gem5 simulation, cache/prefetcher analysis in a simulator, or accelerator design—none of which appear here.

---

## Summary for the Instructor

**Bottom line:** The students built a working end-to-end system, collected real measurements, and produced genuine results. The engineering effort is solid—12+ compiled C++ binaries, a 1,100-line Python server, multi-step workflows, scaling benchmarks, and multiple optimization variants. However:

1. The **measurement methodology has significant gaps** (PMU source confusion, process overhead conflation, single-run statistics)
2. The **numbers are generally in the right ballpark** but not precise enough for confident conclusions about specific optimizations
3. The **project topic diverges significantly from course material**—it's more "systems measurement" than "computer architecture"
4. The **reports need substantially more depth and rigor** to meet conference-paper standards

The work demonstrates:
- ✅ Ability to build complex systems
- ✅ Understanding of CPU performance bottlenecks (branch prediction, cache behavior)
- ⚠️ Limited connection to course-specific topics (simulation, accelerator design)
- ❌ Insufficient statistical rigor for optimization claims
