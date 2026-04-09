"""
Professional-quality report figures for the Beyond-the-GPU project.

Reads from:
  results/tool_benchmark_summary.csv   (primary: new multi-run data)
  results/tool_benchmark_direct.csv    (individual runs for box plots)
  results/tool_benchmark_uprof.csv     (individual AMDuProf runs)
  results/cpu_profiling_multistep.csv  (pipeline data)
  results/cpu_profiling_pipeline.csv   (direct pipeline data)
  results/scaling_summary.csv          (scaling data)

Saves all figures to results/figures/
"""

import json
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker as ticker
import numpy as np
import pandas as pd
from typing import Optional

ROOT = Path(__file__).resolve().parent.parent
RESULTS_DIR = ROOT / "results"
FIG_DIR = RESULTS_DIR / "figures"

# Professional color palette (accessible, high-contrast)
COLORS = {
    "primary":      "#1B4F72",
    "secondary":    "#2E86C1",
    "accent1":      "#D4AC0D",
    "accent2":      "#E74C3C",
    "accent3":      "#27AE60",
    "accent4":      "#8E44AD",
    "light_gray":   "#BDC3C7",
    "dark_gray":    "#2C3E50",
    "compute":      "#2E86C1",
    "mixed":        "#D4AC0D",
    "io":           "#27AE60",
    "memory":       "#E74C3C",
}

CATEGORY_COLORS = {
    "compute": COLORS["compute"],
    "mixed":   COLORS["mixed"],
    "io":      COLORS["io"],
    "memory":  COLORS["memory"],
}

CATEGORY_LABELS = {
    "compute": "Compute-bound",
    "mixed":   "Mixed (branch+mem)",
    "io":      "I/O-bound",
    "memory":  "Memory-bound",
}


def setup_style():
    plt.rcParams.update({
        "figure.dpi": 150,
        "savefig.dpi": 300,
        "savefig.bbox": "tight",
        "font.family": "sans-serif",
        "font.sans-serif": ["DejaVu Sans", "Arial", "Helvetica"],
        "font.size": 10,
        "axes.titlesize": 12,
        "axes.titleweight": "bold",
        "axes.labelsize": 10,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "legend.fontsize": 8,
        "legend.framealpha": 0.9,
        "xtick.labelsize": 9,
        "ytick.labelsize": 9,
        "figure.facecolor": "white",
        "axes.facecolor": "white",
        "axes.grid": True,
        "grid.alpha": 0.3,
        "grid.linewidth": 0.5,
    })


def add_value_labels(ax, bars, fmt="{:.1f}", offset=3, fontsize=7):
    for bar in bars:
        height = bar.get_height()
        if height > 0:
            ax.annotate(fmt.format(height),
                        xy=(bar.get_x() + bar.get_width() / 2, height),
                        xytext=(0, offset),
                        textcoords="offset points",
                        ha="center", va="bottom", fontsize=fontsize)


def load_summary() -> pd.DataFrame:
    path = RESULTS_DIR / "tool_benchmark_summary.csv"
    if not path.exists():
        print(f"[WARN] {path} not found")
        return pd.DataFrame()
    df = pd.read_csv(path)
    df.columns = [c.strip() for c in df.columns]
    return df


def load_direct() -> pd.DataFrame:
    path = RESULTS_DIR / "tool_benchmark_direct.csv"
    if not path.exists():
        return pd.DataFrame()
    df = pd.read_csv(path)
    df.columns = [c.strip() for c in df.columns]
    return df


def load_uprof() -> pd.DataFrame:
    path = RESULTS_DIR / "tool_benchmark_uprof.csv"
    if not path.exists():
        return pd.DataFrame()
    df = pd.read_csv(path)
    df.columns = [c.strip() for c in df.columns]
    return df


def load_multistep() -> pd.DataFrame:
    path = RESULTS_DIR / "cpu_profiling_multistep.csv"
    if not path.exists():
        return pd.DataFrame()
    df = pd.read_csv(path)
    df.columns = [c.strip() for c in df.columns]
    return df


