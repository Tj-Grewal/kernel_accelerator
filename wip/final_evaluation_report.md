# Final Project Evaluation Report

## "Beyond the GPU: A Microarchitectural Analysis of CPU-Side Bottlenecks in LLM Agentic Tool-Calling Workflows"

**Reviewer:** AI Peer Reviewer (simulating conference-level review)  
**Date:** April 9, 2026  
**Grading basis:** 160 pts total (Quality/Difficulty 30, Implementation/Results 60, Report Quality 50, Documentation/Code 20)

---

## Overall Score: **121 / 160** (75.6%)

| Category | Max | Score | Pct |
|---|---|---|---|
| Project Quality & Difficulty | 30 | 24 | 80% |
| Implementation & Results | 60 | 43 | 72% |
| Report Quality | 50 | 37 | 74% |
| Documentation & Code Instructions | 20 | 17 | 85% |
| **Total** | **160** | **121** | **75.6%** |

---

## 1. Project Quality & Difficulty — 24 / 30

### Strengths
- **Ambitious, well-motivated research question.** The project identifies a genuinely under-studied area (CPU-side overhead in agentic LLM workflows) and grounds it in a real paper (Raj et al., 2025). The framing as a "microarchitectural characterization" is creative and appropriate for a computer architecture course.
- **Full-stack implementation.** Deploying a 7B-parameter LLM locally, building an agentic FastAPI server, implementing four distinct C++ tool kernels, and integrating AMDuProf PMU counters represents a significant systems engineering effort.
- **All five milestones completed.** The project covers infrastructure setup (M1), single-step characterization (M2), multi-step profiling (M3), targeted optimizations (M4 reach), and scaling comparison (M5 reach). Many projects do not attempt the reach goals.

### Weaknesses & Deductions (−6)
- **Limited novelty in optimization techniques (−3).** The optimization variants (AVX2 token classification, iterative parser, cache blocking, software prefetch) are well-known textbook techniques. A conference submission would require either (a) novel optimizations designed specifically for agentic workloads, or (b) a much deeper analytical model explaining *why* classical techniques fail or succeed in this regime.
- **Single hardware platform (−2).** All experiments are on AMD Zen 3 only. The report acknowledges this but does not compensate with simulation (e.g., gem5) or analytical modeling. Cross-architecture comparison (Intel Alder Lake, ARM Neoverse) would strengthen generalizability.
- **Tool kernels are synthetic, not production-representative (−1).** The math evaluator, JSON parser, and IO walker are custom micro-benchmarks. Real agentic tools involve LangChain/LlamaIndex chains, Playwright browser automation, and API calls. The mapping from synthetic kernels to real-world tool calls is asserted but not validated.

### Actionable Fixes
1. **Add a gem5 simulation sweep.** Since assignment 1 used gem5, you could simulate the tool binaries on different CPU models (in-order vs. O3 vs. wide-issue) to show how bottleneck profiles shift across microarchitectures. This would significantly strengthen the "which microarch resources are most stressed" claim.
2. **Profile a real LangChain tool chain.** Run a LangChain agent with actual web retrieval, code execution sandbox, and vector DB lookup on the same hardware, and compare PMU signatures against your synthetic kernels. This validates the "datacenter primitive" analogy.
3. **Propose a novel optimization.** Consider a "speculative tool pre-execution" scheme where the CPU begins tool execution in parallel with the GPU's next token generation, using a prefix-match heuristic on the partial tool-call JSON. This would be a publishable idea.

---

## 2. Implementation & Results — 43 / 60

### Strengths
- **Clean, well-structured codebase.** The Python server (`model_loader.py`, 1146 lines) is comprehensive, with proper async lifecycle management, configurable profiling modes (direct vs. uProf), tool variant routing, and robust CSV logging.
- **16 C++ tool binaries.** The build script compiles all variants (baseline, AVX2, iterative, blocked {4K, 16K, 64K}, prefetch {32, 64, 128, 256}, JSON {baseline, AVX2}). This is a solid implementation surface.
- **Automated benchmarking pipeline.** The `tool_benchmark.py` + `scaling_benchmark.py` + `rerun_report_experiments.py` chain enables reproducible batch experiments with pooled statistical aggregation.
- **Professional plotting.** The `report_plots.py` (818 lines, 11 figures) generates publication-quality figures with proper color palettes, error bars, and annotations.

### Weaknesses & Deductions (−17)

