import argparse
import csv
import json
import math
import re
import statistics
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import requests

API_URL = "http://localhost:2000/generate"
RESULTS_DIR = Path(__file__).resolve().parent.parent / "results"
SUMMARY_CSV = RESULTS_DIR / "scaling_summary.csv"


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


def parse_tool_variants(raw: Optional[str]) -> Optional[Dict[str, str]]:
    if not raw:
        return None

    raw = raw.strip()

    # Convenience format for shell robustness: key=value,key2=value2
    if "=" in raw and "{" not in raw:
        pairs = [p.strip() for p in raw.split(",") if p.strip()]
        parsed_pairs: Dict[str, str] = {}
        for pair in pairs:
            if "=" not in pair:
                raise ValueError(f"Invalid tool_variants pair: {pair}")
            k, v = pair.split("=", 1)
            parsed_pairs[k.strip()] = v.strip()
        return parsed_pairs

    candidates = [raw, raw.strip("'\"")]
    # Handle bare-map style occasionally produced by shell quoting: {k:v}
    if raw.startswith("{") and raw.endswith("}") and '"' not in raw:
        normalized = re.sub(r"([A-Za-z_][A-Za-z0-9_]*)\s*:", r'"\1":', raw)
        normalized = re.sub(r":\s*([A-Za-z_][A-Za-z0-9_]*)\s*([,}])", r':"\1"\2', normalized)
        candidates.append(normalized)

    last_error: Optional[Exception] = None
    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
            if not isinstance(parsed, dict):
                raise ValueError("tool_variants must be a JSON object")
            return {str(k): str(v) for k, v in parsed.items()}
        except Exception as exc:
            last_error = exc

    raise ValueError(f"Invalid tool_variants JSON: {last_error}")


def send_request(payload: Dict[str, object], timeout: int) -> Tuple[float, bool, str]:
    start = time.perf_counter()
    try:
        response = requests.post(API_URL, json=payload, timeout=timeout)
        ok = response.status_code == 200
        status = str(response.status_code)
    except requests.RequestException as exc:
        ok = False
        status = str(exc)
    latency_ms = (time.perf_counter() - start) * 1000
    return latency_ms, ok, status


def run_batch(payload: Dict[str, object], timeout: int, requests_count: int, concurrency: int) -> Tuple[List[float], List[str]]:
    latencies: List[float] = []
    errors: List[str] = []

    with ThreadPoolExecutor(max_workers=concurrency) as executor:
        futures = [executor.submit(send_request, payload, timeout) for _ in range(requests_count)]
        for future in as_completed(futures):
            latency_ms, ok, status = future.result()
            if ok:
                latencies.append(latency_ms)
            else:
                errors.append(status)

    return latencies, errors