def load_pipeline() -> pd.DataFrame:
    path = RESULTS_DIR / "cpu_profiling_pipeline.csv"
    if not path.exists():
        return pd.DataFrame()
    df = pd.read_csv(path)
    df.columns = [c.strip() for c in df.columns]
    return df


def load_scaling() -> pd.DataFrame:
    path = RESULTS_DIR / "scaling_summary.csv"
    if not path.exists():
        return pd.DataFrame()
    df = pd.read_csv(path)
    df.columns = [c.strip() for c in df.columns]
    return df


def select_canonical_multistep_row(multi_df: pd.DataFrame) -> Optional[pd.Series]:
    if multi_df.empty:
        return None

    # Prefer the canonical report run first.
    exact = multi_df[multi_df["test_name"].astype(str).str.strip() == "ReportFinal LLM MultiStep Token120"]
    if not exact.empty:
        return exact.iloc[-1]

    # Fallback: any multi-step row with actual tool execution.
    ms_rows = multi_df[multi_df["test_name"].astype(str).str.contains("MultiStep|Multi-Step", na=False)].copy()
    if not ms_rows.empty:
        ms_rows["tool_wall_ms_num"] = pd.to_numeric(ms_rows["tool_wall_ms"], errors="coerce").fillna(0.0)
        nonzero = ms_rows[ms_rows["tool_wall_ms_num"] > 0]
        if not nonzero.empty:
            return nonzero.iloc[-1]
        return ms_rows.iloc[-1]

    # Last resort: latest row.
    return multi_df.iloc[-1]


def select_scaling_row(scaling_df: pd.DataFrame, exact_name: str, contains_name: str) -> Optional[pd.Series]:
    if scaling_df.empty:
        return None

    exact = scaling_df[scaling_df["test_name"].astype(str).str.strip() == exact_name]
    if not exact.empty:
        return exact.iloc[-1]

    fallback = scaling_df[scaling_df["test_name"].astype(str).str.contains(contains_name, na=False)]
    if not fallback.empty:
        return fallback.iloc[-1]

    return None


def pick_pmu_series(df: pd.DataFrame, mean_col: str) -> pd.Series:
    median_col = mean_col.replace("_mean", "_median")
    if median_col in df.columns:
        return pd.to_numeric(df[median_col], errors="coerce").fillna(0.0)
    return pd.to_numeric(df[mean_col], errors="coerce").fillna(0.0)


# =========================================================================
# FIGURE 1: Tool Execution Time Comparison (direct timing, all tools)
# =========================================================================
def fig_tool_wall_times(summary: pd.DataFrame):
    if summary.empty:
        return
    df = summary.copy()
    # Sort by wall time descending for visual clarity
    df = df.sort_values("wall_mean_ms", ascending=True)

    fig, ax = plt.subplots(figsize=(10, 6))

    colors = [CATEGORY_COLORS.get(cat, COLORS["light_gray"]) for cat in df["category"]]
    bars = ax.barh(range(len(df)), df["wall_mean_ms"], color=colors,
                   xerr=df["wall_stdev_ms"], ecolor="#555555", capsize=3, height=0.6)

    ax.set_yticks(range(len(df)))
    ax.set_yticklabels(df["tool_name"], fontsize=9)
    ax.set_xlabel("Wall Time (ms) — lower is better", fontsize=10)
    ax.set_title("Tool Kernel Execution Time (Direct Timing, N=10)")

    # Value labels
    for i, (mean, std) in enumerate(zip(df["wall_mean_ms"], df["wall_stdev_ms"])):
        ax.annotate(f"{mean:.1f} ± {std:.1f} ms",
                    xy=(mean + std + 5, i),
                    va="center", fontsize=7, color="#333333")

    # Category legend
    from matplotlib.patches import Patch
    legend_elements = [
        Patch(facecolor=CATEGORY_COLORS[cat], label=CATEGORY_LABELS[cat])
        for cat in ["compute", "mixed", "io", "memory"]
    ]
    ax.legend(handles=legend_elements, loc="lower right", fontsize=8)

    fig.tight_layout()
    fig.savefig(FIG_DIR / "fig1_tool_wall_times.png")
    plt.close(fig)
    print("  [OK] fig1_tool_wall_times.png")