#### Data Integrity & Statistical Rigor (−7)
- **Small sample sizes (−3).** Single-step wall times use N=10, PMU uses N=3 (some N=5). Multi-step and pipeline use N=3. Scaling uses a single 20-request batch (effectively N=1 per condition at the aggregate level). For a conference paper, N≥30 for timing and N≥10 for PMU would be expected to produce confidence intervals.
  
  > **Fix:** Add a `--min-runs 30` flag to `tool_benchmark.py` and rerun. Report 95% confidence intervals instead of standard deviation. For PMU, use `--min-runs 10`.

- **PMU data collected at process granularity (−2).** AMDuProf wraps the entire subprocess, so PMU counters include process creation, dynamic linker, and CRT startup overhead—not just the tool kernel. The report acknowledges this but does not quantify the contamination magnitude.

  > **Fix:** Add a "no-op" binary that immediately exits and measure its PMU baseline. Subtract this baseline from all tool PMU measurements and report the delta. Alternatively, instrument the C++ binaries with RDPMC inline (requires admin privileges) to get kernel-section-only counters.

- **IPC inconsistencies not fully resolved (−2).** Table 2 shows DB Block-4K IPC = 1.785 while Block-16K IPC = 0.603—a 3× difference for functionally similar code. The report explains this as "high-variance PMU sample" but does not provide per-run IPC values in the main text or show that the variance is statistically characterized.

  > **Fix:** Include a box-plot or violin plot of per-run IPC for all DB variants (you have the raw data in `tool_benchmark_uprof.csv`). Apply Chauvenet's criterion or Grubbs' test for outlier rejection and report both raw and cleaned IPC.

#### Experimental Design Gaps (−6)
- **AVX2 math parser optimization is fundamentally misdesigned (−3).** The AVX2 variant adds a `classify_tokens_avx2()` pre-pass that counts digits, operators, and whitespace, but the results of this classification are *never used* by the recursive descent parser. The parser still does byte-by-byte scanning. This means the AVX2 work is pure overhead—it's unsurprising that Math AVX2 ≈ Math Baseline. The report calls this "neutral" but does not diagnose the root cause.

  > **Fix:** Redesign the AVX2 math variant to use the classification results. For example, use AVX2 to build a skip-table that allows the parser to jump directly to operator positions, bypassing digit sequences in bulk. Alternatively, use SIMD to batch-convert digit runs to integers (similar to how simdjson accelerates number parsing).

- **Missing controlled experiment for orchestration overhead (−2).** The LLM-vs-Direct comparison (Table 4) is compelling but conflates orchestration overhead with GPU inference time. The report estimates GPU time as `request_wall - tool_wall - python_window`, but this is a residual, not a direct measurement. There's no CUDA event timing to isolate actual GPU kernel time vs. queue/launch overhead.

  > **Fix:** Add `torch.cuda.Event` timing around the `model.generate()` call in each inference round (before and after). This gives precise GPU-only time and reveals how much of the "GPU" time is actually host-side Python/CUDA-launch overhead.

- **No energy/power measurement (−1).** The project spec mentions "Joules/query" as an evaluation metric, but the report contains no energy data. This is a reach goal but is mentioned in the project requirements.

  > **Fix:** Use AMDuProf's built-in power profiling (`--power`) or RAPL counters to capture CPU package power during tool execution windows. Report µJ/tool-invocation for each kernel class.

#### Results Underexplored (−4)
- **Concurrency analysis is shallow (−2).** The scaling experiment uses a single configuration (20 requests, 4 workers) and reports only percentile latencies. There's no analysis of *why* latency increases 3.6×, no profiling of lock contention, thread scheduling, or CUDA stream multiplexing bottlenecks.

  > **Fix:** Run a sweep of concurrency levels (1, 2, 4, 8, 16 workers) and plot throughput, mean latency, and P99 vs. concurrency. Add `perf stat` or PMU sampling during concurrent runs to identify whether the bottleneck is GPU serialization, CPU cache contention, or Python GIL.

- **No roofline model or bottleneck classification framework (−2).** The report talks about "bottleneck map" (Section 5.1) but doesn't provide one. A formal roofline analysis (plotting operational intensity vs. achieved FLOPS/byte) for each tool class would turn qualitative observations into a quantitative taxonomy.

  > **Fix:** Compute operational intensity (instructions/LLC-miss or operations/byte-accessed) for each tool and plot on a roofline chart. This immediately classifies each tool as compute-, memory-, or latency-bound and provides a visual framework that reviewers can reference.

---

## 3. Report Quality — 37 / 50

