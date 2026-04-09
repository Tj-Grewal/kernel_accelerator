"""
Standalone tool benchmark: direct timing (no profiler overhead) + AMDuProf PMU.

Usage:
    python src/tool_benchmark.py                 # 10 direct runs + 5 AMDuProf runs
    python src/tool_benchmark.py --runs 5        # 5 direct runs
    python src/tool_benchmark.py --skip-uprof    # skip AMDuProf PMU runs
    python src/tool_benchmark.py --fresh         # overwrite previous CSV outputs
"""

import argparse
import csv
import json
import os
import re
import statistics
import subprocess
import time
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

ROOT_DIR = Path(__file__).resolve().parent.parent
RESULTS_DIR = ROOT_DIR / "results"
TOOLS_DIR = ROOT_DIR / "tools"
WORKLOADS_DIR = ROOT_DIR / "workloads" / "single_step"
UPROF_PCM_PATH = Path("C:/Program Files/AMD/AMDuProf/bin/AMDuProfPcm.exe")
UPROF_CONFIG_FILE = ROOT_DIR / "profiling" / "uprof_pmu_windows.xml"

DIRECT_CSV = RESULTS_DIR / "tool_benchmark_direct.csv"
UPROF_CSV = RESULTS_DIR / "tool_benchmark_uprof.csv"
SUMMARY_CSV = RESULTS_DIR / "tool_benchmark_summary.csv"

DIRECT_HEADERS = [
    "timestamp", "tool_name", "category", "run_id",
    "wall_ms", "tool_ns", "error",
]

UPROF_HEADERS = [
    "timestamp", "tool_name", "category", "run_id",
    "uprof_wall_ms", "cycles", "instructions", "ipc",
    "branch_misses", "l3_misses", "error",
]

TOOL_CONFIGS = [
    {
        "name": "Math Baseline",
        "binary": "calculator/eval_baseline.exe",
        "workload": "math_stress_payload.txt",
        "category": "compute",
    },
    {
        "name": "Math AVX2",
        "binary": "calculator/eval_avx2.exe",
        "workload": "math_stress_payload.txt",
        "category": "compute",
    },
    {
        "name": "Math Iterative",
        "binary": "calculator/eval_iterative.exe",
        "workload": "math_stress_payload.txt",
        "category": "compute",
    },
    {
        "name": "JSON Baseline",
        "binary": "json_parser/json_parse_baseline.exe",
        "workload": "json_stress_payload.json",
        "category": "mixed",
    },
    {
        "name": "JSON AVX2",
        "binary": "json_parser/json_parse_avx2.exe",
        "workload": "json_stress_payload.json",
        "category": "mixed",
    },
    {
        "name": "IO Walker",
        "binary": "io_walker/io_walker_baseline.exe",
        "workload": "mock_fs_payload",
        "category": "io",
    },
    {
        "name": "DB Baseline (LIKE)",
        "binary": "db_retrieval/db_lookup_baseline.exe",
        "workload": "mock_db_payload.db",
        "category": "memory",
    },
    {
        "name": "DB Scan",
        "binary": "db_retrieval/db_lookup_scan_baseline.exe",
        "workload": "mock_db_payload.db",
        "category": "memory",
    },
    {
        "name": "DB Block4k",
        "binary": "db_retrieval/db_lookup_scan_blocked4k.exe",
        "workload": "mock_db_payload.db",
        "category": "memory",
    },
    {
        "name": "DB Block16k",
        "binary": "db_retrieval/db_lookup_scan_blocked16k.exe",
        "workload": "mock_db_payload.db",
        "category": "memory",
    },
    {
        "name": "DB Block64k",
        "binary": "db_retrieval/db_lookup_scan_blocked64k.exe",
        "workload": "mock_db_payload.db",
        "category": "memory",
    },
    {
        "name": "DB Prefetch32",
        "binary": "db_retrieval/db_lookup_scan_prefetch32.exe",
        "workload": "mock_db_payload.db",
        "category": "memory",
    },
    {
        "name": "DB Prefetch64",
        "binary": "db_retrieval/db_lookup_scan_prefetch64.exe",
        "workload": "mock_db_payload.db",
        "category": "memory",
    },
    {
        "name": "DB Prefetch128",
        "binary": "db_retrieval/db_lookup_scan_prefetch128.exe",
        "workload": "mock_db_payload.db",
        "category": "memory",
    },
    {
        "name": "DB Prefetch256",
        "binary": "db_retrieval/db_lookup_scan_prefetch256.exe",
        "workload": "mock_db_payload.db",
        "category": "memory",
    },
]