# =========================================================================
# FIGURE 2: Box Plot Distribution of Tool Wall Times
# =========================================================================
def fig_tool_boxplots(direct: pd.DataFrame):
    if direct.empty:
        return
    # Filter only successful runs (error is NaN or empty)
    df = direct.copy()
    df["error"] = df["error"].fillna("")
    df = df[df["error"] == ""]
    df = df[df["wall_ms"] > 0]

    tools_order = [
        "JSON AVX2", "JSON Baseline",
        "Math Iterative", "Math Baseline", "Math AVX2",
        "IO Walker",
        "DB Scan", "DB Block4k", "DB Block16k", "DB Block64k",
        "DB Prefetch64", "DB Prefetch128",
        "DB Baseline (LIKE)",
    ]
    existing = [t for t in tools_order if t in df["tool_name"].values]

    fig, ax = plt.subplots(figsize=(12, 5))

    data = [df[df["tool_name"] == t]["wall_ms"].values for t in existing]

    # Filter out empty arrays
    filtered = [(t, d) for t, d in zip(existing, data) if len(d) > 0]
    if not filtered:
        plt.close(fig)
        return
    existing, data = zip(*filtered)
    existing = list(existing)
    data = list(data)

    cat_map = dict(zip(direct["tool_name"], direct["category"]))
    colors = [CATEGORY_COLORS.get(cat_map.get(t, ""), COLORS["light_gray"]) for t in existing]

    bp = ax.boxplot(data, tick_labels=existing, patch_artist=True, vert=True,
                    medianprops=dict(color="black", linewidth=1.5),
                    whiskerprops=dict(linewidth=0.8),
                    capprops=dict(linewidth=0.8))

    for patch, color in zip(bp["boxes"], colors):
        patch.set_facecolor(color)
        patch.set_alpha(0.7)

    ax.set_ylabel("Wall Time (ms)", fontsize=10)
    ax.set_title("Tool Kernel Wall Time Distribution (N=10 runs each)")
    plt.xticks(rotation=35, ha="right", fontsize=8)

    from matplotlib.patches import Patch
    legend_elements = [
        Patch(facecolor=CATEGORY_COLORS[cat], alpha=0.7, label=CATEGORY_LABELS[cat])
        for cat in ["compute", "mixed", "io", "memory"]
    ]
    ax.legend(handles=legend_elements, loc="upper left", fontsize=8)

    fig.tight_layout()
    fig.savefig(FIG_DIR / "fig2_tool_boxplots.png")
    plt.close(fig)
    print("  [OK] fig2_tool_boxplots.png")


# =========================================================================
# FIGURE 3: Microarchitectural Fingerprint (AMDuProf PMU data)
# =========================================================================
def fig_microarch_profile(summary: pd.DataFrame):
    if summary.empty or "uprof_ipc_mean" not in summary.columns:
        return
    df = summary[summary["n_uprof"] > 0].copy()
    if df.empty:
        return

    fig, axes = plt.subplots(1, 3, figsize=(15, 5))

    colors = [CATEGORY_COLORS.get(cat, COLORS["light_gray"]) for cat in df["category"]]
    names = df["tool_name"].tolist()
    x = range(len(names))

    ipc_vals = pick_pmu_series(df, "uprof_ipc_mean")
    br_vals = pick_pmu_series(df, "uprof_branch_misses_mean")
    l3_vals = pick_pmu_series(df, "uprof_l3_misses_mean")

    # IPC
    bars1 = axes[0].bar(x, ipc_vals, color=colors, width=0.6)
    axes[0].set_ylabel("IPC")
    axes[0].set_title("Instructions Per Cycle")
    axes[0].set_xticks(list(x))
    axes[0].set_xticklabels(names, rotation=45, ha="right", fontsize=7)
    axes[0].axhline(y=1.0, color="#999", linestyle="--", linewidth=0.8, label="IPC = 1.0")
    axes[0].legend(fontsize=7)

    # Branch mispredictions
    axes[1].bar(x, br_vals, color=colors, width=0.6)
    axes[1].set_ylabel("Count")
    axes[1].set_title("Branch Mispredictions")
    axes[1].set_xticks(list(x))
    axes[1].set_xticklabels(names, rotation=45, ha="right", fontsize=7)
    axes[1].ticklabel_format(style="sci", axis="y", scilimits=(6, 6))

    # LLC misses
    axes[2].bar(x, l3_vals, color=colors, width=0.6)
    axes[2].set_ylabel("Count")
    axes[2].set_title("LLC (L3) Cache Misses")
    axes[2].set_xticks(list(x))
    axes[2].set_xticklabels(names, rotation=45, ha="right", fontsize=7)
    axes[2].ticklabel_format(style="sci", axis="y", scilimits=(6, 6))

    fig.suptitle("Microarchitectural Profile per Tool (AMDuProf PMU, mean of N=3)", fontsize=13, fontweight="bold")
    fig.tight_layout()
    fig.savefig(FIG_DIR / "fig3_microarch_profile.png")
    plt.close(fig)
    print("  [OK] fig3_microarch_profile.png")


