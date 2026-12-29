"""Controlled paired evaluation runner for PAAR vs DTN baselines.

Pre-declared protocol:
- Primary metrics:
  1. current_version_availability
  2. critical_deadline_delivery
- Secondary efficiency metrics:
  - stale_revision_vs_gen_rate (true stale forwards vs latest generated revision at send time)
  - total_bytes (raw bytes incl. control overhead — always reported alongside ratio!)
  - bytes_per_current_report (undefined when current_keys_delivered == 0)
- Primary comparison baseline: BINARY_SPRAY_WAIT
- Additional baselines/ablations: DIRECT, EPIDEMIC, PROPHET, MAXPROP, PRIORITY_ONLY, REVISION_ONLY
- Multiple-comparison correction: Holm-Bonferroni step-down over all 11 scenarios.
- Threat model: cooperating trusted relays; NO authenticated/encrypted claim in sim.
"""
from __future__ import annotations

import argparse
import csv
from dataclasses import asdict
import json
from pathlib import Path
import subprocess
from typing import Dict, List, Optional, Tuple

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

CANDIDATE_L = (2, 4, 8, 16)
CANDIDATE_WEIGHTS = (
    (0.5, 0.3, 0.2),
    (0.7, 0.2, 0.1),
    (0.3, 0.5, 0.2),
    (0.4, 0.2, 0.4),
)

PRIMARY_BASELINE = "BINARY_SPRAY_WAIT"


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
    n = len(diffs)
    boots = np.empty(n_boot, dtype=float)
    for b in range(n_boot):
        idx = rng.integers(0, n, size=n)
        boots[b] = float(np.mean(diffs[idx]))
    lo, hi = np.percentile(boots, [2.5, 97.5])
    return mean, float(lo), float(hi)


def _paired_sign_flip_p(diffs: np.ndarray, n_perm: int = 10000, seed: int = 1234) -> float:
    """Two-sided paired permutation (sign-flip) p-value with add-one smoothing."""
    observed = abs(float(np.mean(diffs)))
    if observed == 0.0:
        return 1.0
    rng = np.random.default_rng(seed)
    signs = rng.choice([-1.0, 1.0], size=(n_perm, len(diffs)))
    perm_means = np.abs(np.mean(signs * diffs[None, :], axis=1))
    exceed = int(np.sum(perm_means >= observed - 1e-12))
    return (exceed + 1) / (n_perm + 1)


def _holm_bonferroni(p_values: List[float]) -> List[float]:
    m = len(p_values)
    order = sorted(range(m), key=lambda i: p_values[i])
    adjusted = [0.0] * m
    running_max = 0.0
    for rank, idx in enumerate(order):
        val = (m - rank) * p_values[idx]
        running_max = max(running_max, val)
        adjusted[idx] = min(1.0, running_max)
    return adjusted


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
    return [
        ("reference", dict(base)),
        ("nodes_10", dict(base, num_nodes=10, num_requests=25)),
        ("nodes_50", dict(base, num_nodes=50, num_requests=65)),
        ("nodes_100", dict(base, num_nodes=100, num_requests=100)),
        ("density_sparse", dict(base, contact_density="sparse")),
        ("density_dense", dict(base, contact_density="dense")),
        ("buffer_small", dict(base, buffer_capacity=10)),
        ("buffer_large", dict(base, buffer_capacity=60)),
        ("rev_00", dict(base, revision_rate=0.00)),
        ("rev_40", dict(base, revision_rate=0.40)),
        ("stress_combined", dict(base, num_nodes=50, contact_density="sparse", buffer_capacity=10, revision_rate=0.40, num_requests=70)),
    ]