### Strengths
- **Proper academic structure.** The report follows the required conference format: abstract, introduction, background, methodology, results, discussion, conclusion, bibliography. The abstract is well-written and provides specific quantitative claims.
- **Honest verification audit (Table 6).** The report explicitly flags which optimization claims survived re-verification and which did not. This intellectual honesty is rare and commendable.
- **Clear two-regime synthesis.** The central finding—CPU dominates at kernel level, orchestration dominates end-to-end, but CPU dominates again in direct pipeline mode—is articulated cleanly and has genuine insight value.

### Weaknesses & Deductions (−13)

#### Writing & Presentation (−5)
- **Background section is too superficial (−2).** Section 2 ("CPU Microarchitecture Primer") explains IPC, branch prediction, and LLC misses at an introductory textbook level. For a conference paper in computer architecture, this should instead cover *relevant prior work* in detail: how simdjson uses SIMD for JSON parsing, how databases optimize for memory-bound scans (TPC-H optimizations), and how existing agentic frameworks handle tool-calling overhead.

  > **Fix:** Replace Section 2 with a proper Related Work section that covers: (1) SIMD-accelerated parsing (simdjson, rapidjson), (2) CPU characterization of datacenter workloads (Kanev et al., ISCA 2015; Ferdman et al., ASPLOS 2012), (3) LLM serving systems (vLLM, TGI) and their CPU-side overhead, (4) the Raj et al. paper in greater analytical depth.

- **Discussion section repeats results instead of interpreting them (−2).** Section 7.1 and 7.2 mostly restate numbers already in the results tables. A conference discussion should offer deeper interpretation: Why does the iterative parser improve wall time but not branch misses? Why does prefetching help tail latency but hurt median? What does this imply for hardware design (e.g., should future CPUs add string-matching accelerator instructions)?

  > **Fix:** Add a "Implications for Hardware Design" subsection that extracts design lessons. Add a "Comparison with Raj et al." subsection that quantitatively compares your findings with their reported CPU share percentages on their hardware.

- **Minor LaTeX quality issues (−1).** The report uses `\textmu` for the micro symbol but should use `\textmu{}Prof` consistently. Some tables have inconsistent significant figures (e.g., 683.9 vs. 682.5—both to one decimal—but 0.603 IPC vs. 1.785 IPC—three decimals vs. three). The bibliography has only 4 references, which is far below the required "at least four" for a progress report and inadequate for a final report.

#### Missing Content (−8)
- **No Related Work section (−3).** This is a major omission for a conference paper. The four references in the bibliography are not discussed in the body beyond a one-sentence citation of Raj et al.

  > **Fix:** Add a 1-page Related Work section discussing at least 8-10 papers, organized into categories: (a) LLM serving infrastructure, (b) CPU workload characterization, (c) SIMD-accelerated parsing, (d) agentic AI frameworks.

  Suggested additional references:
  - Kanev et al., "Profiling a Warehouse-Scale Computer," ISCA 2015
  - Langdale & Lemire, "Parsing Gigabytes of JSON per Second," VLDB 2019 (simdjson)
  - Kwon et al., "Efficient Memory Management for LLM Serving with PagedAttention," SOSP 2023 (vLLM)
  - Significant Gravitas, "AutoGPT" / LangChain documentation for agentic patterns
  - Ferdman et al., "Clearing the Clouds," ASPLOS 2012

- **Missing contribution statement (−2).** The project requirements explicitly state: "Your project report Appendix should include a description of each project member's contribution." This is absent.

  > **Fix:** Add an Appendix C with a contribution matrix listing each member's work on code, report, and presentation.

- **No threat-to-validity / external validity discussion (−1).** Beyond the limitations section, the report should explicitly discuss whether results generalize to other LLMs (larger models, different architectures), other tool types, and other operating systems.

  > **Fix:** Add a "Threats to Validity" paragraph in the Discussion covering construct validity (are synthetic tools representative?), internal validity (is PMU contamination controlled?), and external validity (does this generalize beyond Zen 3 + Qwen-7B?).

- **Page count issue (−2).** The main body is approximately 8 pages with generous figure spacing, while the requirement allows 10. The report could use the extra space for Related Work and deeper analysis.

  > **Fix:** Expand to use the full 10-page allocation with the Related Work section, deeper Discussion, and contribution statement.

---

## 4. Documentation & Code Instructions — 17 / 20

### Strengths
- **Excellent README.** The `README.md` provides step-by-step setup instructions for Windows, build commands for all 16 C++ binaries, and end-to-end workflow commands for every experiment type.
- **Reproducible pipeline.** The `scripts/rerun_full_windows.ps1` allows one-command reproduction of all results. The benchmark scripts accept configurable parameters.
- **Clean code organization.** The directory structure (`src/`, `tools/`, `scripts/`, `workloads/`, `results/`, `profiling/`) is logical and well-separated.