# =========================================================================
# FIGURE 4: Optimization Variant Comparison (Math tools)
# =========================================================================
def fig_math_variants(summary: pd.DataFrame):
    if summary.empty:
        return
    variants = ["Math Baseline", "Math AVX2", "Math Iterative"]
    df = summary[summary["tool_name"].isin(variants)].copy()
    if len(df) < 2:
        return

    df = df.set_index("tool_name").loc[variants].reset_index()

    fig, axes = plt.subplots(1, 3, figsize=(14, 4.5))
    labels = ["Baseline", "AVX2", "Iterative"]
    col = [COLORS["primary"], COLORS["secondary"], COLORS["accent3"]]

    # Wall time
    bars1 = axes[0].bar(labels, df["wall_mean_ms"], color=col, width=0.5,
                         yerr=df["wall_stdev_ms"], capsize=4, ecolor="#555")
    axes[0].set_ylabel("Wall Time (ms)")
    axes[0].set_title("Execution Time")
    add_value_labels(axes[0], bars1, fmt="{:.1f}")

    # IPC
    ipc_vals = pick_pmu_series(df, "uprof_ipc_mean")
    br_vals = pick_pmu_series(df, "uprof_branch_misses_mean")

    if ipc_vals.sum() > 0:
        bars2 = axes[1].bar(labels, ipc_vals, color=col, width=0.5)
        axes[1].set_ylabel("IPC")
        axes[1].set_title("Instructions Per Cycle")
        add_value_labels(axes[1], bars2, fmt="{:.3f}")

    # Branch misses
    if br_vals.sum() > 0:
        bars3 = axes[2].bar(labels, br_vals, color=col, width=0.5)
        axes[2].set_ylabel("Count")
        axes[2].set_title("Branch Mispredictions")
        axes[2].ticklabel_format(style="sci", axis="y", scilimits=(6, 6))

    fig.suptitle("Math Expression Evaluator — Optimization Variants", fontsize=13, fontweight="bold")
    fig.tight_layout()
    fig.savefig(FIG_DIR / "fig4_math_variants.png")
    plt.close(fig)
    print("  [OK] fig4_math_variants.png")


# =========================================================================
# FIGURE 5: JSON Parser AVX2 Comparison
# =========================================================================
def fig_json_variants(summary: pd.DataFrame):
    if summary.empty:
        return
    variants = ["JSON Baseline", "JSON AVX2"]
    df = summary[summary["tool_name"].isin(variants)].copy()
    if len(df) < 2:
        return

    df = df.set_index("tool_name").loc[variants].reset_index()

    fig, axes = plt.subplots(1, 3, figsize=(14, 4.5))
    labels = ["Baseline", "AVX2"]
    col = [COLORS["accent1"], COLORS["accent4"]]

    bars1 = axes[0].bar(labels, df["wall_mean_ms"], color=col, width=0.4,
                         yerr=df["wall_stdev_ms"], capsize=4, ecolor="#555")
    axes[0].set_ylabel("Wall Time (ms)")
    axes[0].set_title("Execution Time")
    add_value_labels(axes[0], bars1, fmt="{:.1f}")

    ipc_vals = pick_pmu_series(df, "uprof_ipc_mean")
    l3_vals = pick_pmu_series(df, "uprof_l3_misses_mean")

    if ipc_vals.sum() > 0:
        bars2 = axes[1].bar(labels, ipc_vals, color=col, width=0.4)
        axes[1].set_ylabel("IPC")
        axes[1].set_title("Instructions Per Cycle")
        add_value_labels(axes[1], bars2, fmt="{:.3f}")

    if l3_vals.sum() > 0:
        bars3 = axes[2].bar(labels, l3_vals, color=col, width=0.4)
        axes[2].set_ylabel("Count")
        axes[2].set_title("LLC (L3) Cache Misses")
        axes[2].ticklabel_format(style="sci", axis="y", scilimits=(6, 6))

    fig.suptitle("JSON Parser — AVX2 SIMD Optimization", fontsize=13, fontweight="bold")
    fig.tight_layout()
    fig.savefig(FIG_DIR / "fig5_json_variants.png")
    plt.close(fig)
    print("  [OK] fig5_json_variants.png")


