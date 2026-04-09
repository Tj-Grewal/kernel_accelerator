import os

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd


CSV_DEFAULT = "results/cpu_profiling_log.csv"


def _load_csv(csv_path: str = CSV_DEFAULT) -> pd.DataFrame:
    if not os.path.exists(csv_path):
        raise FileNotFoundError(f"Could not find {csv_path}")

    df = pd.read_csv(csv_path)
    df.columns = [c.strip() for c in df.columns]
    if "timestamp" in df.columns:
        df["timestamp"] = pd.to_datetime(df["timestamp"], errors="coerce")
        df = df.sort_values("timestamp")
    return df


def _latest_row(df: pd.DataFrame, test_name: str) -> pd.Series:
    subset = df[df["test_name"].str.strip() == test_name]
    if subset.empty:
        raise ValueError(f"Missing rows for test_name={test_name}")
    return subset.iloc[-1]


def tool_class_comparison_updated(
    csv_path: str = CSV_DEFAULT,
    output_file: str = "results/four_way_tool_class_comparison_updated.png",
) -> None:
    df = _load_csv(csv_path)

    base = _latest_row(df, "Base Test: Token Generation")
    math_row = _latest_row(df, "Test 3: Agentic Tool Call")
    io_row = _latest_row(df, "Test 4: I/O Walker Tool Call")
    db_row = _latest_row(df, "Test 5: DB Memory-Bound Tool Call")

    ordered = pd.DataFrame([base, math_row, io_row, db_row])
    labels = ["Baseline\n(Token)", "Math\n(Compute)", "I/O Walker", "DB Query"]
    colors = ["#33658A", "#F26419", "#2A9D8F", "#8D5A97"]

    fig, axs = plt.subplots(2, 2, figsize=(16, 10))
    fig.suptitle("Updated 4-Way Tool-Class Comparison (Latest Valid Rows)", fontsize=17, fontweight="bold")

    axs[0, 0].bar(labels, ordered["total_instructions"], color=colors)
    axs[0, 0].set_title("Total Instructions")
    axs[0, 0].set_ylabel("Count")
    axs[0, 0].grid(axis="y", linestyle="--", alpha=0.5)

    axs[0, 1].bar(labels, ordered["cpu_time_ms"], color=colors)
    axs[0, 1].set_title("Request Wall Time")
    axs[0, 1].set_ylabel("ms")
    axs[0, 1].grid(axis="y", linestyle="--", alpha=0.5)

    axs[1, 0].bar(labels, ordered["ipc"], color=colors)
    axs[1, 0].set_title("IPC")
    axs[1, 0].set_ylabel("Instructions/Cycle")
    axs[1, 0].grid(axis="y", linestyle="--", alpha=0.5)

    x = np.arange(len(labels))
    width = 0.35
    axs[1, 1].bar(x - width / 2, ordered["branch_mispredictions"], width, label="Branch misses", color="#C44536")
    axs[1, 1].bar(x + width / 2, ordered["llc_misses"], width, label="LLC misses", color="#3C91E6")
    axs[1, 1].set_yscale("log")
    axs[1, 1].set_xticks(x)
    axs[1, 1].set_xticklabels(labels)
    axs[1, 1].set_title("Microarchitectural Misses (Log Scale)")
    axs[1, 1].set_ylabel("Count (log10)")
    axs[1, 1].legend()
    axs[1, 1].grid(axis="y", linestyle="--", alpha=0.5)

    plt.tight_layout(rect=[0, 0.03, 1, 0.95])
    plt.savefig(output_file, dpi=300)
    plt.close(fig)
    print(f"Saved: {output_file}")