### Weaknesses & Deductions (−3)
- **No inline code comments in C++ tools (−1).** The C++ files have minimal comments. The AVX2 intrinsics code especially needs comments explaining the SIMD strategy (e.g., why specific byte comparisons are chosen, what the popcount result represents).

  > **Fix:** Add block comments to each SIMD function explaining the algorithm in 3-4 sentences.

- **No test suite (−1).** There are no unit tests for the C++ tools or the Python server. A `tests/` directory with at least correctness checks (does the iterative parser produce the same result as the recursive parser?) would be expected.

  > **Fix:** Add a `tests/` directory with: (a) Python `pytest` tests verifying the tool routing logic, (b) C++ correctness tests comparing baseline vs. optimized outputs.

- **Missing DB workload generation in default validation (−1).** The `run_validation_windows.ps1` skips DB payload generation, but the DB tool is the most important memory-bound benchmark. Users following the README cannot validate the DB tool without manual intervention.

  > **Fix:** Add a `--include-db` flag or a separate `generate_db_payload.ps1` script with clear instructions.

---

## Alignment with Course Assignments

The project successfully demonstrates competencies mapped from the three course assignments:

| Assignment Concept | Project Implementation | Quality |
|---|---|---|
| **A1:** Performance metrics (IPC, cycles, CPI) and measurement methodology | PMU counters via AMDuProf capturing IPC, cycles, instructions | ✅ Good |
| **A1:** CPU model comparison (in-order vs. OOO) | IPC comparison across tool classes showing pipeline utilization | ✅ Good |
| **A1:** Memory hierarchy impact | LLC miss analysis across tool classes | ✅ Good |
| **A2:** Branch prediction and misprediction analysis | Branch misprediction counts per tool, branch-heavy vs. streaming analysis | ✅ Good |
| **A2:** Predictor design tradeoffs | Discussion of why recursive parsers defeat branch predictors | ⚠️ Surface-level |
| **A3:** Prefetching design (stride, GHB, feedback) | Software prefetching with distance sweeps (32, 64, 128, 256 bytes) | ✅ Good, but no feedback mechanism |
| **A3:** Prefetch accuracy/timeliness metrics | Tail latency vs. median tradeoff analysis | ⚠️ No accuracy/timeliness metrics |
| **A3:** Cache blocking and locality | Block size sweep (4K, 16K, 64K) | ✅ Good |

> [!IMPORTANT]
> The project maps well to assignments 1 and 3 (performance modeling, prefetching, cache hierarchy) but underutilizes assignment 2 concepts (detailed branch predictor analysis). Adding a TAGE vs. bimodal comparison on the tool workloads (via gem5 or champsim trace replay) would strengthen this connection.

---

## Conference-Level Readiness Assessment

### Current State: **Workshop-level paper** (e.g., ISCA workshop, MLSys workshop)

### Gap to Top-Tier Venue (ISCA, MICRO, HPCA, ASPLOS)

| Requirement | Status | Gap |
|---|---|---|
| Novel contribution | ⚠️ Characterization only | Need novel optimization or analytical model |
| Experimental rigor | ⚠️ Small N, single platform | Need ≥2 platforms, ≥30 runs, CI/PI |
| Related work coverage | ❌ Missing section | Need 10+ citations with comparative analysis |
| Analytical depth | ⚠️ Descriptive | Need roofline model, analytical bottleneck taxonomy |
| Reproducibility | ✅ Good | Scripts provided, mostly reproducible |
| Writing quality | ⚠️ Good but surface | Need deeper discussion, design implications |

### Roadmap to Conference Submission

#### Phase 1: Strengthen the Characterization (2-3 weeks)
1. **Add gem5 simulation** of tool binaries on 3+ CPU configurations (narrow in-order, wide OOO, ARM)
2. **Build a roofline model** for each tool class, plotting operational intensity vs. achieved bandwidth/throughput
3. **Increase statistical power** to N≥30 for timing, N≥10 for PMU, with proper confidence intervals
4. **Add CUDA event timing** to decompose GPU inference time from queue/launch overhead
5. **Profile a real LangChain tool chain** alongside synthetic kernels

#### Phase 2: Add Novelty (2-3 weeks)
6. **Design and implement "speculative tool pre-execution"** — begin tool work while GPU is still generating the tool-call JSON, using prefix-match heuristics
7. **Implement a SIMD-accelerated tool-call JSON parser** using simdjson principles, targeting the prompt-reassembly bottleneck
8. **Build an analytical cost model** that predicts tool-chain latency from PMU signatures and workload characteristics