# =========================================================================
# FIGURE 6: DB Scan Variants Comparison
# =========================================================================
def fig_db_variants(summary: pd.DataFrame):
    if summary.empty:
        return
    variants = ["DB Scan", "DB Block4k", "DB Block16k", "DB Block64k",
                "DB Prefetch64", "DB Prefetch128", "DB Baseline (LIKE)"]
    df = summary[summary["tool_name"].isin(variants)].copy()
    if df.empty:
        return

    order = [v for v in variants if v in df["tool_name"].values]
    df = df.set_index("tool_name").loc[order].reset_index()

    fig, axes = plt.subplots(1, 2, figsize=(13, 5))

    col = [COLORS["primary"]] * len(order)
    col_map = {
        "DB Baseline (LIKE)": COLORS["accent2"],
        "DB Scan": COLORS["primary"],
        "DB Block4k": COLORS["secondary"],
        "DB Block16k": COLORS["accent1"],
        "DB Block64k": COLORS["accent3"],
        "DB Prefetch64": COLORS["accent4"],
        "DB Prefetch128": "#E67E22",
    }
    col = [col_map.get(n, COLORS["primary"]) for n in order]

    short_labels = [n.replace("DB ", "").replace("Baseline (LIKE)", "LIKE\nBaseline") for n in order]

    bars1 = axes[0].bar(short_labels, df["wall_mean_ms"], color=col, width=0.6,
                         yerr=df["wall_stdev_ms"], capsize=3, ecolor="#555")
    axes[0].set_ylabel("Wall Time (ms)")
    axes[0].set_title("Execution Time (lower is better)")
    axes[0].tick_params(axis="x", labelsize=8)
    add_value_labels(axes[0], bars1, fmt="{:.0f}")

    ipc_vals = pick_pmu_series(df, "uprof_ipc_mean")
    if ipc_vals.sum() > 0:
        bars2 = axes[1].bar(short_labels, ipc_vals, color=col, width=0.6)
        axes[1].set_ylabel("IPC")
        axes[1].set_title("Instructions Per Cycle")
        axes[1].tick_params(axis="x", labelsize=8)
        axes[1].axhline(y=1.0, color="#999", linestyle="--", linewidth=0.8)
        add_value_labels(axes[1], bars2, fmt="{:.2f}")

    fig.suptitle("Database Scanner — Blocking & Prefetch Variants", fontsize=13, fontweight="bold")
    fig.tight_layout()
    fig.savefig(FIG_DIR / "fig6_db_variants.png")
    plt.close(fig)
    print("  [OK] fig6_db_variants.png")