def run_dev_tuning() -> Tuple[int, Tuple[float, float, float], List[dict]]:
    rows = []
    # Stage 1: tune L with default balanced weights (0.5, 0.3, 0.2)
    best_L = 8
    best_score_L = -1.0
    for L in CANDIDATE_L:
        crit_vals, avail_vals, stale_vals, bytes_vals = [], [], [], []
        for s in DEV_SEEDS:
            cfg = SimConfig(scenario_name=f"dev_L{L}", initial_spray_L=L, seed=s)
            trace = generate_trace(cfg)
            m, _ = simulate_policy(trace, "PAAR", utility_weights=(0.5, 0.3, 0.2))
            crit_vals.append(m.critical_deadline_delivery)
            avail_vals.append(m.current_version_availability)
            if m.stale_revision_vs_gen_rate is not None:
                stale_vals.append(m.stale_revision_vs_gen_rate)
            bytes_vals.append(m.total_bytes)
        mc = float(np.mean(crit_vals))
        ma = float(np.mean(avail_vals))
        ms = float(np.mean(stale_vals)) if stale_vals else 0.0
        mb = float(np.mean(bytes_vals))
        rows.append({
            "stage": "tune_L",
            "initial_spray_L": L,
            "weights": "0.5/0.3/0.2",
            "num_dev_seeds": len(DEV_SEEDS),
            "mean_critical_deadline_delivery": round(mc, 4),
            "mean_current_version_availability": round(ma, 4),
            "mean_stale_rev_vs_gen_rate": round(ms, 4),
            "mean_total_bytes": round(mb, 1),
        })
        score = 0.5 * mc + 0.5 * ma
        if score > best_score_L:
            best_score_L = score
            best_L = L

    # Stage 2: tune utility weights at selected best_L on the same dev seeds
    best_w = (0.5, 0.3, 0.2)
    best_score_w = -1.0
    for w in CANDIDATE_WEIGHTS:
        crit_vals, avail_vals, stale_vals, bytes_vals = [], [], [], []
        for s in DEV_SEEDS:
            cfg = SimConfig(scenario_name=f"dev_w_{w[0]}_{w[1]}_{w[2]}", initial_spray_L=best_L, seed=s)
            trace = generate_trace(cfg)
            m, _ = simulate_policy(trace, "PAAR", utility_weights=w)
            crit_vals.append(m.critical_deadline_delivery)
            avail_vals.append(m.current_version_availability)
            if m.stale_revision_vs_gen_rate is not None:
                stale_vals.append(m.stale_revision_vs_gen_rate)
            bytes_vals.append(m.total_bytes)
        mc = float(np.mean(crit_vals))
        ma = float(np.mean(avail_vals))
        ms = float(np.mean(stale_vals)) if stale_vals else 0.0
        mb = float(np.mean(bytes_vals))
        rows.append({
            "stage": "tune_weights",
            "initial_spray_L": best_L,
            "weights": f"{w[0]}/{w[1]}/{w[2]}",
            "num_dev_seeds": len(DEV_SEEDS),
            "mean_critical_deadline_delivery": round(mc, 4),
            "mean_current_version_availability": round(ma, 4),
            "mean_stale_rev_vs_gen_rate": round(ms, 4),
            "mean_total_bytes": round(mb, 1),
        })
        score = 0.5 * mc + 0.5 * ma
        if score > best_score_w:
            best_score_w = score
            best_w = w

    return best_L, best_w, rows


def _opt_float(val: str) -> Optional[float]:
    return None if val in ("", "None", None) else float(val)