def resolve_binary(rel: str) -> str:
    return str((TOOLS_DIR / rel).resolve())


def resolve_workload(name: str) -> str:
    return str((WORKLOADS_DIR / name).resolve())


def run_direct(binary: str, workload: str) -> Tuple[float, int, Optional[str]]:
    """Run tool directly (no profiler). Returns (wall_ms, tool_ns, error)."""
    t0 = time.perf_counter()
    try:
        result = subprocess.run(
            [binary, workload],
            capture_output=True,
            text=True,
            check=False,
            timeout=300,
        )
    except subprocess.TimeoutExpired:
        return 0.0, 0, "timeout"
    wall_ms = (time.perf_counter() - t0) * 1000

    stdout = result.stdout.strip()
    tool_ns = 0
    try:
        data = json.loads(stdout)
        metrics = data.get("metrics", {})
        tool_ns = metrics.get("wall_ns", metrics.get("cycles", 0))
    except json.JSONDecodeError:
        pass

    error = None
    if result.returncode != 0:
        error = (result.stderr or "unknown error").strip()[:200]

    return wall_ms, tool_ns, error


def extract_uprof_metric(output: str, metric_name: str) -> float:
    pattern = rf"^{re.escape(metric_name)},([0-9.]+)"
    match = re.search(pattern, output, re.MULTILINE)
    if not match:
        return 0.0
    return float(match.group(1))


def run_with_uprof(binary: str, workload: str) -> Tuple[float, Dict[str, float], Optional[str]]:
    """Run tool with AMDuProf PMU wrapper. Returns (wall_ms, pmu_metrics, error)."""
    cmd = [
        str(UPROF_PCM_PATH),
        "-r",
        "-i", str(UPROF_CONFIG_FILE.resolve()),
        "-C",
        "-d", "5",
        "-c", "core=0",
        "--",
        binary,
        workload,
    ]

    t0 = time.perf_counter()
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            check=False,
            timeout=120,
        )
    except subprocess.TimeoutExpired:
        return 0.0, {}, "uprof timeout"
    wall_ms = (time.perf_counter() - t0) * 1000

    combined = (result.stdout or "") + "\n" + (result.stderr or "")

    metrics = {
        "cycles": extract_uprof_metric(combined, "CPU Cycles"),
        "instructions": extract_uprof_metric(combined, "Retired Instructions"),
        "branch_misses": extract_uprof_metric(combined, "Branch Mispredictions"),
        "l3_misses": extract_uprof_metric(combined, "L3 Miss"),
    }
    ipc = metrics["instructions"] / metrics["cycles"] if metrics["cycles"] > 0 else 0.0
    metrics["ipc"] = round(ipc, 4)

    error = None
    if not any(v > 0 for v in [metrics["cycles"], metrics["instructions"]]):
        error = "no PMU data returned"

    return wall_ms, metrics, error


