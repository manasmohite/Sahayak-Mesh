"""Controlled paired evaluation runner for PAAR vs DTN baselines."""
from __future__ import annotations

import csv
from dataclasses import asdict
import json
from pathlib import Path
import subprocess
from typing import Dict, List, Tuple

import numpy as np

from eval.routing.policies import ALL_POLICIES
from eval.routing.simulator import RunMetrics, simulate_policy
from eval.routing.trace_generator import SimConfig, generate_trace

ROOT = Path(__file__).resolve().parents[2]
RAW_DIR = ROOT / "eval" / "raw"
PROC_DIR = ROOT / "eval" / "processed"
MANIFEST_DIR = ROOT / "eval" / "manifests"

DEV_SEEDS = [9001, 9002, 9003, 9004, 9005]
HELD_OUT_SEEDS = [2000 + i for i in range(20)]


def _git_commit() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT).decode().strip()
    except Exception:
        return "unknown"


def _bootstrap_ci(diffs: np.ndarray, n_boot: int = 2000, seed: int = 42) -> Tuple[float, float, float]:
    rng = np.random.default_rng(seed)
    mean = float(np.mean(diffs))
    if len(diffs) < 2:
        return mean, mean, mean
    boots = np.empty(n_boot, dtype=float)
    n = len(diffs)
    for b in range(n_boot):
        idx = rng.integers(0, n, size=n)
        boots[b] = float(np.mean(diffs[idx]))
    lo, hi = np.percentile(boots, [2.5, 97.5])
    return mean, float(lo), float(hi)


def build_scenarios(tuned_L: int) -> List[Tuple[str, dict]]:
    base = dict(
        num_nodes=25,
        sim_duration_sec=3600,
        contact_density="moderate",
        buffer_capacity=20,
        link_bytes_per_contact=4096,
        num_requests=40,
        revision_rate=0.20,
        initial_spray_L=tuned_L,
    )
    scenarios = [
        ("reference", dict(base)),
        # OFAT: node count
        ("nodes_10", dict(base, num_nodes=10, num_requests=25)),
        ("nodes_50", dict(base, num_nodes=50, num_requests=65)),
        ("nodes_100", dict(base, num_nodes=100, num_requests=100)),
        # OFAT: contact density
        ("density_sparse", dict(base, contact_density="sparse")),
        ("density_dense", dict(base, contact_density="dense")),
        # OFAT: buffer capacity
        ("buffer_small", dict(base, buffer_capacity=10)),
        ("buffer_large", dict(base, buffer_capacity=60)),
        # OFAT: revision rate
        ("rev_00", dict(base, revision_rate=0.00)),
        ("rev_40", dict(base, revision_rate=0.40)),
        # Combined stress condition
        ("stress_combined", dict(base, num_nodes=50, contact_density="sparse", buffer_capacity=10, revision_rate=0.40, num_requests=70)),
    ]
    return scenarios


def run_dev_tuning() -> Tuple[int, List[dict]]:
    rows = []
    best_L = 4
    best_score = -1.0
    for L in (2, 4, 8):
        crit_vals = []
        avail_vals = []
        bytes_vals = []
        for s in DEV_SEEDS:
            cfg = SimConfig(scenario_name=f"dev_L{L}", initial_spray_L=L, seed=s)
            trace = generate_trace(cfg)
            m, _ = simulate_policy(trace, "PAAR")
            crit_vals.append(m.critical_deadline_delivery)
            avail_vals.append(m.current_version_availability)
            if m.bytes_per_current_report is not None:
                bytes_vals.append(m.bytes_per_current_report)
        mean_crit = float(np.mean(crit_vals))
        mean_avail = float(np.mean(avail_vals))
        mean_bpr = float(np.mean(bytes_vals)) if bytes_vals else None
        rows.append({
            "initial_spray_L": L,
            "num_dev_seeds": len(DEV_SEEDS),
            "mean_critical_deadline_delivery": round(mean_crit, 4),
            "mean_current_version_availability": round(mean_avail, 4),
            "mean_bytes_per_current_report": round(mean_bpr, 1) if mean_bpr is not None else "",
        })
        score = 0.5 * mean_crit + 0.5 * mean_avail
        if score > best_score:
            best_score = score
            best_L = L
    return best_L, rows


