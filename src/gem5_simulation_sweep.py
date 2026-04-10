"""
gem5_simulation_sweep.py — Run tool binaries on gem5 CPU models.

Simulates tool binaries on different CPU configurations (in-order, O3, wide-issue)
using gem5 SE mode to show how bottleneck profiles shift across microarchitectures.

Prerequisites:
    - gem5 built in the standard location (pass via --gem5-dir)
    - Cross-compiled tool binaries for the gem5 ISA (x86 or ARM)
      If running x86 SE mode on an x86 host, the existing binaries work directly.

Usage:
    python src/gem5_simulation_sweep.py --gem5-dir /path/to/gem5
    python src/gem5_simulation_sweep.py --gem5-dir /path/to/gem5 --isa x86 --models inorder,o3
"""

import argparse
import csv
import json
import os
import re
import subprocess
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT_DIR = Path(__file__).resolve().parent.parent
RESULTS_DIR = ROOT_DIR / "results"
RESULTS_DIR.mkdir(parents=True, exist_ok=True)
GEM5_CSV = RESULTS_DIR / "gem5_simulation_sweep.csv"

# Tool binaries to simulate (these are the key representative ones)
TOOL_BINARIES = [
    {
        "name": "Math Baseline",
        "binary": "tools/calculator/eval_baseline.exe",
        "workload": "workloads/single_step/math_stress_payload.txt",
        "category": "compute",
    },
    {
        "name": "Math Iterative",
        "binary": "tools/calculator/eval_iterative.exe",
        "workload": "workloads/single_step/math_stress_payload.txt",
        "category": "compute",
    },
    {
        "name": "JSON Baseline",
        "binary": "tools/json_parser/json_parse_baseline.exe",
        "workload": "workloads/single_step/json_stress_payload.json",
        "category": "mixed",
    },
    {
        "name": "IO Walker",
        "binary": "tools/io_walker/io_walker_baseline.exe",
        "workload": "workloads/single_step/mock_fs_payload",
        "category": "io",
    },
]

# gem5 CPU model configurations
CPU_MODELS = {
    "inorder": {
        "description": "TimingSimpleCPU (in-order, single-issue)",
        "cpu_type": "TimingSimpleCPU",
        "extra_args": [],
    },
    "o3": {
        "description": "O3CPU (out-of-order, 4-wide)",
        "cpu_type": "O3CPU",
        "extra_args": [
            "--caches",
            "--l2cache",
            "--l1d_size=32kB",
            "--l1i_size=32kB",
            "--l2_size=256kB",
        ],
    },
    "o3_wide": {
        "description": "O3CPU (out-of-order, 8-wide issue)",
        "cpu_type": "O3CPU",
        "extra_args": [
            "--caches",
            "--l2cache",
            "--l1d_size=64kB",
            "--l1i_size=64kB",
            "--l2_size=1MB",
            "--param=system.cpu.fetchWidth=8",
            "--param=system.cpu.decodeWidth=8",
            "--param=system.cpu.issueWidth=8",
            "--param=system.cpu.commitWidth=8",
            "--param=system.cpu.dispatchWidth=8",
        ],
    },
}


def parse_gem5_stats(stats_path: str) -> Dict[str, float]:
    """Parse gem5 stats.txt file and extract key metrics."""
    metrics: Dict[str, float] = {}
    if not os.path.exists(stats_path):
        return metrics

    with open(stats_path, "r") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or line.startswith("---"):
                continue

            # gem5 stats format: statName    value    # comment
            parts = line.split()
            if len(parts) >= 2:
                name = parts[0]
                try:
                    value = float(parts[1])
                except ValueError:
                    continue

                # Extract key microarchitectural metrics
                if name == "simTicks":
                    metrics["sim_ticks"] = value
                elif name == "simSeconds":
                    metrics["sim_seconds"] = value
                elif name == "simInsts" or name == "system.cpu.committedInsts":
                    metrics["committed_insts"] = value
                elif name == "system.cpu.numCycles":
                    metrics["cycles"] = value
                elif "ipc" in name.lower() and "total" in name.lower():
                    metrics["ipc"] = value
                elif name == "system.cpu.ipc":
                    metrics["ipc"] = value
                elif name == "system.cpu.branchPred.condIncorrect":
                    metrics["branch_misses"] = value
                elif name == "system.cpu.branchPred.condPredicted":
                    metrics["branches_predicted"] = value
                elif name == "system.l2.overallMisses::total":
                    metrics["l2_misses"] = value
                elif name == "system.cpu.dcache.overallMisses::total":
                    metrics["l1d_misses"] = value
                elif name == "system.cpu.icache.overallMisses::total":
                    metrics["l1i_misses"] = value

    # Compute IPC if not directly available
    if "ipc" not in metrics and "committed_insts" in metrics and "cycles" in metrics:
        if metrics["cycles"] > 0:
            metrics["ipc"] = metrics["committed_insts"] / metrics["cycles"]

    return metrics