def main() -> None:
    parser = argparse.ArgumentParser(description="Run scaling benchmarks against the /generate endpoint.")
    parser.add_argument("--prompt", default="", help="Prompt text (ignored if --prompt-file is set)")
    parser.add_argument("--prompt-file", default="", help="Path to a prompt file")
    parser.add_argument("--test-name", default="Scaling Benchmark", help="Label for this run")
    parser.add_argument("--requests", type=int, default=20, help="Total requests to send")
    parser.add_argument("--concurrency", type=int, default=4, help="Concurrent workers")
    parser.add_argument("--repeats", type=int, default=1, help="Number of repeated trials")
    parser.add_argument("--max-new-tokens", type=int, default=120)
    parser.add_argument("--max-tool-steps", type=int, default=1)
    parser.add_argument("--timeout", type=int, default=600, help="Per-request timeout seconds")
    parser.add_argument("--tool-variants", default="", help="JSON map, e.g. '{\"query_database\": \"prefetch\"}'")
    parser.add_argument("--tool-profile-mode", default="direct", choices=["direct", "uprof"], help="Tool profiling mode")

    args = parser.parse_args()

    prompt = args.prompt
    if args.prompt_file:
        prompt = Path(args.prompt_file).read_text(encoding="utf-8")
    if not prompt:
        prompt = "Say hello."

    tool_variants = parse_tool_variants(args.tool_variants)

    payload = {
        "prompt": prompt,
        "max_new_tokens": args.max_new_tokens,
        "temperature": 0.0,
        "test_name": args.test_name,
        "max_tool_steps": args.max_tool_steps,
        "tool_profile_mode": args.tool_profile_mode,
    }
    if tool_variants:
        payload["tool_variants"] = tool_variants

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)

    pooled_latencies: List[float] = []
    pooled_errors: List[str] = []
    rows_to_log: List[List[object]] = []

    for repeat_id in range(1, max(1, args.repeats) + 1):
        run_name = args.test_name
        if args.repeats > 1:
            run_name = f"{args.test_name} [run {repeat_id}]"

        latencies, errors = run_batch(payload, args.timeout, args.requests, args.concurrency)
        pooled_latencies.extend(latencies)
        pooled_errors.extend(errors)

        success_count = len(latencies)
        error_count = len(errors)
        p50 = percentile(latencies, 50)
        p95 = percentile(latencies, 95)
        p99 = percentile(latencies, 99)
        mean_ms = statistics.mean(latencies) if latencies else 0.0
        stdev_ms = statistics.pstdev(latencies) if len(latencies) > 1 else 0.0

        timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
        row = [
            timestamp,
            run_name,
            args.requests,
            args.concurrency,
            args.max_tool_steps,
            success_count,
            error_count,
            round(p50, 2),
            round(p95, 2),
            round(p99, 2),
            round(mean_ms, 2),
            round(stdev_ms, 2),
        ]
        rows_to_log.append(row)

    # Add a pooled aggregate row using the original test name.
    if args.repeats > 1:
        success_count = len(pooled_latencies)
        error_count = len(pooled_errors)
        p50 = percentile(pooled_latencies, 50)
        p95 = percentile(pooled_latencies, 95)
        p99 = percentile(pooled_latencies, 99)
        mean_ms = statistics.mean(pooled_latencies) if pooled_latencies else 0.0
        stdev_ms = statistics.pstdev(pooled_latencies) if len(pooled_latencies) > 1 else 0.0

        timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
        rows_to_log.append([
            timestamp,
            args.test_name,
            args.requests * args.repeats,
            args.concurrency,
            args.max_tool_steps,
            success_count,
            error_count,
            round(p50, 2),
            round(p95, 2),
            round(p99, 2),
            round(mean_ms, 2),
            round(stdev_ms, 2),
        ])
    else:
        # Keep the single-run metrics for console output compatibility.
        success_count = len(pooled_latencies)
        error_count = len(pooled_errors)
        p50 = percentile(pooled_latencies, 50)
        p95 = percentile(pooled_latencies, 95)
        p99 = percentile(pooled_latencies, 99)
        mean_ms = statistics.mean(pooled_latencies) if pooled_latencies else 0.0
        stdev_ms = statistics.pstdev(pooled_latencies) if len(pooled_latencies) > 1 else 0.0

    if not SUMMARY_CSV.exists():
        with open(SUMMARY_CSV, mode="w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(
                [
                    "timestamp",
                    "test_name",
                    "requests",
                    "concurrency",
                    "max_tool_steps",
                    "success_count",
                    "error_count",
                    "p50_ms",
                    "p95_ms",
                    "p99_ms",
                    "mean_ms",
                    "stdev_ms",
                ]
            )

    with open(SUMMARY_CSV, mode="a", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        for row in rows_to_log:
            writer.writerow(row)

    print("Scaling summary")
    print(f"  success: {success_count}/{args.requests}")
    print(f"  p50: {p50:.2f} ms, p95: {p95:.2f} ms, p99: {p99:.2f} ms")
    print(f"  mean: {mean_ms:.2f} ms, stdev: {stdev_ms:.2f} ms")
    print(f"  output: {SUMMARY_CSV}")

    if error_count:
        print("Errors observed (first 3):")
        for err in pooled_errors[:3]:
            print(f"  - {err}")


if __name__ == "__main__":
    main()
