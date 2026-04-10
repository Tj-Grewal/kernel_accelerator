"""
roofline_analysis.py — Roofline model and bottleneck classification.

Computes operational intensity (instructions / LLC-miss) for each tool
kernel and plots on a roofline chart.  This classifies each tool as
compute-bound, memory-bound, or latency-bound and provides a formal
bottleneck taxonomy.

Reads from:
    results/tool_benchmark_summary.csv (for PMU data)

Outputs:
    results/figures/fig_roofline_model.png
    results/roofline_classification.csv

Usage:
    python src/roofline_analysis.py
"""

import csv
import math
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
import numpy as np
import pandas as pd

ROOT_DIR = Path(__file__).resolve().parent.parent
RESULTS_DIR = ROOT_DIR / "results"
FIG_DIR = RESULTS_DIR / "figures"
FIG_DIR.mkdir(parents=True, exist_ok=True)

SUMMARY_CSV = RESULTS_DIR / "tool_benchmark_summary.csv"
ROOFLINE_CSV = RESULTS_DIR / "roofline_classification.csv"

# Hardware parameters for AMD Zen 3 (Ryzen 5000 series)
# Adjust these for your specific hardware.
PEAK_IPC = 4.0              # Theoretical max IPC (4-wide issue)
PEAK_THROUGHPUT_GIPS = 4.0   # Peak throughput in giga-instructions/sec (@ ~4GHz * 4 IPC_max)
# Memory bandwidth: L3 bandwidth ~ 200 GB/s;  but LLC miss → DRAM ~ 40 GB/s
# We use "instructions per LLC miss" as operational intensity.
# The "ridge point" is where compute ceiling meets memory ceiling.
DRAM_BW_GBPS = 40.0         # Approximate DRAM bandwidth (GB/s)
LLC_LINE_SIZE = 64           # Cache line size in bytes
# Ridge point: PEAK_THROUGHPUT / (DRAM_BW / LLC_LINE_SIZE)
#            = 4G / (40G / 64) = 4G / 0.625G = 6.4 insts/miss
RIDGE_POINT = PEAK_IPC * 1e9 / (DRAM_BW_GBPS * 1e9 / LLC_LINE_SIZE)


CATEGORY_COLORS = {
    "compute": "#2E86C1",
    "mixed":   "#D4AC0D",
    "io":      "#27AE60",
    "memory":  "#E74C3C",
    "baseline": "#BDC3C7",
}

MARKER_MAP = {
    "compute": "o",
    "mixed": "s",
    "io": "D",
    "memory": "^",
}


def classify_bottleneck(
    instructions: float, l3_misses: float, ipc: float
) -> Tuple[str, float]:
    """
    Classify a kernel's bottleneck based on operational intensity.

    Returns (classification, operational_intensity)
    where classification is one of:
        "compute-bound"  — high OI, IPC near peak
        "memory-bound"   — low OI, limited by memory bandwidth
        "latency-bound"  — low OI AND low IPC (stalls dominate)
    """
    if l3_misses <= 0 or instructions <= 0:
        return "unclassified", 0.0

    # Operational intensity = instructions per LLC miss
    oi = instructions / l3_misses

    if oi > RIDGE_POINT:
        # Above the ridge point → compute ceiling limits
        if ipc > PEAK_IPC * 0.5:
            return "compute-bound", oi
        else:
            return "compute-limited (stalled)", oi
    else:
        # Below the ridge point → memory ceiling limits
        if ipc < 0.5:
            return "latency-bound", oi
        else:
            return "memory-bound", oi


def load_summary_data() -> pd.DataFrame:
    if not SUMMARY_CSV.exists():
        print(f"ERROR: {SUMMARY_CSV} not found. Run tool_benchmark.py first.")
        return pd.DataFrame()

    df = pd.read_csv(SUMMARY_CSV)
    df.columns = [c.strip() for c in df.columns]
    return df


def compute_roofline(df: pd.DataFrame) -> pd.DataFrame:
    """Add operational intensity and classification columns."""
    # Use noop-adjusted columns if available, else raw
    if "uprof_instructions_noop_adj" in df.columns:
        ins_col = "uprof_instructions_noop_adj"
        l3_col = "uprof_l3_misses_noop_adj"
        ipc_col = "uprof_ipc_noop_adj"
    else:
        ins_col = "uprof_instructions_mean"
        l3_col = "uprof_l3_misses_mean"
        ipc_col = "uprof_ipc_mean"

    ois = []
    classifications = []
    for _, row in df.iterrows():
        instructions = float(row.get(ins_col, 0))
        l3_misses = float(row.get(l3_col, 0))
        ipc = float(row.get(ipc_col, 0))
        cls, oi = classify_bottleneck(instructions, l3_misses, ipc)
        ois.append(oi)
        classifications.append(cls)

    df = df.copy()
    df["operational_intensity"] = ois
    df["bottleneck_class"] = classifications
    return df