def main() -> None:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    PROC_DIR.mkdir(parents=True, exist_ok=True)
    MANIFEST_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Tune L on separate dev seeds
    tuned_L, dev_rows = run_dev_tuning()
    dev_csv = PROC_DIR / "dev_tuning_L.csv"
    with dev_csv.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(dev_rows[0].keys()))
        w.writeheader()
        w.writerows(dev_rows)
    print(f"[DEV TUNING] Selected L={tuned_L} -> {dev_csv}")

    # 2. Freeze scenarios & run paired held-out evaluation
    scenarios = build_scenarios(tuned_L)
    all_runs: List[RunMetrics] = []
    sample_events: List[dict] = []

    for scen_name, kwargs in scenarios:
        for seed in HELD_OUT_SEEDS:
            cfg = SimConfig(scenario_name=scen_name, seed=seed, **kwargs)
            trace = generate_trace(cfg)
            for pol in ALL_POLICIES:
                rec_ev = (scen_name == "reference" and seed == HELD_OUT_SEEDS[0] and pol in ("PAAR", "EPIDEMIC"))
                m, evs = simulate_policy(trace, pol, record_events=rec_ev)
                assert m.tokens_conserved_ok, f"Token conservation violated: {scen_name} {pol} seed={seed}"
                all_runs.append(m)
                if evs:
                    sample_events.extend(evs)

    # 3. Write raw CSV & JSONL
    runs_csv = RAW_DIR / "routing_runs.csv"
    fieldnames = list(asdict(all_runs[0]).keys())
    with runs_csv.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        for r in all_runs:
            w.writerow(asdict(r))

    events_jsonl = RAW_DIR / "routing_events.jsonl"
    with events_jsonl.open("w") as f:
        for ev in sample_events:
            f.write(json.dumps(ev) + "\n")

    # 4. Aggregate summary per (scenario, policy)
    summary_rows = []
    by_key: Dict[Tuple[str, str], List[RunMetrics]] = {}
    for r in all_runs:
        by_key.setdefault((r.scenario_name, r.policy), []).append(r)

    for (scen, pol), items in sorted(by_key.items()):
        crit_m, crit_lo, crit_hi = _bootstrap_ci(np.array([x.critical_deadline_delivery for x in items]))
        avail_m, avail_lo, avail_hi = _bootstrap_ci(np.array([x.current_version_availability for x in items]))
        rout_m, _, _ = _bootstrap_ci(np.array([x.routine_deadline_delivery for x in items]))
        dup_m, _, _ = _bootstrap_ci(np.array([x.duplicate_or_stale_forward_rate for x in items]))
        bpr_vals = [x.bytes_per_current_report for x in items if x.bytes_per_current_report is not None]
        p50_vals = [x.p50_latency_sec for x in items if x.p50_latency_sec is not None]
        p95_vals = [x.p95_latency_sec for x in items if x.p95_latency_sec is not None]
        summary_rows.append({
            "scenario_name": scen,
            "policy": pol,
            "n_seeds": len(items),
            "critical_deadline_mean": round(crit_m, 4),
            "critical_deadline_ci_lo": round(crit_lo, 4),
            "critical_deadline_ci_hi": round(crit_hi, 4),
            "current_avail_mean": round(avail_m, 4),
            "current_avail_ci_lo": round(avail_lo, 4),
            "current_avail_ci_hi": round(avail_hi, 4),
            "routine_deadline_mean": round(rout_m, 4),
            "dup_or_stale_fwd_rate_mean": round(dup_m, 4),
            "total_bytes_mean": round(float(np.mean([x.total_bytes for x in items])), 1),
            "bytes_per_current_mean": round(float(np.mean(bpr_vals)), 1) if bpr_vals else "",
            "zero_current_count": sum(x.zero_current_flag for x in items),
            "p50_latency_mean": round(float(np.mean(p50_vals)), 1) if p50_vals else "",
            "p95_latency_mean": round(float(np.mean(p95_vals)), 1) if p95_vals else "",
            "max_buffer_mean": round(float(np.mean([x.max_buffer_used for x in items])), 2),
            "all_tokens_conserved": all(x.tokens_conserved_ok for x in items),
        })

    summary_csv = PROC_DIR / "routing_summary.csv"
    with summary_csv.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(summary_rows[0].keys()))
        w.writeheader()
        w.writerows(summary_rows)

    # 5. Paired comparisons (PAAR - baseline) with trace-level 95% bootstrap CIs
    paired_rows = []
    for scen, _ in scenarios:
        paar_map = {r.seed: r for r in by_key[(scen, "PAAR")]}
        for baseline in ALL_POLICIES:
            if baseline == "PAAR":
                continue
            base_map = {r.seed: r for r in by_key[(scen, baseline)]}
            seeds = sorted(paar_map.keys())
            d_crit = np.array([paar_map[s].critical_deadline_delivery - base_map[s].critical_deadline_delivery for s in seeds])
            d_avail = np.array([paar_map[s].current_version_availability - base_map[s].current_version_availability for s in seeds])
            d_bytes = np.array([paar_map[s].total_bytes - base_map[s].total_bytes for s in seeds])
            cm, clo, chi = _bootstrap_ci(d_crit)
            am, alo, ahi = _bootstrap_ci(d_avail)
            bm, blo, bhi = _bootstrap_ci(d_bytes)
            paired_rows.append({
                "scenario_name": scen,
                "comparison": f"PAAR - {baseline}",
                "n_pairs": len(seeds),
                "diff_critical_mean": round(cm, 4),
                "diff_critical_ci_lo": round(clo, 4),
                "diff_critical_ci_hi": round(chi, 4),
                "diff_avail_mean": round(am, 4),
                "diff_avail_ci_lo": round(alo, 4),
                "diff_avail_ci_hi": round(ahi, 4),
                "diff_total_bytes_mean": round(bm, 1),
                "diff_total_bytes_ci_lo": round(blo, 1),
                "diff_total_bytes_ci_hi": round(bhi, 1),
            })

    paired_csv = PROC_DIR / "paired_comparisons.csv"
    with paired_csv.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(paired_rows[0].keys()))
        w.writeheader()
        w.writerows(paired_rows)

    # 6. Write reproducible manifest
    manifest = {
        "run_id": "paar-sim-heldout-2026-12-29",
        "commit": _git_commit(),
        "provenance": "SYNTHETIC_SIMULATOR_ONLY (not physical Android trial data)",
        "method": "Discrete-event DTN simulator; paired traces across all 6 policies; 95% trace-level bootstrap CI (2000 resamples)",
        "dev_seeds": DEV_SEEDS,
        "held_out_seeds": HELD_OUT_SEEDS,
        "tuned_initial_spray_L": tuned_L,
        "utility_weights": {"urgency_P": 0.5, "correction_or_cancel_C": 0.3, "age_A": 0.2},
        "policies": list(ALL_POLICIES),
        "scenarios": [s for s, _ in scenarios],
        "total_runs": len(all_runs),
        "outputs": {
            "raw_runs": str(runs_csv.relative_to(ROOT)),
            "sample_events": str(events_jsonl.relative_to(ROOT)),
            "summary": str(summary_csv.relative_to(ROOT)),
            "paired_comparisons": str(paired_csv.relative_to(ROOT)),
            "dev_tuning": str(dev_csv.relative_to(ROOT)),
        },
    }
    manifest_path = MANIFEST_DIR / "paar_eval_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"[HELD-OUT] Completed {len(all_runs)} runs -> {summary_csv}")
    print(f"[PAIRED]   Wrote {len(paired_rows)} comparisons -> {paired_csv}")
    print(f"[MANIFEST] Wrote {manifest_path}")


if __name__ == "__main__":
    main()