def db_stability_plot(
    csv_path: str = CSV_DEFAULT,
    output_file: str = "results/db_run_stability_updated.png",
) -> None:
    df = _load_csv(csv_path)
    db = df[df["test_name"].str.strip() == "Test 5: DB Memory-Bound Tool Call"].copy()
    if db.empty:
        raise ValueError("No DB rows found in CSV")

    db = db.reset_index(drop=True)
    db["run_idx"] = np.arange(1, len(db) + 1)

    fig, axs = plt.subplots(2, 2, figsize=(14, 9))
    fig.suptitle("DB Tool Stability Across Runs", fontsize=16, fontweight="bold")

    axs[0, 0].plot(db["run_idx"], db["cpu_time_ms"], marker="o", color="#33658A")
    axs[0, 0].set_title("Request Wall Time")
    axs[0, 0].set_xlabel("DB Run #")
    axs[0, 0].set_ylabel("ms")
    axs[0, 0].grid(True, linestyle="--", alpha=0.5)

    axs[0, 1].plot(db["run_idx"], db["ipc"], marker="o", color="#2A9D8F")
    axs[0, 1].set_title("IPC")
    axs[0, 1].set_xlabel("DB Run #")
    axs[0, 1].set_ylabel("Instructions/Cycle")
    axs[0, 1].grid(True, linestyle="--", alpha=0.5)

    axs[1, 0].plot(db["run_idx"], db["branch_mispredictions"], marker="o", color="#C44536")
    axs[1, 0].set_title("Branch Mispredictions")
    axs[1, 0].set_xlabel("DB Run #")
    axs[1, 0].set_ylabel("Count")
    axs[1, 0].set_yscale("log")
    axs[1, 0].grid(True, linestyle="--", alpha=0.5)

    axs[1, 1].plot(db["run_idx"], db["llc_misses"], marker="o", color="#8D5A97")
    axs[1, 1].set_title("LLC Misses")
    axs[1, 1].set_xlabel("DB Run #")
    axs[1, 1].set_ylabel("Count")
    axs[1, 1].set_yscale("log")
    axs[1, 1].grid(True, linestyle="--", alpha=0.5)

    plt.tight_layout(rect=[0, 0.03, 1, 0.95])
    plt.savefig(output_file, dpi=300)
    plt.close(fig)
    print(f"Saved: {output_file}")


def legacy_vs_updated_wall_time(
    csv_path: str = CSV_DEFAULT,
    output_file: str = "results/legacy_vs_updated_wall_time.png",
) -> None:
    df = _load_csv(csv_path)

    tests = [
        "Test 3: Agentic Tool Call",
        "Test 4: I/O Walker Tool Call",
        "Test 5: DB Memory-Bound Tool Call",
    ]

    legacy_vals = []
    updated_vals = []
    labels = ["Math", "I/O", "DB"]
    for t in tests:
        subset = df[df["test_name"].str.strip() == t]
        if len(subset) < 2:
            raise ValueError(f"Need at least two rows for {t} to compare legacy vs updated")
        legacy_vals.append(float(subset.iloc[0]["cpu_time_ms"]))
        updated_vals.append(float(subset.iloc[-1]["cpu_time_ms"]))

    x = np.arange(len(labels))
    width = 0.35

    fig, ax = plt.subplots(figsize=(11, 6))
    ax.bar(x - width / 2, legacy_vals, width, label="Legacy logged CPU time", color="#6C757D")
    ax.bar(x + width / 2, updated_vals, width, label="Updated request wall time", color="#0077B6")
    ax.set_title("Legacy vs Updated Timing Semantics")
    ax.set_xlabel("Tool Class")
    ax.set_ylabel("ms")
    ax.set_xticks(x)
    ax.set_xticklabels(labels)
    ax.legend()
    ax.grid(axis="y", linestyle="--", alpha=0.5)

    for i, v in enumerate(legacy_vals):
        ax.text(i - width / 2, v + max(updated_vals) * 0.01, f"{v:.1f}", ha="center", fontsize=9)
    for i, v in enumerate(updated_vals):
        ax.text(i + width / 2, v + max(updated_vals) * 0.01, f"{v:.1f}", ha="center", fontsize=9)

    plt.tight_layout()
    plt.savefig(output_file, dpi=300)
    plt.close(fig)
    print(f"Saved: {output_file}")


def generate_all_updated_plots(csv_path: str = CSV_DEFAULT) -> None:
    tool_class_comparison_updated(csv_path=csv_path)
    db_stability_plot(csv_path=csv_path)
    legacy_vs_updated_wall_time(csv_path=csv_path)


if __name__ == "__main__":
    generate_all_updated_plots()