def plot_roofline(df: pd.DataFrame) -> None:
    """Generate the roofline model figure."""
    # Filter to tools with valid PMU data
    plot_df = df[(df["operational_intensity"] > 0) & (df["n_uprof"] > 0)].copy()
    if plot_df.empty:
        print("No PMU data available for roofline plot.")
        return

    fig, ax = plt.subplots(figsize=(12, 7))

    # Use noop-adjusted IPC if available
    if "uprof_ipc_noop_adj" in plot_df.columns:
        ipc_col = "uprof_ipc_noop_adj"
    else:
        ipc_col = "uprof_ipc_mean"

    # Draw roofline ceilings
    oi_range = np.logspace(-1, 3, 500)

    # Memory bandwidth ceiling: IPC = OI * (bandwidth / clock)
    # In our units: IPC_achievable = OI * (DRAM_BW / (clock * LLC_LINE_SIZE))
    # Simplified: memory ceiling slope passes through (ridge_point, PEAK_IPC)
    slope = PEAK_IPC / RIDGE_POINT
    mem_ceiling = np.minimum(oi_range * slope, PEAK_IPC)

    ax.plot(oi_range, mem_ceiling, color="#E74C3C", linewidth=2.5,
            label=f"Roofline (peak IPC={PEAK_IPC}, DRAM BW≈{DRAM_BW_GBPS:.0f} GB/s)")

    # Ridge point marker
    ax.axvline(x=RIDGE_POINT, color="#999", linestyle=":", linewidth=1,
               label=f"Ridge point (OI={RIDGE_POINT:.1f})")

    # Plot each tool
    for _, row in plot_df.iterrows():
        oi = row["operational_intensity"]
        ipc = float(row.get(ipc_col, row.get("uprof_ipc_mean", 0)))
        cat = row["category"]
        name = row["tool_name"]

        color = CATEGORY_COLORS.get(cat, "#BDC3C7")
        marker = MARKER_MAP.get(cat, "o")

        ax.scatter(oi, ipc, c=color, marker=marker, s=120, zorder=5,
                   edgecolors="black", linewidths=0.5)
        ax.annotate(
            name.replace("DB ", "").replace("Math ", "M:").replace("JSON ", "J:"),
            xy=(oi, ipc), xytext=(8, 5), textcoords="offset points",
            fontsize=7, color="#333", ha="left",
        )

    ax.set_xscale("log")
    ax.set_xlabel("Operational Intensity (Instructions / LLC Miss)", fontsize=11)
    ax.set_ylabel("Instructions Per Cycle (IPC)", fontsize=11)
    ax.set_title("Roofline Model — Tool Kernel Bottleneck Classification",
                 fontsize=13, fontweight="bold")

    # Category legend
    legend_elements = [
        mpatches.Patch(facecolor=CATEGORY_COLORS[cat], label=label)
        for cat, label in [
            ("compute", "Compute-bound"),
            ("mixed", "Mixed (branch+mem)"),
            ("io", "I/O-bound"),
            ("memory", "Memory-bound"),
        ]
    ]
    ax.legend(handles=legend_elements + [ax.get_lines()[0], ax.get_lines()[1]],
              loc="upper left", fontsize=8)

    ax.set_ylim(0, PEAK_IPC * 1.3)
    ax.grid(True, alpha=0.3, which="both")

    fig.tight_layout()
    out_path = FIG_DIR / "fig_roofline_model.png"
    fig.savefig(out_path, dpi=300)
    plt.close(fig)
    print(f"  [OK] {out_path}")


def write_classification(df: pd.DataFrame) -> None:
    """Write bottleneck classification table to CSV."""
    cols = ["tool_name", "category", "operational_intensity", "bottleneck_class"]
    if "uprof_ipc_noop_adj" in df.columns:
        cols.extend(["uprof_ipc_noop_adj", "uprof_instructions_noop_adj",
                      "uprof_l3_misses_noop_adj"])
    else:
        cols.extend(["uprof_ipc_mean", "uprof_instructions_mean",
                      "uprof_l3_misses_mean"])

    out_df = df[df["n_uprof"] > 0][cols].copy()
    out_df.to_csv(ROOFLINE_CSV, index=False)
    print(f"  [OK] {ROOFLINE_CSV}")


def main() -> None:
    print(f"\n{'='*60}")
    print("Roofline Analysis & Bottleneck Classification")
    print(f"{'='*60}\n")

    df = load_summary_data()
    if df.empty:
        return

    df = compute_roofline(df)

    print("Bottleneck Classification:")
    print(f"{'Tool':<25} {'OI':>8} {'IPC':>6} {'Class':<25}")
    print("-" * 70)
    for _, row in df.iterrows():
        if row.get("n_uprof", 0) > 0:
            ipc_col = "uprof_ipc_noop_adj" if "uprof_ipc_noop_adj" in df.columns else "uprof_ipc_mean"
            ipc = float(row.get(ipc_col, 0))
            print(f"{row['tool_name']:<25} {row['operational_intensity']:>8.1f} "
                  f"{ipc:>6.3f} {row['bottleneck_class']:<25}")

    print(f"\nRidge point: {RIDGE_POINT:.1f} (instructions/LLC-miss)")
    print(f"Peak IPC: {PEAK_IPC}")

    plot_roofline(df)
    write_classification(df)

    print(f"\n{'='*60}")
    print("Roofline analysis complete.")
    print(f"{'='*60}\n")


if __name__ == "__main__":
    main()