# =========================================================================
# FIGURE 7: AMDuProf Overhead Analysis
# =========================================================================
def fig_uprof_overhead(summary: pd.DataFrame, uprof: pd.DataFrame):
    if summary.empty or uprof.empty:
        return

    # Get tools that have both direct and uprof data
    df = summary[(summary["n_direct"] > 0) & (summary["n_uprof"] > 0)].copy()
    if df.empty:
        return

    uprof_means = uprof.groupby("tool_name")["uprof_wall_ms"].mean().to_dict()
    df["uprof_wall_mean"] = df["tool_name"].map(uprof_means)
    df = df.dropna(subset=["uprof_wall_mean"])
    df["overhead_ms"] = df["uprof_wall_mean"] - df["wall_mean_ms"]
    df["overhead_ratio"] = df["uprof_wall_mean"] / df["wall_mean_ms"]

    df = df.sort_values("wall_mean_ms")

    fig, ax = plt.subplots(figsize=(12, 5))

    x = np.arange(len(df))
    width = 0.35

    bars1 = ax.bar(x - width/2, df["wall_mean_ms"], width,
                    label="Direct (actual)", color=COLORS["accent3"], zorder=3)
    bars2 = ax.bar(x + width/2, df["uprof_wall_mean"], width,
                    label="With AMDuProf", color=COLORS["accent2"], alpha=0.7, zorder=3)

    ax.set_xticks(x)
    ax.set_xticklabels(df["tool_name"], rotation=35, ha="right", fontsize=8)
    ax.set_ylabel("Wall Time (ms)")
    ax.set_title("AMDuProf Profiler Overhead — Direct vs. Profiled Execution Time")
    ax.legend(loc="upper left", fontsize=9)
    ax.set_yscale("log")
    ax.yaxis.set_major_formatter(ticker.FuncFormatter(lambda x, _: f"{x:,.0f}"))

    # Overhead ratio annotations
    for i, (_, row) in enumerate(df.iterrows()):
        ratio = row["overhead_ratio"]
        ax.annotate(f"{ratio:.0f}×",
                    xy=(x[i] + width/2, row["uprof_wall_mean"]),
                    xytext=(0, 5), textcoords="offset points",
                    ha="center", fontsize=7, color=COLORS["accent2"], fontweight="bold")

    fig.tight_layout()
    fig.savefig(FIG_DIR / "fig7_uprof_overhead.png")
    plt.close(fig)
    print("  [OK] fig7_uprof_overhead.png")


# =========================================================================
# FIGURE 8: Pipeline Mode Comparison (LLM vs Direct)
# =========================================================================
def fig_pipeline_comparison(multi_df: pd.DataFrame, pipe_df: pd.DataFrame):
    if multi_df.empty and pipe_df.empty:
        return

    fig, axes = plt.subplots(1, 2, figsize=(11, 5))

    # Get latest multi-step and pipeline rows
    llm_wall = 0.0
    llm_tool = 0.0
    direct_wall = 0.0
    direct_tool = 0.0

    if not multi_df.empty:
        row = select_canonical_multistep_row(multi_df)
        if row is not None:
            llm_wall = row["cpu_time_ms"]
            llm_tool = row["tool_wall_ms"]

    if not pipe_df.empty:
        dp_rows = pipe_df[pipe_df["pipeline_mode"].str.strip() == "direct"]
        if not dp_rows.empty:
            row = dp_rows.iloc[-1]
            direct_wall = row["cpu_time_ms"]
            direct_tool = row["tool_wall_ms"]

    if llm_wall == 0 and direct_wall == 0:
        return

    labels = ["LLM-Routed", "Direct Pipeline"]
    walls = [llm_wall, direct_wall]
    tools = [llm_tool, direct_tool]

    col = [COLORS["primary"], COLORS["accent3"]]

    bars1 = axes[0].bar(labels, walls, color=col, width=0.4)
    axes[0].set_ylabel("Request Wall Time (ms)")
    axes[0].set_title("Total Request Latency")
    add_value_labels(axes[0], bars1, fmt="{:,.0f}")

    # Stacked breakdown for LLM
    if llm_wall > 0:
        gpu_time = llm_wall - llm_tool
        axes[1].bar(["LLM-Routed"], [llm_tool], color=COLORS["accent2"], label="Tool Execution")
        axes[1].bar(["LLM-Routed"], [gpu_time], bottom=[llm_tool],
                    color=COLORS["secondary"], label="GPU Inference")

    if direct_wall > 0:
        axes[1].bar(["Direct"], [direct_tool], color=COLORS["accent2"])

    axes[1].set_ylabel("Time (ms)")
    axes[1].set_title("Time Breakdown")
    axes[1].legend(loc="upper right", fontsize=8)

    # Add reduction annotation
    if llm_wall > 0 and direct_wall > 0:
        reduction = (1 - direct_wall / llm_wall) * 100
        fig.text(0.5, 0.02,
                 f"Direct pipeline reduces latency by {reduction:.1f}%",
                 ha="center", fontsize=11, fontweight="bold", color=COLORS["accent3"])

    fig.suptitle("Pipeline Orchestration: LLM vs. Direct Execution", fontsize=13, fontweight="bold")
    fig.tight_layout(rect=[0, 0.05, 1, 0.95])
    fig.savefig(FIG_DIR / "fig8_pipeline_comparison.png")
    plt.close(fig)
    print("  [OK] fig8_pipeline_comparison.png")