def aggregate_from_raw_csv(runs_csv: Path) -> Tuple[List[dict], List[dict], List[dict]]:
    """Regenerates ALL summary and Holm-corrected paired tables strictly from raw CSV."""
    rows: List[dict] = []
    with runs_csv.open() as f:
        for r in csv.DictReader(f):
            rows.append(r)

    by_key: Dict[Tuple[str, str], List[dict]] = {}
    scenarios_seen: List[str] = []
    for r in rows:
        scen = r["scenario_name"]
        if scen not in scenarios_seen:
            scenarios_seen.append(scen)
        by_key.setdefault((scen, r["policy"]), []).append(r)

    # 1. Per-(scenario, policy) summary
    summary_rows = []
    for (scen, pol), items in sorted(by_key.items()):
        cm, clo, chi = _bootstrap_ci(np.array([float(x["critical_deadline_delivery"]) for x in items]))
        am, alo, ahi = _bootstrap_ci(np.array([float(x["current_version_availability"]) for x in items]))
        rm, _, _ = _bootstrap_ci(np.array([float(x["routine_deadline_delivery"]) for x in items]))
        stale_vals = [_opt_float(x["stale_revision_vs_gen_rate"]) for x in items]
        stale_clean = [v for v in stale_vals if v is not None]
        post_ack_vals = [_opt_float(x["post_hq_ack_rate"]) for x in items]
        post_ack_clean = [v for v in post_ack_vals if v is not None]
        bpr_clean = [v for v in (_opt_float(x["bytes_per_current_report"]) for x in items) if v is not None]
        p50_clean = [v for v in (_opt_float(x["p50_latency_sec"]) for x in items) if v is not None]
        p95_clean = [v for v in (_opt_float(x["p95_latency_sec"]) for x in items) if v is not None]
        tot_b = np.array([float(x["total_bytes"]) for x in items])
        summary_rows.append({
            "scenario_name": scen,
            "policy": pol,
            "n_seeds": len(items),
            "critical_deadline_mean": round(cm, 4),
            "critical_deadline_ci_lo": round(clo, 4),
            "critical_deadline_ci_hi": round(chi, 4),
            "current_avail_mean": round(am, 4),
            "current_avail_ci_lo": round(alo, 4),
            "current_avail_ci_hi": round(ahi, 4),
            "routine_deadline_mean": round(rm, 4),
            "stale_rev_vs_gen_rate_mean": round(float(np.mean(stale_clean)), 4) if stale_clean else "",
            "stale_recv_hw_fwd_mean": round(float(np.mean([float(x["stale_recv_hw_forwards"]) for x in items])), 2),
            "post_hq_ack_rate_mean": round(float(np.mean(post_ack_clean)), 4) if post_ack_clean else "",
            "suppressed_sender_mean": round(float(np.mean([float(x["suppressed_skips_sender"]) for x in items])), 2),
            "suppressed_recv_hw_mean": round(float(np.mean([float(x["suppressed_skips_recv_hw"]) for x in items])), 2),
            "dup_msg_fwd_mean": round(float(np.mean([float(x["duplicate_msg_forwards"]) for x in items])), 2),
            "total_forwards_mean": round(float(np.mean([float(x["total_forwards"]) for x in items])), 2),
            "total_bytes_mean": round(float(np.mean(tot_b)), 1),
            "data_bytes_mean": round(float(np.mean([float(x["data_bytes"]) for x in items])), 1),
            "control_bytes_mean": round(float(np.mean([float(x["control_bytes"]) for x in items])), 1),
            "bytes_per_current_mean": round(float(np.mean(bpr_clean)), 1) if bpr_clean else "",
            "zero_current_count": sum(int(x["zero_current_flag"]) for x in items),
            "p50_latency_mean": round(float(np.mean(p50_clean)), 1) if p50_clean else "",
            "p95_latency_mean": round(float(np.mean(p95_clean)), 1) if p95_clean else "",
            "max_buffer_mean": round(float(np.mean([float(x["max_buffer_used"]) for x in items])), 2),
            "all_tokens_conserved": all(str(x["tokens_conserved_ok"]).lower() == "true" for x in items),
        })

    # 2. Full paired comparisons (PAAR - baseline across ALL baselines and ALL 11 scenarios)
    paired_rows = []
    for scen in scenarios_seen:
        paar_map = {int(r["seed"]): r for r in by_key[(scen, "PAAR")]}
        for baseline in ALL_POLICIES:
            if baseline == "PAAR":
                continue
            base_map = {int(r["seed"]): r for r in by_key[(scen, baseline)]}
            seeds = sorted(paar_map.keys())
            d_crit = np.array([float(paar_map[s]["critical_deadline_delivery"]) - float(base_map[s]["critical_deadline_delivery"]) for s in seeds])
            d_avail = np.array([float(paar_map[s]["current_version_availability"]) - float(base_map[s]["current_version_availability"]) for s in seeds])
            d_bytes = np.array([float(paar_map[s]["total_bytes"]) - float(base_map[s]["total_bytes"]) for s in seeds])
            d_stale_pairs = [
                (_opt_float(paar_map[s]["stale_revision_vs_gen_rate"]) - _opt_float(base_map[s]["stale_revision_vs_gen_rate"]))
                for s in seeds
                if _opt_float(paar_map[s]["stale_revision_vs_gen_rate"]) is not None
                and _opt_float(base_map[s]["stale_revision_vs_gen_rate"]) is not None
            ]
            d_stale = np.array(d_stale_pairs) if d_stale_pairs else np.array([0.0])

            cm, clo, chi = _bootstrap_ci(d_crit)
            am, alo, ahi = _bootstrap_ci(d_avail)
            bm, blo, bhi = _bootstrap_ci(d_bytes)
            sm, slo, shi = _bootstrap_ci(d_stale)
            paired_rows.append({
                "scenario_name": scen,
                "comparison": f"PAAR - {baseline}",
                "n_pairs": len(seeds),
                "diff_critical_mean": round(cm, 4),
                "diff_critical_ci_lo": round(clo, 4),
                "diff_critical_ci_hi": round(chi, 4),
                "p_raw_critical": round(_paired_sign_flip_p(d_crit), 6),
                "diff_avail_mean": round(am, 4),
                "diff_avail_ci_lo": round(alo, 4),
                "diff_avail_ci_hi": round(ahi, 4),
                "p_raw_avail": round(_paired_sign_flip_p(d_avail), 6),
                "diff_stale_rate_mean": round(sm, 4),
                "diff_stale_rate_ci_lo": round(slo, 4),
                "diff_stale_rate_ci_hi": round(shi, 4),
                "p_raw_stale_rate": round(_paired_sign_flip_p(d_stale), 6),
                "diff_total_bytes_mean": round(bm, 1),
                "diff_total_bytes_ci_lo": round(blo, 1),
                "diff_total_bytes_ci_hi": round(bhi, 1),
            })

    # 3. Primary hypothesis family with Holm-Bonferroni correction across ALL 11 scenarios:
    #    PAAR vs BINARY_SPRAY_WAIT (primary baseline)
    primary_rows = [dict(r) for r in paired_rows if r["comparison"] == f"PAAR - {PRIMARY_BASELINE}"]
    for metric_key in ("critical", "avail", "stale_rate"):
        raw_ps = [float(r[f"p_raw_{metric_key}"]) for r in primary_rows]
        adj_ps = _holm_bonferroni(raw_ps)
        for r, ap in zip(primary_rows, adj_ps):
            r[f"p_holm_{metric_key}"] = round(ap, 6)
            r[f"sig_holm_0_05_{metric_key}"] = ap < 0.05

    return summary_rows, paired_rows, primary_rows


