"""Generate the 3 PAAR ICTIS simulation figures from eval/processed/routing_summary.csv."""
from __future__ import annotations

import os
os.environ.setdefault("MPLCONFIGDIR", "/tmp/matplotlib_cache")

import csv
from pathlib import Path
from typing import Dict, List

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
SUMMARY_CSV = ROOT / "eval" / "processed" / "routing_summary.csv"
FIG_DIR = ROOT / "eval" / "processed" / "paar_figures"

POL_ORDER = ["DIRECT", "EPIDEMIC", "BINARY_SPRAY_WAIT", "PRIORITY_ONLY", "REVISION_ONLY", "PAAR"]
POL_LABELS = {
    "DIRECT": "Direct",
    "EPIDEMIC": "Epidemic",
    "BINARY_SPRAY_WAIT": "Binary Spray & Wait",
    "PRIORITY_ONLY": "Priority-Only",
    "REVISION_ONLY": "Revision-Only",
    "PAAR": "PAAR (Proposed)",
}
POL_COLORS = {
    "DIRECT": "#7f8c8d",
    "EPIDEMIC": "#c0392b",
    "BINARY_SPRAY_WAIT": "#2980b9",
    "PRIORITY_ONLY": "#8e44ad",
    "REVISION_ONLY": "#d35400",
    "PAAR": "#16a085",
}
POL_MARKERS = {
    "DIRECT": "x",
    "EPIDEMIC": "s",
    "BINARY_SPRAY_WAIT": "^",
    "PRIORITY_ONLY": "D",
    "REVISION_ONLY": "v",
    "PAAR": "o",
}


def load_summary() -> Dict[tuple, dict]:
    data = {}
    with SUMMARY_CSV.open() as f:
        for row in csv.DictReader(f):
            data[(row["scenario_name"], row["policy"])] = row
    return data


def _err_bars(rows: List[dict], mean_key: str, lo_key: str, hi_key: str):
    means = np.array([float(r[mean_key]) for r in rows])
    lo = np.maximum(0.0, means - np.array([float(r[lo_key]) for r in rows]))
    hi = np.maximum(0.0, np.array([float(r[hi_key]) for r in rows]) - means)
    return means, np.vstack([lo, hi])


def main() -> None:
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    data = load_summary()
    plt.rcParams.update({"font.size": 10, "axes.grid": True, "grid.alpha": 0.25})

    # Figure 1: Current-version availability vs revision rate
    rev_scenarios = [("rev_00", "0%"), ("reference", "20%"), ("rev_40", "40%")]
    x = np.arange(len(rev_scenarios))
    fig, ax = plt.subplots(figsize=(7.2, 4.4))
    for pol in POL_ORDER:
        rows = [data[(s, pol)] for s, _ in rev_scenarios]
        y, yerr = _err_bars(rows, "current_avail_mean", "current_avail_ci_lo", "current_avail_ci_hi")
        ax.errorbar(
            x, y, yerr=yerr, label=POL_LABELS[pol], color=POL_COLORS[pol],
            marker=POL_MARKERS[pol], linewidth=2.0 if pol == "PAAR" else 1.4,
            capsize=3, markersize=6,
        )
    ax.set_xticks(x)
    ax.set_xticklabels([lbl for _, lbl in rev_scenarios])
    ax.set_xlabel("Fraction of Requests Revised (Correction / Cancellation)")
    ax.set_ylabel("Current-Version Availability at HQ Checkpoint")
    ax.set_title("PAAR Simulation: Freshness vs. Revision Rate (n=25, 20 seeds, 95% CI)")
    ax.set_ylim(0, 1.02)
    ax.legend(fontsize=8, ncol=2, loc="best")
    fig.tight_layout()
    fig.savefig(FIG_DIR / "fig1_freshness_vs_revisions.png", dpi=200)
    plt.close(fig)

    # Figure 2: Critical update deadline delivery vs contact disruption
    dens_scenarios = [("density_sparse", "Sparse"), ("reference", "Moderate"), ("density_dense", "Dense"), ("stress_combined", "Combined\nStress")]
    x2 = np.arange(len(dens_scenarios))
    fig, ax = plt.subplots(figsize=(7.6, 4.4))
    for pol in POL_ORDER:
        rows = [data[(s, pol)] for s, _ in dens_scenarios]
        y, yerr = _err_bars(rows, "critical_deadline_mean", "critical_deadline_ci_lo", "critical_deadline_ci_hi")
        ax.errorbar(
            x2, y, yerr=yerr, label=POL_LABELS[pol], color=POL_COLORS[pol],
            marker=POL_MARKERS[pol], linewidth=2.0 if pol == "PAAR" else 1.4,
            capsize=3, markersize=6,
        )
    ax.set_xticks(x2)
    ax.set_xticklabels([lbl for _, lbl in dens_scenarios])
    ax.set_xlabel("Contact Availability / Disruption Regime")
    ax.set_ylabel("Critical Update On-Time Delivery Rate")
    ax.set_title("PAAR Simulation: Critical Deadline Delivery vs. Disruption (20 seeds, 95% CI)")
    ax.set_ylim(0, 1.02)
    ax.legend(fontsize=8, ncol=2, loc="best")
    fig.tight_layout()
    fig.savefig(FIG_DIR / "fig2_critical_deadline_vs_disruption.png", dpi=200)
    plt.close(fig)

    # Figure 3: Total bytes (incl. control) per current delivered report vs node load
    load_scenarios = [("nodes_10", "10"), ("reference", "25"), ("nodes_50", "50"), ("nodes_100", "100")]
    x3 = np.arange(len(load_scenarios))
    fig, ax = plt.subplots(figsize=(7.2, 4.4))
    for pol in POL_ORDER:
        vals = []
        for s, _ in load_scenarios:
            raw_v = data[(s, pol)]["bytes_per_current_mean"]
            vals.append(float(raw_v) / 1024.0 if raw_v != "" else np.nan)
        ax.plot(
            x3, vals, label=POL_LABELS[pol], color=POL_COLORS[pol],
            marker=POL_MARKERS[pol], linewidth=2.0 if pol == "PAAR" else 1.4,
            markersize=6,
        )
    ax.set_xticks(x3)
    ax.set_xticklabels([lbl for _, lbl in load_scenarios])
    ax.set_xlabel("Network Size (Nodes)")
    ax.set_ylabel("Total Bytes incl. Control / Current Report (KiB)")
    ax.set_title("PAAR Simulation: Communication Cost per Current Report vs. Load (20 seeds)")
    ax.legend(fontsize=8, ncol=2, loc="best")
    fig.tight_layout()
    fig.savefig(FIG_DIR / "fig3_bytes_vs_load.png", dpi=200)
    plt.close(fig)

    print(f"Generated 3 figures in {FIG_DIR}")


if __name__ == "__main__":
    main()