def run_gem5_simulation(
    gem5_binary: str,
    se_script: str,
    cpu_type: str,
    extra_args: List[str],
    tool_binary: str,
    tool_workload: str,
    output_dir: str,
    max_insts: int = 50_000_000,
) -> Tuple[Dict[str, float], Optional[str]]:
    """Run a single gem5 SE-mode simulation."""

    os.makedirs(output_dir, exist_ok=True)

    cmd = [
        gem5_binary,
        f"--outdir={output_dir}",
        se_script,
        f"--cpu-type={cpu_type}",
        f"--cmd={tool_binary}",
        f"--options={tool_workload}",
        f"--maxinsts={max_insts}",
        "--mem-size=2GB",
    ] + extra_args

    print(f"    Running: {' '.join(cmd[:6])}...", end=" ", flush=True)

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=600,  # 10 minute timeout per simulation
            cwd=os.path.dirname(gem5_binary),
        )
    except subprocess.TimeoutExpired:
        print("TIMEOUT")
        return {}, "simulation timeout"
    except FileNotFoundError:
        return {}, f"gem5 binary not found: {gem5_binary}"

    if result.returncode != 0:
        error_msg = (result.stderr or "unknown error").strip()[:300]
        print(f"ERROR: {error_msg[:80]}")
        return {}, error_msg

    stats_path = os.path.join(output_dir, "stats.txt")
    metrics = parse_gem5_stats(stats_path)

    if metrics:
        ipc = metrics.get("ipc", 0)
        print(f"OK (IPC={ipc:.3f})")
    else:
        print("OK (no stats parsed)")

    return metrics, None


def main() -> None:
    parser = argparse.ArgumentParser(
        description="gem5 simulation sweep for tool binaries"
    )
    parser.add_argument("--gem5-dir", required=True,
                        help="Path to gem5 build directory (e.g., /path/to/gem5)")
    parser.add_argument("--isa", default="X86", choices=["X86", "ARM", "RISCV"],
                        help="ISA for gem5 build")
    parser.add_argument("--models", default="inorder,o3,o3_wide",
                        help="Comma-separated CPU models to simulate")
    parser.add_argument("--max-insts", type=int, default=50_000_000,
                        help="Maximum instructions to simulate per run")
    parser.add_argument("--fresh", action="store_true",
                        help="Overwrite previous results CSV")
    args = parser.parse_args()

    gem5_dir = Path(args.gem5_dir)
    gem5_binary = gem5_dir / "build" / args.isa / f"gem5.opt"
    se_script = gem5_dir / "configs" / "example" / "se.py"

    if not gem5_binary.exists():
        # Try alternative path
        gem5_binary = gem5_dir / "build" / args.isa / f"gem5.fast"
    if not gem5_binary.exists():
        print(f"ERROR: gem5 binary not found at {gem5_binary}")
        print(f"Build gem5 first: cd {gem5_dir} && scons build/{args.isa}/gem5.opt -j$(nproc)")
        return

    if not se_script.exists():
        print(f"ERROR: SE script not found at {se_script}")
        return

    models_to_run = [m.strip() for m in args.models.split(",")]
    for m in models_to_run:
        if m not in CPU_MODELS:
            print(f"ERROR: Unknown CPU model '{m}'. Available: {list(CPU_MODELS.keys())}")
            return

    # Initialize CSV
    if args.fresh or not GEM5_CSV.exists():
        with open(GEM5_CSV, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow([
                "timestamp", "tool_name", "category", "cpu_model",
                "cpu_description", "sim_seconds", "committed_insts",
                "cycles", "ipc", "branch_misses", "l1d_misses",
                "l1i_misses", "l2_misses", "error",
            ])

    sim_output_base = ROOT_DIR / "results" / "gem5_outputs"

    print(f"\n{'='*60}")
    print(f"gem5 Simulation Sweep")
    print(f"ISA: {args.isa}, Models: {models_to_run}")
    print(f"Max instructions: {args.max_insts:,}")
    print(f"{'='*60}\n")

    for tool_cfg in TOOL_BINARIES:
        tool_name = tool_cfg["name"]
        tool_binary = str((ROOT_DIR / tool_cfg["binary"]).resolve())
        tool_workload = str((ROOT_DIR / tool_cfg["workload"]).resolve())
        category = tool_cfg["category"]

        if not os.path.exists(tool_binary):
            print(f"  [SKIP] {tool_name}: binary not found")
            continue

        print(f"\n  {tool_name}:")

        for model_name in models_to_run:
            model_cfg = CPU_MODELS[model_name]
            output_dir = str(sim_output_base / f"{tool_name.replace(' ', '_')}_{model_name}")

            metrics, error = run_gem5_simulation(
                gem5_binary=str(gem5_binary),
                se_script=str(se_script),
                cpu_type=model_cfg["cpu_type"],
                extra_args=model_cfg["extra_args"],
                tool_binary=tool_binary,
                tool_workload=tool_workload,
                output_dir=output_dir,
                max_insts=args.max_insts,
            )

            ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            row = [
                ts, tool_name, category, model_name,
                model_cfg["description"],
                metrics.get("sim_seconds", 0),
                int(metrics.get("committed_insts", 0)),
                int(metrics.get("cycles", 0)),
                round(metrics.get("ipc", 0), 4),
                int(metrics.get("branch_misses", 0)),
                int(metrics.get("l1d_misses", 0)),
                int(metrics.get("l1i_misses", 0)),
                int(metrics.get("l2_misses", 0)),
                error or "",
            ]

            with open(GEM5_CSV, "a", newline="", encoding="utf-8") as f:
                csv.writer(f).writerow(row)

    print(f"\n{'='*60}")
    print(f"gem5 results saved to: {GEM5_CSV}")
    print(f"Per-simulation outputs in: {sim_output_base}")
    print(f"{'='*60}\n")


if __name__ == "__main__":
    main()
