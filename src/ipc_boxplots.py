"""
ipc_boxplots.py — IPC violin/box plots for per-run PMU data.

Generates box plots and violin plots of per-run IPC for all DB variants
(and other tools) to characterize PMU variance and support outlier detection.

Reads from:
    results/tool_benchmark_uprof.csv

Outputs:
    results/figures/fig_ipc_boxplots.png
    results/figures/fig_ipc_violins.png

Usage:
    python src/ipc_boxplots.py
"""

from pathlib import Path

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

UPROF_CSV = RESULTS_DIR / "tool_benchmark_uprof.csv"

CATEGORY_COLORS = {
    "compute": "#2E86C1",
    "mixed":   "#D4AC0D",
    "io":      "#27AE60",
    "memory":  "#E74C3C",
    "baseline": "#BDC3C7",
}


def load_uprof() -> pd.DataFrame:
    if not UPROF_CSV.exists():
        print(f"ERROR: {UPROF_CSV} not found. Run tool_benchmark.py first.")
        return pd.DataFrame()
    df = pd.read_csv(UPROF_CSV)
    df.columns = [c.strip() for c in df.columns]
    # Filter out error rows
    df["error"] = df["error"].fillna("")
    df = df[df["error"] == ""]
    df["ipc"] = pd.to_numeric(df["ipc"], errors="coerce")
    df = df.dropna(subset=["ipc"])
    return df


def plot_ipc_boxplots(df: pd.DataFrame) -> None:
    """Box plot of per-run IPC for all tools."""
    tools_order = [
        "Math Baseline", "Math AVX2", "Math Iterative",
        "JSON Baseline", "JSON AVX2",
        "IO Walker",
        "DB Baseline (LIKE)", "DB Scan",
        "DB Block4k", "DB Block16k", "DB Block64k",
        "DB Prefetch32", "DB Prefetch64", "DB Prefetch128", "DB Prefetch256",
    ]
    existing = [t for t in tools_order if t in df["tool_name"].values]
    if not existing:
        print("No tools with IPC data found.")
        return

    data = [df[df["tool_name"] == t]["ipc"].values for t in existing]
    cat_map = dict(zip(df["tool_name"], df["category"]))
    colors = [CATEGORY_COLORS.get(cat_map.get(t, ""), "#BDC3C7") for t in existing]

    fig, ax = plt.subplots(figsize=(14, 6))

    bp = ax.boxplot(data, labels=existing, patch_artist=True, vert=True,
                    medianprops=dict(color="black", linewidth=1.5),
                    whiskerprops=dict(linewidth=0.8),
                    capprops=dict(linewidth=0.8),
                    showfliers=True,
                    flierprops=dict(marker="x", markersize=5, markerfacecolor="red"))

    for patch, color in zip(bp["boxes"], colors):
        patch.set_facecolor(color)
        patch.set_alpha(0.7)

    # Add individual data points
    for i, (tool, d) in enumerate(zip(existing, data)):
        x = np.random.normal(i + 1, 0.04, size=len(d))
        ax.scatter(x, d, alpha=0.5, s=15, color="black", zorder=5)

    ax.set_ylabel("Instructions Per Cycle (IPC)", fontsize=10)
    ax.set_title("Per-Run IPC Distribution by Tool (AMDuProf PMU)", fontsize=13,
                 fontweight="bold")
    plt.xticks(rotation=35, ha="right", fontsize=8)
    ax.axhline(y=1.0, color="#999", linestyle="--", linewidth=0.8,
               label="IPC = 1.0")

    legend_elements = [
        mpatches.Patch(facecolor=CATEGORY_COLORS[cat], alpha=0.7, label=label)
        for cat, label in [
            ("compute", "Compute-bound"),
            ("mixed", "Mixed"),
            ("io", "I/O-bound"),
            ("memory", "Memory-bound"),
        ]
    ]
    ax.legend(handles=legend_elements, loc="upper right", fontsize=8)

    # Annotate per-tool stats
    for i, d in enumerate(data):
        if len(d) >= 2:
            import statistics
            mean_val = statistics.mean(d)
            stdev_val = statistics.stdev(d)
            cv = stdev_val / mean_val * 100 if mean_val > 0 else 0
            ax.annotate(f"CV={cv:.0f}%",
                        xy=(i + 1, max(d)),
                        xytext=(0, 8), textcoords="offset points",
                        ha="center", fontsize=6, color="#E74C3C",
                        fontweight="bold" if cv > 30 else "normal")

    fig.tight_layout()
    out_path = FIG_DIR / "fig_ipc_boxplots.png"
    fig.savefig(out_path, dpi=300)
    plt.close(fig)
    print(f"  [OK] {out_path}")


def plot_ipc_violins(df: pd.DataFrame) -> None:
    """Violin plot — shows distribution shape better than box plot for DB variants."""
    db_tools = [
        "DB Baseline (LIKE)", "DB Scan",
        "DB Block4k", "DB Block16k", "DB Block64k",
        "DB Prefetch32", "DB Prefetch64", "DB Prefetch128", "DB Prefetch256",
    ]
    existing = [t for t in db_tools if t in df["tool_name"].values]
    if not existing:
        return

    data = [df[df["tool_name"] == t]["ipc"].values for t in existing]
    # Need at least 2 points for violin
    filtered = [(t, d) for t, d in zip(existing, data) if len(d) >= 2]
    if not filtered:
        return
    existing, data = zip(*filtered)
    existing = list(existing)
    data = list(data)

    short_labels = [n.replace("DB ", "").replace("Baseline (LIKE)", "LIKE\nBaseline") for n in existing]

    fig, ax = plt.subplots(figsize=(12, 6))

    parts = ax.violinplot(data, positions=range(len(existing)),
                          showmeans=True, showmedians=True, showextrema=True)

    for i, pc in enumerate(parts["bodies"]):
        pc.set_facecolor("#E74C3C")
        pc.set_alpha(0.4)

    # Overlay individual points
    for i, d in enumerate(data):
        x = np.random.normal(i, 0.04, size=len(d))
        ax.scatter(x, d, alpha=0.7, s=20, color="#1B4F72", zorder=5)

    ax.set_xticks(range(len(existing)))
    ax.set_xticklabels(short_labels, fontsize=9)
    ax.set_ylabel("IPC", fontsize=11)
    ax.set_title("DB Variant IPC Distribution (Violin Plot, per-run AMDuProf)",
                 fontsize=13, fontweight="bold")
    ax.axhline(y=1.0, color="#999", linestyle="--", linewidth=0.8,
               label="IPC = 1.0")
    ax.legend(fontsize=8)
    ax.grid(True, alpha=0.3)

    fig.tight_layout()
    out_path = FIG_DIR / "fig_ipc_violins.png"
    fig.savefig(out_path, dpi=300)
    plt.close(fig)
    print(f"  [OK] {out_path}")


def main() -> None:
    print(f"\n{'='*60}")
    print("IPC Distribution Analysis")
    print(f"{'='*60}\n")

    df = load_uprof()
    if df.empty:
        return

    print(f"Loaded {len(df)} PMU samples across {df['tool_name'].nunique()} tools\n")

    plot_ipc_boxplots(df)
    plot_ipc_violins(df)

    print(f"\n{'='*60}")
    print("Done. Figures saved to results/figures/")
    print(f"{'='*60}\n")


if __name__ == "__main__":
    main()