def _init_csv(path: Path, headers: List[str], fresh: bool) -> None:
    if fresh or not path.exists():
        with open(path, "w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerow(headers)


def init_csvs(fresh: bool):
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    _init_csv(DIRECT_CSV, DIRECT_HEADERS, fresh)
    _init_csv(UPROF_CSV, UPROF_HEADERS, fresh)


def log_direct(tool_name: str, category: str, run_id: int,
               wall_ms: float, tool_ns: int, error: Optional[str]):
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with open(DIRECT_CSV, "a", newline="", encoding="utf-8") as f:
        csv.writer(f).writerow([
            ts, tool_name, category, run_id,
            round(wall_ms, 3), tool_ns, error or "",
        ])


def log_uprof(tool_name: str, category: str, run_id: int,
              wall_ms: float, metrics: Dict[str, float], error: Optional[str]):
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with open(UPROF_CSV, "a", newline="", encoding="utf-8") as f:
        csv.writer(f).writerow([
            ts, tool_name, category, run_id,
            round(wall_ms, 2),
            int(metrics.get("cycles", 0)),
            int(metrics.get("instructions", 0)),
            round(metrics.get("ipc", 0), 4),
            int(metrics.get("branch_misses", 0)),
            int(metrics.get("l3_misses", 0)),
            error or "",
        ])


def write_summary(results: dict):
    with open(SUMMARY_CSV, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([
            "tool_name", "category", "n_direct", "n_uprof",
            "wall_mean_ms", "wall_median_ms", "wall_stdev_ms",
            "wall_min_ms", "wall_max_ms", "wall_p95_ms",
            "tool_ns_mean", "tool_ns_median",
            "uprof_cycles_mean", "uprof_instructions_mean", "uprof_ipc_mean",
            "uprof_branch_misses_mean", "uprof_l3_misses_mean",
            "uprof_cycles_median", "uprof_instructions_median", "uprof_ipc_median",
            "uprof_branch_misses_median", "uprof_l3_misses_median",
        ])
        for name, data in results.items():
            walls = data.get("walls", [])
            nss = data.get("nss", [])
            uprof_runs = data.get("uprof", [])

            n_direct = len(walls)
            n_uprof = len(uprof_runs)

            if walls:
                w_mean = statistics.mean(walls)
                w_median = statistics.median(walls)
                w_stdev = statistics.pstdev(walls) if len(walls) > 1 else 0.0
                w_min = min(walls)
                w_max = max(walls)
                sorted_walls = sorted(walls)
                idx_95 = min(len(sorted_walls) - 1, int(round((len(sorted_walls) - 1) * 0.95)))
                w_p95 = sorted_walls[idx_95]
            else:
                w_mean = w_median = w_stdev = w_min = w_max = w_p95 = 0.0

            ns_mean = statistics.mean(nss) if nss else 0
            ns_median = statistics.median(nss) if nss else 0

            if uprof_runs:
                cyc_mean = statistics.mean([r["cycles"] for r in uprof_runs])
                ins_mean = statistics.mean([r["instructions"] for r in uprof_runs])
                ipc_mean = statistics.mean([r["ipc"] for r in uprof_runs])
                br_mean = statistics.mean([r["branch_misses"] for r in uprof_runs])
                l3_mean = statistics.mean([r["l3_misses"] for r in uprof_runs])

                cyc_median = statistics.median([r["cycles"] for r in uprof_runs])
                ins_median = statistics.median([r["instructions"] for r in uprof_runs])
                ipc_median = statistics.median([r["ipc"] for r in uprof_runs])
                br_median = statistics.median([r["branch_misses"] for r in uprof_runs])
                l3_median = statistics.median([r["l3_misses"] for r in uprof_runs])
            else:
                cyc_mean = ins_mean = ipc_mean = br_mean = l3_mean = 0.0
                cyc_median = ins_median = ipc_median = br_median = l3_median = 0.0

            writer.writerow([
                name, data.get("category", ""),
                n_direct, n_uprof,
                round(w_mean, 3), round(w_median, 3), round(w_stdev, 3),
                round(w_min, 3), round(w_max, 3), round(w_p95, 3),
                int(ns_mean), int(ns_median),
                int(cyc_mean), int(ins_mean), round(ipc_mean, 4),
                int(br_mean), int(l3_mean),
                int(cyc_median), int(ins_median), round(ipc_median, 4),
                int(br_median), int(l3_median),
            ])


def main():
    parser = argparse.ArgumentParser(description="Standalone tool benchmark")
    parser.add_argument("--runs", type=int, default=10, help="Direct timing runs per tool")
    parser.add_argument("--uprof-runs", type=int, default=5, help="AMDuProf runs per tool")
    parser.add_argument("--warmup-runs", type=int, default=2, help="Unlogged direct warmup runs per tool")
    parser.add_argument("--uprof-warmup-runs", type=int, default=1, help="Unlogged AMDuProf warmup runs per tool")
    parser.add_argument("--cooldown-ms", type=int, default=20, help="Sleep between measured runs to reduce burst effects")
    parser.add_argument("--fresh", action="store_true", help="Overwrite output CSV files for a clean run")
    parser.add_argument("--skip-uprof", action="store_true", help="Skip AMDuProf runs")
    args = parser.parse_args()

    init_csvs(args.fresh)

    has_uprof = UPROF_PCM_PATH.exists() and UPROF_CONFIG_FILE.exists()
    if not has_uprof:
        print("[WARN] AMDuProf not found; skipping PMU runs.")

    results: Dict[str, dict] = {}

    # Phase 1: Direct timing
    print(f"\n{'='*60}")
    print(f"PHASE 1: Direct timing ({args.runs} runs per tool)")
    print(f"{'='*60}\n")

    for cfg in TOOL_CONFIGS:
        binary = resolve_binary(cfg["binary"])
        workload = resolve_workload(cfg["workload"])
        name = cfg["name"]
        cat = cfg["category"]

        if not os.path.exists(binary):
            print(f"  [SKIP] {name}: binary not found at {binary}")
            continue

        results[name] = {"category": cat, "walls": [], "nss": [], "uprof": []}
        print(f"  {name}:", end=" ", flush=True)

        for _ in range(max(0, args.warmup_runs)):
            run_direct(binary, workload)

        for run_id in range(1, args.runs + 1):
            wall_ms, tool_ns, error = run_direct(binary, workload)
            if error:
                print(f"E", end="", flush=True)
            else:
                results[name]["walls"].append(wall_ms)
                results[name]["nss"].append(tool_ns)
                print(f".", end="", flush=True)
            log_direct(name, cat, run_id, wall_ms, tool_ns, error)
            if args.cooldown_ms > 0:
                time.sleep(args.cooldown_ms / 1000.0)

        walls = results[name]["walls"]
        if walls:
            mean = statistics.mean(walls)
            med = statistics.median(walls)
            sd = statistics.pstdev(walls) if len(walls) > 1 else 0.0
            print(f" mean={mean:.1f}ms median={med:.1f}ms stdev={sd:.1f}ms")
        else:
            print(" (no successful runs)")

    # Phase 2: AMDuProf PMU characterization
    if has_uprof and not args.skip_uprof:
        print(f"\n{'='*60}")
        print(f"PHASE 2: AMDuProf PMU ({args.uprof_runs} runs per tool)")
        print(f"{'='*60}\n")

        for cfg in TOOL_CONFIGS:
            binary = resolve_binary(cfg["binary"])
            workload = resolve_workload(cfg["workload"])
            name = cfg["name"]
            cat = cfg["category"]

            if not os.path.exists(binary):
                continue
            if name not in results:
                results[name] = {"category": cat, "walls": [], "nss": [], "uprof": []}

            print(f"  {name}:", end=" ", flush=True)

            for _ in range(max(0, args.uprof_warmup_runs)):
                run_with_uprof(binary, workload)

            for run_id in range(1, args.uprof_runs + 1):
                wall_ms, metrics, error = run_with_uprof(binary, workload)
                if error:
                    print(f"E", end="", flush=True)
                else:
                    results[name]["uprof"].append(metrics)
                    print(f".", end="", flush=True)
                log_uprof(name, cat, run_id, wall_ms, metrics, error)
                if args.cooldown_ms > 0:
                    time.sleep(args.cooldown_ms / 1000.0)

            uprof = results[name]["uprof"]
            if uprof:
                ipc_avg = statistics.mean([r["ipc"] for r in uprof])
                br_avg = statistics.mean([r["branch_misses"] for r in uprof])
                l3_avg = statistics.mean([r["l3_misses"] for r in uprof])
                print(f" IPC={ipc_avg:.3f} BR={br_avg:,.0f} L3={l3_avg:,.0f}")
            else:
                print(" (no successful runs)")

    # Write summary
    write_summary(results)

    print(f"\n{'='*60}")
    print(f"RESULTS SAVED:")
    print(f"  Direct: {DIRECT_CSV}")
    if has_uprof and not args.skip_uprof:
        print(f"  uProf:  {UPROF_CSV}")
    print(f"  Summary: {SUMMARY_CSV}")
    print(f"{'='*60}\n")


if __name__ == "__main__":
    main()