#### Phase 3: Polish for Submission (1-2 weeks)
9. **Write a proper Related Work section** (1 page, 10+ citations)
10. **Add roofline plots and bottleneck taxonomy figure** as the key visual contribution
11. **Add energy measurements** (RAPL or AMDuProf power profiling)
12. **Expand the discussion** with hardware design implications

---

## Detailed Metric Tables

### Table A: Report Content Checklist

| Required Element | Present | Quality (1-5) | Notes |
|---|---|---|---|
| Title | ✅ | 5 | Descriptive and specific |
| Abstract | ✅ | 4 | Good quantitative claims, slightly long |
| Introduction | ✅ | 4 | Well-motivated, clear RQs |
| Background | ✅ | 2 | Too introductory, should be Related Work |
| Methodology | ✅ | 4 | Detailed setup, good profiling methodology |
| Evaluation results | ✅ | 3 | Present but underanalyzed in places |
| Discussion | ✅ | 3 | Repeats results, limited interpretation |
| Conclusion | ✅ | 4 | Clear summary of findings |
| References | ✅ | 2 | Only 4 references—insufficient |
| Appendices | ✅ | 4 | Good supplementary figures and commands |
| Contribution statement | ❌ | 0 | **Required but missing** |
| ≤10 pages | ✅ | — | ~8 pages main body |

### Table B: Code Quality Metrics

| Metric | Value | Assessment |
|---|---|---|
| Total Python LOC | ~3,800 | Substantial |
| Total C++ LOC | ~1,100 | Adequate |
| Build automation | Yes (PowerShell) | Good |
| Test coverage | 0% | Poor — no tests |
| Code documentation | Minimal | Needs improvement |
| Error handling | Good (timeouts, fallbacks) | Well-designed |
| Reproducibility scripts | 4 scripts | Good |
| Generated figures | 24 PNGs | Excellent |
| Raw data preserved | 6 CSVs | Good |

### Table C: Figure Quality Assessment

| Figure | Title | Quality | Issues |
|---|---|---|---|
| Fig 1 | Tool wall times | ✅ Good | Error bars present, color-coded |
| Fig 2 | Box plots | ✅ Good | Shows distribution well |
| Fig 3 | Microarch profile | ✅ Good | Three-panel PMU comparison |
| Fig 4 | Math variants | ✅ Good | Clear comparison |
| Fig 5 | JSON variants | ✅ Good | Clear SIMD benefit shown |
| Fig 6 | DB variants | ✅ Good | Shows near-parity honestly |
| Fig 7 | uProf overhead | ✅ Excellent | Important methodological figure |
| Fig 8 | Pipeline comparison | ✅ Good | Key finding well-visualized |
| Fig 9 | Scaling comparison | ⚠️ Fair | Only 2 configurations compared |
| Fig 10 | Pipeline utilization | ✅ Good | OOO bounds shown |
| Fig 11 | Multi-step breakdown | ✅ Good | Per-turn decomposition |
| Fig A1 | Four-way comparison | ⚠️ Fair | Log scale hard to read |
| Fig A2 | Legacy vs. updated | ✅ Good | Measurement scope illustration |
| Fig A3 | DB run stability | ✅ Good | Shows PMU variance |

---

## Summary of Key Actionable Items (Priority Order)

> [!CAUTION]
> **Critical fixes** needed for full marks:

1. **Add contribution statement appendix** (required by rubric, 0-effort fix)
2. **Fix Math AVX2 design** — the SIMD pre-pass results are unused; either feed classification into the parser or remove the variant and explain why SIMD doesn't help recursive descent
3. **Add Related Work section** (1 page, 10+ citations covering adjacent areas)

> [!WARNING]
> **Important improvements** for a strong grade:

4. Increase sample sizes (N≥30 timing, N≥10 PMU) and report confidence intervals
5. Add CUDA event timing to decompose GPU vs. launch overhead
6. Add concurrency sweep (1, 2, 4, 8, 16 workers) instead of single 4-worker config
7. Add unit tests for C++ tools and Python logic

> [!TIP]
> **Conference-level enhancements:**

8. Add gem5 simulation on multiple CPU configurations
9. Build roofline model and bottleneck taxonomy figure
10. Design and implement a novel optimization (speculative tool pre-execution)
11. Profile real LangChain/LlamaIndex tool chain
12. Add energy/power measurements
