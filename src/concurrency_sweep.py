"""
concurrency_sweep.py — Sweep concurrency levels and profile bottlenecks.

Runs the scaling benchmark at multiple concurrency levels (1, 2, 4, 8, 16)
to characterize throughput, mean latency, and P99 vs. concurrency.

Usage:
    # Start the server first:  python src/model_loader.py
    python src/concurrency_sweep.py
    python src/concurrency_sweep.py --levels 1,2,4,8 --requests 10
"""

import argparse
import csv
import math
import statistics
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Tuple

import requests

ROOT_DIR = Path(__file__).resolve().parent.parent
RESULTS_DIR = ROOT_DIR / "results"
RESULTS_DIR.mkdir(parents=True, exist_ok=True)

API_URL = "http://localhost:2000/generate"
SWEEP_CSV = RESULTS_DIR / "concurrency_sweep.csv"


def percentile(values: List[float], pct: float) -> float:
    if not values:
        return 0.0
    values = sorted(values)
    if len(values) == 1:
        return values[0]
    k = (len(values) - 1) * (pct / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return values[int(k)]
    return values[f] * (c - k) + values[c] * (k - f)


def confidence_interval_95(values: List[float]) -> float:
    n = len(values)
    if n < 2:
        return 0.0
    t_table = {
        2: 12.706, 3: 4.303, 4: 3.182, 5: 2.776, 6: 2.571,
        7: 2.447, 8: 2.365, 9: 2.306, 10: 2.262, 15: 2.145,
        20: 2.093, 30: 2.045, 60: 2.000, 120: 1.980,
    }
    t_val = 1.96
    for threshold in sorted(t_table.keys()):
        if n <= threshold:
            t_val = t_table[threshold]
            break
    sem = statistics.stdev(values) / math.sqrt(n)
    return t_val * sem


def send_request(payload: dict, timeout: int) -> Tuple[float, bool, str]:
    start = time.perf_counter()
    try:
        resp = requests.post(API_URL, json=payload, timeout=timeout)
        ok = resp.status_code == 200
        status = str(resp.status_code)
    except requests.RequestException as exc:
        ok = False
        status = str(exc)
    latency_ms = (time.perf_counter() - start) * 1000
    return latency_ms, ok, status


def run_at_concurrency(
    payload: dict, requests_count: int, concurrency: int, timeout: int
) -> Tuple[List[float], int, float]:
    """Run requests_count requests at the given concurrency.
    Returns (latencies, error_count, wall_clock_total_ms).
    """
    latencies: List[float] = []
    errors = 0

    wall_start = time.perf_counter()
    with ThreadPoolExecutor(max_workers=concurrency) as executor:
        futures = [
            executor.submit(send_request, payload, timeout)
            for _ in range(requests_count)
        ]
        for future in as_completed(futures):
            latency_ms, ok, status = future.result()
            if ok:
                latencies.append(latency_ms)
            else:
                errors += 1
    total_wall_ms = (time.perf_counter() - wall_start) * 1000
    return latencies, errors, total_wall_ms


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Concurrency sweep: profile throughput and latency vs. concurrency"
    )
    parser.add_argument("--levels", default="1,2,4,8,16",
                        help="Comma-separated concurrency levels")
    parser.add_argument("--requests", type=int, default=20,
                        help="Total requests per level")
    parser.add_argument("--repeats", type=int, default=3,
                        help="Repeated trials per level")
    parser.add_argument("--max-new-tokens", type=int, default=120)
    parser.add_argument("--max-tool-steps", type=int, default=1)
    parser.add_argument("--timeout", type=int, default=600)
    parser.add_argument("--pipeline-mode", default="direct",
                        choices=["llm", "direct"])
    parser.add_argument("--fresh", action="store_true")
    args = parser.parse_args()

    levels = [int(x.strip()) for x in args.levels.split(",")]

    # Build payload
    if args.pipeline_mode == "direct":
        plan = [
            {"name": "query_database", "args": {"db_path": "workloads/single_step/mock_db_payload.db"}},
            {"name": "parse_json_payload", "args": {"file_path": "workloads/single_step/json_stress_payload.json"}},
            {"name": "evaluate_math_file", "args": {"file_path": "workloads/single_step/math_stress_payload.txt"}},
            {"name": "walk_directory", "args": {"dir_path": "workloads/single_step/mock_fs_payload"}},
        ]
        payload = {
            "prompt": "Direct pipeline run",
            "max_new_tokens": 10,
            "temperature": 0.0,
            "test_name": "ConcurrencySweep",
            "max_tool_steps": 4,
            "pipeline_mode": "direct",
            "tool_plan": plan,
            "tool_profile_mode": "direct",
        }
    else:
        prompt_path = ROOT_DIR / "workloads" / "multi_step" / "multi_step_prompt_plus_json.txt"
        prompt = prompt_path.read_text(encoding="utf-8") if prompt_path.exists() else "Say hello."
        payload = {
            "prompt": prompt,
            "max_new_tokens": args.max_new_tokens,
            "temperature": 0.0,
            "test_name": "ConcurrencySweep",
            "max_tool_steps": args.max_tool_steps,
            "tool_profile_mode": "direct",
        }

    # Initialize CSV
    if args.fresh or not SWEEP_CSV.exists():
        with open(SWEEP_CSV, "w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerow([
                "timestamp", "concurrency", "requests", "repeat",
                "success_count", "error_count",
                "mean_ms", "mean_ci95_ms", "median_ms",
                "p50_ms", "p95_ms", "p99_ms",
                "stdev_ms", "min_ms", "max_ms",
                "total_wall_ms", "throughput_rps",
            ])

    print(f"\n{'='*60}")
    print(f"Concurrency Sweep")
    print(f"Levels: {levels}")
    print(f"Requests per level: {args.requests}, Repeats: {args.repeats}")
    print(f"Pipeline mode: {args.pipeline_mode}")
    print(f"{'='*60}\n")

    summary_rows = []

    for level in levels:
        print(f"\n  Concurrency = {level}:")
        pooled_latencies: List[float] = []

        for rep in range(1, args.repeats + 1):
            latencies, errors, total_wall_ms = run_at_concurrency(
                payload, args.requests, level, args.timeout
            )
            success = len(latencies)
            pooled_latencies.extend(latencies)

            if latencies:
                mean = statistics.mean(latencies)
                median = statistics.median(latencies)
                ci95 = confidence_interval_95(latencies)
                p50 = percentile(latencies, 50)
                p95 = percentile(latencies, 95)
                p99 = percentile(latencies, 99)
                sd = statistics.pstdev(latencies) if len(latencies) > 1 else 0.0
                throughput = (success / total_wall_ms * 1000) if total_wall_ms > 0 else 0.0
            else:
                mean = median = ci95 = p50 = p95 = p99 = sd = throughput = 0.0

            ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            row = [
                ts, level, args.requests, rep,
                success, errors,
                round(mean, 2), round(ci95, 2), round(median, 2),
                round(p50, 2), round(p95, 2), round(p99, 2),
                round(sd, 2), round(min(latencies) if latencies else 0, 2),
                round(max(latencies) if latencies else 0, 2),
                round(total_wall_ms, 2), round(throughput, 4),
            ]
            with open(SWEEP_CSV, "a", newline="", encoding="utf-8") as f:
                csv.writer(f).writerow(row)

            print(f"    Run {rep}: mean={mean:.0f}ms p99={p99:.0f}ms "
                  f"throughput={throughput:.2f} rps err={errors}")

        # Pooled summary for this level
        if pooled_latencies:
            p_mean = statistics.mean(pooled_latencies)
            p_p99 = percentile(pooled_latencies, 99)
            print(f"    POOLED: mean={p_mean:.0f}ms p99={p_p99:.0f}ms (N={len(pooled_latencies)})")
            summary_rows.append((level, p_mean, p_p99, len(pooled_latencies)))

    print(f"\n{'='*60}")
    print("CONCURRENCY SWEEP SUMMARY")
    print(f"{'='*60}")
    print(f"{'Level':>6} {'Mean (ms)':>12} {'P99 (ms)':>12} {'N':>6}")
    print("-" * 40)
    for level, mean, p99, n in summary_rows:
        print(f"{level:>6} {mean:>12.0f} {p99:>12.0f} {n:>6}")
    print(f"\nResults saved to: {SWEEP_CSV}")


if __name__ == "__main__":
    main()
