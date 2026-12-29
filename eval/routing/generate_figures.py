"""Generate PAAR ICTIS simulation figures strictly from eval/processed/routing_summary.csv."""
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

POL_ORDER = [
    "DIRECT", "EPIDEMIC", "BINARY_SPRAY_WAIT", "PROPHET", "MAXPROP",
    "PRIORITY_ONLY", "REVISION_ONLY", "LATEST_EDF_SPRAY", "PAAR",
]
POL_LABELS = {
    "DIRECT": "Direct",
    "EPIDEMIC": "Epidemic",
    "BINARY_SPRAY_WAIT": "Binary Spray (Main Baseline)",
    "PROPHET": "PRoPHET (simp.)",
    "MAXPROP": "MaxProp (simp.)",
    "PRIORITY_ONLY": "Priority-Only",
    "REVISION_ONLY": "Revision-Only",
    "LATEST_EDF_SPRAY": "Latest-EDF-Spray",
    "PAAR": "PAAR (Proposed)",
}
POL_COLORS = {
    "DIRECT": "#95a5a6",
    "EPIDEMIC": "#c0392b",
    "BINARY_SPRAY_WAIT": "#2980b9",
    "PROPHET": "#1abc9c",
    "MAXPROP": "#f39c12",
    "PRIORITY_ONLY": "#8e44ad",
    "REVISION_ONLY": "#d35400",
    "LATEST_EDF_SPRAY": "#2c3e50",
    "PAAR": "#0e6251",
}
POL_MARKERS = {
    "DIRECT": "x",
    "EPIDEMIC": "s",
    "BINARY_SPRAY_WAIT": "^",
    "PROPHET": "P",
    "MAXPROP": "*",
    "PRIORITY_ONLY": "D",
    "REVISION_ONLY": "v",
    "LATEST_EDF_SPRAY": "h",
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
    plt.rcParams.update({"font.size": 9.2, "axes.grid": True, "grid.alpha": 0.25})

    # Figure 1: Freshness AND true stale-revision forward rate vs revision rate
    rev_scenarios = [("rev_00", "0%"), ("reference", "20%"), ("rev_40", "40%")]
    x = np.arange(len(rev_scenarios))
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.0, 4.6))
    for pol in POL_ORDER:
        rows = [data[(s, pol)] for s, _ in rev_scenarios]
        y, yerr = _err_bars(rows, "current_avail_mean", "current_avail_ci_lo", "current_avail_ci_hi")
        ax1.errorbar(
            x, y, yerr=yerr, label=POL_LABELS[pol], color=POL_COLORS[pol],
            marker=POL_MARKERS[pol], linewidth=2.2 if pol in ("PAAR", "LATEST_EDF_SPRAY") else 1.2,
            linestyle="--" if pol == "LATEST_EDF_SPRAY" else "-", capsize=3, markersize=6,
        )
        stale_y = [float(r["stale_rev_vs_gen_rate_mean"]) if r["stale_rev_vs_gen_rate_mean"] != "" else np.nan for r in rows]
        if pol != "DIRECT":
            ax2.plot(
                x, stale_y, label=POL_LABELS[pol], color=POL_COLORS[pol],
                marker=POL_MARKERS[pol], linewidth=2.2 if pol in ("PAAR", "LATEST_EDF_SPRAY") else 1.2,
                linestyle="--" if pol == "LATEST_EDF_SPRAY" else "-", markersize=6,
            )
    ax1.set_xticks(x)
    ax1.set_xticklabels([lbl for _, lbl in rev_scenarios])
    ax1.set_xlabel("Fraction of Requests Revised")
    ax1.set_ylabel("Current-Version Availability at HQ")
    ax1.set_title("(a) Freshness vs. Revision Rate (95% CI)")
    ax1.set_ylim(0, 1.02)

    ax2.set_xticks(x)
    ax2.set_xticklabels([lbl for _, lbl in rev_scenarios])
    ax2.set_xlabel("Fraction of Requests Revised")
    ax2.set_ylabel("True Stale-Revision Forward Rate")
    ax2.set_title("(b) Obsolete Forwards (vs. Origin Latest Gen.)")
    ax2.set_ylim(0, 0.38)
    handles, labels = ax1.get_legend_handles_labels()
    fig.legend(handles, labels, loc="lower center", ncol=5, fontsize=7.6, frameon=True, bbox_to_anchor=(0.5, 0.01))
    fig.suptitle("Causal Sim Only — Fresh Seeds 3000–3019, Cooperating Relays", fontsize=11, fontweight="bold")
    fig.tight_layout(rect=[0, 0.14, 1, 0.94])
    fig.savefig(FIG_DIR / "fig1_freshness_vs_revisions.png", dpi=200)
    plt.close(fig)

    # Figure 2: Critical update deadline delivery vs contact disruption
    dens_scenarios = [("density_sparse", "Sparse"), ("reference", "Moderate"), ("density_dense", "Dense"), ("stress_combined", "Combined\nStress")]
    x2 = np.arange(len(dens_scenarios))
    fig, ax = plt.subplots(figsize=(8.4, 4.8))
    for pol in POL_ORDER:
        rows = [data[(s, pol)] for s, _ in dens_scenarios]
        y, yerr = _err_bars(rows, "critical_deadline_mean", "critical_deadline_ci_lo", "critical_deadline_ci_hi")
        ax.errorbar(
            x2, y, yerr=yerr, label=POL_LABELS[pol], color=POL_COLORS[pol],
            marker=POL_MARKERS[pol], linewidth=2.2 if pol in ("PAAR", "LATEST_EDF_SPRAY") else 1.2,
            linestyle="--" if pol == "LATEST_EDF_SPRAY" else "-", capsize=3, markersize=6,
        )
    ax.set_xticks(x2)
    ax.set_xticklabels([lbl for _, lbl in dens_scenarios])
    ax.set_xlabel("Contact Availability / Disruption Regime")
    ax.set_ylabel("Critical Update On-Time Delivery Rate")
    ax.set_title("Critical Deadline Delivery vs. Disruption (Causal Sim, Fresh Seeds 3000–3019)")
    ax.set_ylim(0, 1.02)
    ax.legend(fontsize=7.6, ncol=2, loc="upper left")
    fig.tight_layout()
    fig.savefig(FIG_DIR / "fig2_critical_deadline_vs_disruption.png", dpi=200)
    plt.close(fig)

    # Figure 3: Raw Total Bytes AND Bytes per Current Report vs Node Load
    load_scenarios = [("nodes_10", "10"), ("reference", "25"), ("nodes_50", "50"), ("nodes_100", "100")]
    x3 = np.arange(len(load_scenarios))
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.0, 4.6))
    for pol in POL_ORDER:
        tot_kb = [float(data[(s, pol)]["total_bytes_mean"]) / 1024.0 for s, _ in load_scenarios]
        bpr_kb = [
            float(data[(s, pol)]["bytes_per_current_mean"]) / 1024.0 if data[(s, pol)]["bytes_per_current_mean"] != "" else np.nan
            for s, _ in load_scenarios
        ]
        ax1.plot(
            x3, tot_kb, label=POL_LABELS[pol], color=POL_COLORS[pol],
            marker=POL_MARKERS[pol], linewidth=2.2 if pol in ("PAAR", "LATEST_EDF_SPRAY") else 1.2,
            linestyle="--" if pol == "LATEST_EDF_SPRAY" else "-", markersize=6,
        )
        ax2.plot(
            x3, bpr_kb, label=POL_LABELS[pol], color=POL_COLORS[pol],
            marker=POL_MARKERS[pol], linewidth=2.2 if pol in ("PAAR", "LATEST_EDF_SPRAY") else 1.2,
            linestyle="--" if pol == "LATEST_EDF_SPRAY" else "-", markersize=6,
        )
    ax1.set_xticks(x3)
    ax1.set_xticklabels([lbl for _, lbl in load_scenarios])
    ax1.set_xlabel("Network Size (Nodes)")
    ax1.set_ylabel("Mean Total Bytes incl. All Metadata (KiB)")
    ax1.set_title("(a) Raw Total Bytes Transmitted")

    ax2.set_xticks(x3)
    ax2.set_xticklabels([lbl for _, lbl in load_scenarios])
    ax2.set_xlabel("Network Size (Nodes)")
    ax2.set_ylabel("Bytes incl. All Metadata / Current Report (KiB)")
    ax2.set_title("(b) Bytes per Current Report (Direct misses >90%)")

    handles, labels = ax1.get_legend_handles_labels()
    fig.legend(handles, labels, loc="lower center", ncol=5, fontsize=7.6, frameon=True, bbox_to_anchor=(0.5, 0.01))
    fig.suptitle("Metadata-Accounted Cost vs. Load (Causal Sim, Fresh Seeds 3000–3019)", fontsize=11, fontweight="bold")
    fig.tight_layout(rect=[0, 0.14, 1, 0.94])
    fig.savefig(FIG_DIR / "fig3_bytes_vs_load.png", dpi=200)
    plt.close(fig)

    print(f"Generated 3 causal-sim figures in {FIG_DIR}")


if __name__ == "__main__":
    main()