# =========================================================================
# FIGURE 9: Scaling Latency Comparison
# =========================================================================
def fig_scaling(scaling_df: pd.DataFrame):
    if scaling_df.empty:
        return

    baseline = select_scaling_row(
        scaling_df,
        exact_name="ReportFinal Scaling Baseline Direct",
        contains_name="Baseline",
    )
    prefetch = select_scaling_row(
        scaling_df,
        exact_name="ReportFinal Scaling Prefetch128 Direct",
        contains_name="Prefetch",
    )

    if baseline is None or prefetch is None:
        return

    metrics = ["p50_ms", "p95_ms", "p99_ms", "mean_ms"]
    labels = ["P50", "P95", "P99", "Mean"]

    fig, axes = plt.subplots(1, 2, figsize=(13, 5))

    # Absolute comparison
    x = np.arange(len(labels))
    width = 0.3

    b_vals = [baseline[m] for m in metrics]
    p_vals = [prefetch[m] for m in metrics]

    bars1 = axes[0].bar(x - width/2, b_vals, width, label="Baseline", color=COLORS["primary"])
    bars2 = axes[0].bar(x + width/2, p_vals, width, label="Prefetch-128", color=COLORS["accent3"])

    axes[0].set_xticks(x)
    axes[0].set_xticklabels(labels)
    axes[0].set_ylabel("Latency (ms)")
    axes[0].set_title("Scaling Latency (20 requests, concurrency 4)")
    axes[0].legend(loc="upper left", fontsize=9)

    # Percentage improvement
    deltas = [(b - p) / b * 100 for b, p in zip(b_vals, p_vals)]
    bars3 = axes[1].bar(labels, deltas, color=COLORS["accent3"], width=0.4)
    axes[1].set_ylabel("Improvement (%)")
    axes[1].set_title("Prefetch-128 Latency Reduction")
    axes[1].axhline(0, color="#333", linewidth=0.8)
    add_value_labels(axes[1], bars3, fmt="{:.1f}%")

    fig.suptitle("Concurrent Scaling: Baseline vs. Prefetch-128 Optimization",
                 fontsize=13, fontweight="bold")
    fig.tight_layout()
    fig.savefig(FIG_DIR / "fig9_scaling_comparison.png")
    plt.close(fig)
    print("  [OK] fig9_scaling_comparison.png")


