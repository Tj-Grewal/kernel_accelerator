"""
power_profile.py — Measure per-tool CPU power/energy using AMDuProf.

Uses AMDuProfPcm.exe power mode (or user-supplied args) to record package
power and energy while running each tool binary. If energy is not reported,
the script falls back to energy = avg_power_w * wall_time_s.

Usage:
	python src/power_profile.py
	python src/power_profile.py --runs 5
	python src/power_profile.py --power-args "--power -r -d 5"
"""

import argparse
import csv
import os
import re
import shlex
import subprocess
import time
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

ROOT_DIR = Path(__file__).resolve().parent.parent
RESULTS_DIR = ROOT_DIR / "results"
TOOLS_DIR = ROOT_DIR / "tools"
WORKLOADS_DIR = ROOT_DIR / "workloads" / "single_step"
RESULTS_DIR.mkdir(parents=True, exist_ok=True)

UPROF_PCM_PATH = Path("C:/Program Files/AMD/AMDuProf/bin/AMDuProfPcm.exe")
POWER_CSV = RESULTS_DIR / "power_profile.csv"

DEFAULT_POWER_ARGS = ["--power"]

POWER_HEADERS = [
	"timestamp", "tool_name", "category", "run_id",
	"wall_ms", "package_power_w", "package_energy_j", "energy_uj", "error",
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
		"name": "JSON Baseline",
		"binary": "json_parser/json_parse_baseline.exe",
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
		"name": "DB Scan",
		"binary": "db_retrieval/db_lookup_scan_baseline.exe",
		"workload": "mock_db_payload.db",
		"category": "memory",
	},
]


def resolve_binary(rel: str) -> str:
	return str((TOOLS_DIR / rel).resolve())


def resolve_workload(name: str) -> str:
	return str((WORKLOADS_DIR / name).resolve())


def extract_metric(output: str, name: str) -> Optional[float]:
	# Match "Name,Value" or "Name: Value"
	pattern_csv = rf"^{re.escape(name)},\s*([0-9.]+)"
	match = re.search(pattern_csv, output, re.MULTILINE)
	if match:
		return float(match.group(1))
	pattern_colon = rf"^{re.escape(name)}\s*:\s*([0-9.]+)"
	match = re.search(pattern_colon, output, re.MULTILINE)
	if match:
		return float(match.group(1))
	return None


def parse_power_metrics(output: str) -> Tuple[Optional[float], Optional[float]]:
	power_names = [
		"Package Power", "CPU Package Power", "Socket Power", "Package Power (W)",
	]
	energy_names = [
		"Package Energy", "CPU Package Energy", "Energy (J)", "Package Energy (J)",
	]

	package_power = None
	for name in power_names:
		package_power = extract_metric(output, name)
		if package_power is not None:
			break

	package_energy = None
	for name in energy_names:
		package_energy = extract_metric(output, name)
		if package_energy is not None:
			break

	return package_power, package_energy


def run_with_power(binary: str, workload: str, power_args: List[str]) -> Tuple[float, Dict[str, float], Optional[str]]:
	cmd = [str(UPROF_PCM_PATH)] + power_args + ["--", binary, workload]
	t0 = time.perf_counter()
	try:
		result = subprocess.run(
			cmd,
			capture_output=True,
			text=True,
			check=False,
			timeout=300,
		)
	except subprocess.TimeoutExpired:
		return 0.0, {}, "power profiling timeout"

	wall_ms = (time.perf_counter() - t0) * 1000
	combined = (result.stdout or "") + "\n" + (result.stderr or "")
	package_power, package_energy = parse_power_metrics(combined)

	metrics = {}
	if package_power is not None:
		metrics["package_power_w"] = package_power
	if package_energy is not None:
		metrics["package_energy_j"] = package_energy

	if package_energy is None and package_power is not None:
		metrics["package_energy_j"] = package_power * (wall_ms / 1000.0)

	if "package_energy_j" in metrics:
		metrics["energy_uj"] = metrics["package_energy_j"] * 1_000_000.0

	error = None
	if not metrics:
		error = "no power metrics parsed"

	return wall_ms, metrics, error


def init_csv(path: Path, headers: List[str], fresh: bool) -> None:
	if fresh or not path.exists():
		with open(path, "w", newline="", encoding="utf-8") as f:
			csv.writer(f).writerow(headers)


def main() -> None:
	parser = argparse.ArgumentParser(description="Per-tool power/energy profiling")
	parser.add_argument("--runs", type=int, default=5, help="Power runs per tool")
	parser.add_argument("--warmup", type=int, default=1, help="Warmup runs (not logged)")
	parser.add_argument("--fresh", action="store_true", help="Overwrite output CSV")
	parser.add_argument("--power-args", type=str, default="",
						help="Override AMDuProf power args (e.g., '--power -r -d 5')")
	args = parser.parse_args()

	if not UPROF_PCM_PATH.exists():
		print(f"[ERROR] AMDuProf not found at {UPROF_PCM_PATH}")
		return

	power_args = DEFAULT_POWER_ARGS
	if args.power_args.strip():
		power_args = shlex.split(args.power_args)

	init_csv(POWER_CSV, POWER_HEADERS, args.fresh)

	print(f"\n{'='*60}")
	print("Power Profiling (AMDuProf)")
	print(f"Args: {' '.join(power_args)}")
	print(f"{'='*60}\n")

	for cfg in TOOL_CONFIGS:
		binary = resolve_binary(cfg["binary"])
		workload = resolve_workload(cfg["workload"])
		name = cfg["name"]
		cat = cfg["category"]

		if not os.path.exists(binary):
			print(f"  [SKIP] {name}: binary not found")
			continue

		print(f"  {name}:", end=" ", flush=True)

		for _ in range(max(0, args.warmup)):
			run_with_power(binary, workload, power_args)

		for run_id in range(1, args.runs + 1):
			wall_ms, metrics, error = run_with_power(binary, workload, power_args)
			ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
			log_row = [
				ts, name, cat, run_id,
				round(wall_ms, 3),
				round(metrics.get("package_power_w", 0.0), 4),
				round(metrics.get("package_energy_j", 0.0), 6),
				round(metrics.get("energy_uj", 0.0), 2),
				error or "",
			]
			with open(POWER_CSV, "a", newline="", encoding="utf-8") as f:
				csv.writer(f).writerow(log_row)

			print("E" if error else ".", end="", flush=True)

		print("")

	print(f"\nResults saved to: {POWER_CSV}")


if __name__ == "__main__":
	main()