def write_tables(summary_rows: List[dict], paired_rows: List[dict], primary_rows: List[dict]) -> None:
    PROC_DIR.mkdir(parents=True, exist_ok=True)
    for path, rows in (
        (PROC_DIR / "routing_summary.csv", summary_rows),
        (PROC_DIR / "paired_comparisons.csv", paired_rows),
        (PROC_DIR / "primary_holm_comparisons.csv", primary_rows),
    ):
        with path.open("w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--aggregate-only", action="store_true", help="Regenerate all summary/Holm tables strictly from eval/raw/routing_runs.csv")
    args = parser.parse_args()

    RAW_DIR.mkdir(parents=True, exist_ok=True)
    PROC_DIR.mkdir(parents=True, exist_ok=True)
    MANIFEST_DIR.mkdir(parents=True, exist_ok=True)

    runs_csv = RAW_DIR / "routing_runs.csv"
    if args.aggregate_only:
        summary_rows, paired_rows, primary_rows = aggregate_from_raw_csv(runs_csv)
        write_tables(summary_rows, paired_rows, primary_rows)
        print(f"[AGGREGATE-ONLY] Regenerated tables from {runs_csv}")
        return

    # 1. Dev tuning (L in {2,4,8,16} + utility weights) on separate dev seeds
    tuned_L, tuned_w, dev_rows = run_dev_tuning()
    dev_csv = PROC_DIR / "dev_tuning_L.csv"
    with dev_csv.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(dev_rows[0].keys()))
        w.writeheader()
        w.writerows(dev_rows)
    print(f"[DEV TUNING] Selected L={tuned_L}, weights={tuned_w} -> {dev_csv}")

    # 2. Freeze scenarios & run paired held-out evaluation across ALL 8 policies
    scenarios = build_scenarios(tuned_L)
    all_runs: List[RunMetrics] = []
    sample_events: List[dict] = []

    for scen_name, kwargs in scenarios:
        for seed in HELD_OUT_SEEDS:
            cfg = SimConfig(scenario_name=scen_name, seed=seed, **kwargs)
            trace = generate_trace(cfg)
            for pol in ALL_POLICIES:
                rec_ev = (scen_name == "reference" and seed == HELD_OUT_SEEDS[0] and pol in ("PAAR", "BINARY_SPRAY_WAIT", "EPIDEMIC"))
                m, evs = simulate_policy(trace, pol, record_events=rec_ev, utility_weights=tuned_w)
                assert m.tokens_conserved_ok, f"Token conservation violated: {scen_name} {pol} seed={seed}"
                all_runs.append(m)
                if evs:
                    sample_events.extend(evs)

    # 3. Write raw CSV & JSONL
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

    # 4. Aggregate strictly FROM the raw CSV just written (proves table <-> raw consistency!)
    summary_rows, paired_rows, primary_rows = aggregate_from_raw_csv(runs_csv)
    write_tables(summary_rows, paired_rows, primary_rows)

    # 5. Reproducible manifest
    manifest = {
        "run_id": "paar-sim-heldout-v2-2026-12-29",
        "commit": _git_commit(),
        "provenance": "SYNTHETIC_SIMULATOR_ONLY (cooperating trusted relays; NOT physical Android trial data)",
        "threat_model": "Cooperating trusted relays; unverified malicious relay could forge a CANCEL tombstone.",
        "primary_metrics": ["current_version_availability", "critical_deadline_delivery"],
        "secondary_efficiency_metrics": ["stale_revision_vs_gen_rate", "total_bytes", "bytes_per_current_report"],
        "primary_baseline": PRIMARY_BASELINE,
        "multiple_comparison_correction": "Holm-Bonferroni step-down across all 11 scenarios (two-sided paired sign-flip permutation, 10,000 resamples)",
        "dev_seeds": DEV_SEEDS,
        "held_out_seeds": HELD_OUT_SEEDS,
        "tuned_initial_spray_L": tuned_L,
        "tuned_utility_weights": {"urgency_P": tuned_w[0], "correction_or_cancel_C": tuned_w[1], "age_A": tuned_w[2]},
        "policies": list(ALL_POLICIES),
        "scenarios": [s for s, _ in scenarios],
        "total_runs": len(all_runs),
        "outputs": {
            "raw_runs": str(runs_csv.relative_to(ROOT)),
            "sample_events": str(events_jsonl.relative_to(ROOT)),
            "summary": "eval/processed/routing_summary.csv",
            "paired_comparisons": "eval/processed/paired_comparisons.csv",
            "primary_holm": "eval/processed/primary_holm_comparisons.csv",
            "dev_tuning": "eval/processed/dev_tuning_L.csv",
        },
    }
    manifest_path = MANIFEST_DIR / "paar_eval_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"[HELD-OUT] Completed {len(all_runs)} runs -> {runs_csv}")
    print(f"[SUMMARY]  Wrote {len(summary_rows)} rows, {len(paired_rows)} paired rows, {len(primary_rows)} Holm-adjusted primary rows")
    print(f"[MANIFEST] Wrote {manifest_path}")


if __name__ == "__main__":
    main()