# =========================================================================
# FIGURE 10: CPU Pipeline Utilization Analysis
# =========================================================================
def fig_pipeline_utilization(summary: pd.DataFrame):
    if summary.empty or "uprof_ipc_mean" not in summary.columns:
        return
    df = summary[summary["n_uprof"] > 0].copy()
    if df.empty:
        return

    # Select representative tools for clarity
    reps = ["Math Baseline", "Math Iterative", "JSON Baseline", "JSON AVX2",
            "IO Walker", "DB Scan", "DB Block64k", "DB Baseline (LIKE)"]
    df = df[df["tool_name"].isin(reps)]
    if df.empty:
        return

    order = [r for r in reps if r in df["tool_name"].values]
    df = df.set_index("tool_name").loc[order].reset_index()

    fig, ax = plt.subplots(figsize=(11, 5))

    colors = [CATEGORY_COLORS.get(cat, COLORS["light_gray"]) for cat in df["category"]]

    ipc_vals = pick_pmu_series(df, "uprof_ipc_mean")
    bars = ax.bar(range(len(df)), ipc_vals, color=colors, width=0.6)

    # OOO theoretical limits
    ax.axhline(y=4.0, color="#E74C3C", linestyle="--", linewidth=1.0, alpha=0.6,
               label="Theoretical OOO peak (4 IPC)")
    ax.axhline(y=1.0, color="#555", linestyle="--", linewidth=0.8, alpha=0.6,
               label="In-order ceiling (1 IPC)")

    ax.set_xticks(range(len(df)))
    ax.set_xticklabels(df["tool_name"], rotation=30, ha="right", fontsize=8)
    ax.set_ylabel("Instructions Per Cycle")
    ax.set_title("CPU Pipeline Utilization: In-Order vs. Out-of-Order Performance Bounds")
    ax.legend(loc="upper right", fontsize=8)
    ax.set_ylim(0, max(ipc_vals.max() * 1.5, 2.5))

    add_value_labels(ax, bars, fmt="{:.2f}")

    # Add annotation for OOO analysis
    for i, (_, row) in enumerate(df.iterrows()):
        ipc = ipc_vals.iloc[i]
        if ipc < 1.0:
            ax.annotate("pipeline\nstalled",
                        xy=(i, ipc), xytext=(0, -20),
                        textcoords="offset points", ha="center",
                        fontsize=6, color=COLORS["accent2"], style="italic")

    fig.tight_layout()
    fig.savefig(FIG_DIR / "fig10_pipeline_utilization.png")
    plt.close(fig)
    print("  [OK] fig10_pipeline_utilization.png")


# =========================================================================
# FIGURE 11: Multi-step Turn Breakdown with Accurate Timings
# =========================================================================
def fig_multistep_breakdown(multi_df: pd.DataFrame):
    if multi_df.empty:
        return

    row = select_canonical_multistep_row(multi_df)
    if row is None:
        return

    try:
        steps = json.loads(row["step_trace_json"])
    except (json.JSONDecodeError, KeyError):
        return

    labels = [s["tool_name"].replace("_", "\n") for s in steps]
    tool_ms = [s["tool_wall_ms"] for s in steps]
    gpu_ms = [s["gpu_wall_ms"] for s in steps]
    py_ms = [s["python_window_ms"] for s in steps]

    fig, ax = plt.subplots(figsize=(10, 5))

    x = np.arange(len(labels))
    width = 0.5

    ax.bar(x, tool_ms, width, label="Tool Execution", color=COLORS["accent2"])
    ax.bar(x, gpu_ms, width, bottom=tool_ms, label="GPU Inference", color=COLORS["secondary"])
    bottom2 = [t + g for t, g in zip(tool_ms, gpu_ms)]
    ax.bar(x, py_ms, width, bottom=bottom2, label="Python Overhead", color=COLORS["accent1"])

    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=9)
    ax.set_ylabel("Time (ms)")
    ax.set_title("Multi-Step Workflow — Per-Turn Time Breakdown")
    ax.legend(loc="upper right", fontsize=9)

    total = row["cpu_time_ms"]
    tool_total = row["tool_wall_ms"]
    pct = tool_total / total * 100 if total > 0 else 0
    ax.text(0.02, 0.95, f"Tool share: {pct:.1f}% of total ({total:,.0f} ms)",
            transform=ax.transAxes, fontsize=9, verticalalignment="top",
            bbox=dict(boxstyle="round", facecolor="wheat", alpha=0.8))

    fig.tight_layout()
    fig.savefig(FIG_DIR / "fig11_multistep_breakdown.png")
    plt.close(fig)
    print("  [OK] fig11_multistep_breakdown.png")


def main():
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    setup_style()

    print("\nGenerating figures...")

    summary = load_summary()
    direct = load_direct()
    uprof = load_uprof()
    multi = load_multistep()
    pipeline = load_pipeline()
    scaling = load_scaling()

    fig_tool_wall_times(summary)
    fig_tool_boxplots(direct)
    fig_microarch_profile(summary)
    fig_math_variants(summary)
    fig_json_variants(summary)
    fig_db_variants(summary)
    fig_uprof_overhead(summary, uprof)
    fig_pipeline_comparison(multi, pipeline)
    fig_scaling(scaling)
    fig_pipeline_utilization(summary)
    fig_multistep_breakdown(multi)

    print(f"\nAll figures saved to {FIG_DIR}")


if __name__ == "__main__":
    main()
