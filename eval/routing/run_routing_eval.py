"""Final causal, metadata-accounted, fresh-seed evaluation runner for PAAR (ICTIS 2027).

Protocol frozen before inspecting fresh confirmation seeds 3000-3019:
- Contact timing: Option 1 (causal completion-based atomic exchange at contact end_ts)
- Primary metrics:
    1. current_version_availability
    2. critical_deadline_delivery
- Primary comparison baseline: BINARY_SPRAY_WAIT
- Targeted ablations/competitors: PRIORITY_ONLY, REVISION_ONLY, LATEST_EDF_SPRAY
- Additional baselines: DIRECT, EPIDEMIC, PROPHET (simplified), MAXPROP (simplified)
- Dev tuning seeds: 9001-9005 (independent per-method L in {2, 4, 8, 16, 32}; weights for utility methods)
- Fresh confirmation seeds: 3000-3019 (disjoint from historical 2000-2019!)
- Total confirmation runs: 9 policies x 11 scenarios x 20 seeds = 1,980 runs
- Multiplicity: Holm-Bonferroni per metric (11 tests) AND joint primary family (22 tests)
"""
from __future__ import annotations

import argparse
import csv
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import subprocess
from typing import Dict, List, Optional, Tuple

import numpy as np

from eval.routing.policies import ALL_POLICIES, POLICY_SPECS
from eval.routing.simulator import RunMetrics, simulate_policy
from eval.routing.trace_generator import SimConfig, generate_trace

ROOT = Path(__file__).resolve().parents[2]
RAW_DIR = ROOT / "eval" / "raw"
PROC_DIR = ROOT / "eval" / "processed"
MANIFEST_DIR = ROOT / "eval" / "manifests"
VERIF_DIR = ROOT / "eval" / "verification"

DEV_SEEDS = [9001, 9002, 9003, 9004, 9005]
CONFIRMATION_SEEDS = [3000 + i for i in range(20)]  # Fresh, disjoint from historical 2000-2019!

CANDIDATE_L = (2, 4, 8, 16, 32)
CANDIDATE_WEIGHTS = (
    (0.5, 0.3, 0.2),
    (0.7, 0.2, 0.1),
    (0.3, 0.5, 0.2),
    (0.4, 0.2, 0.4),
)

SPRAY_POLICIES = [p for p in ALL_POLICIES if POLICY_SPECS[p].use_spray_tokens]
PRIMARY_BASELINE = "BINARY_SPRAY_WAIT"


def _git_commit() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT).decode().strip()
    except Exception:
        return "unknown"


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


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


def build_scenarios() -> List[Tuple[str, dict]]:
    base = dict(
        num_nodes=25,
        sim_duration_sec=3600,
        contact_density="moderate",
        buffer_capacity=20,
        link_bytes_per_contact=4096,
        num_requests=40,
        revision_rate=0.20,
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


def run_per_method_dev_tuning() -> Tuple[Dict[str, int], Dict[str, Tuple[float, float, float]], List[dict]]:
    rows: List[dict] = []
    tuned_L_map: Dict[str, int] = {}
    tuned_w_map: Dict[str, Tuple[float, float, float]] = {}

    for pol in SPRAY_POLICIES:
        best_L = 8
        best_score_L = -1.0
        for L in CANDIDATE_L:
            crit_vals, avail_vals, stale_vals, bytes_vals = [], [], [], []
            for s in DEV_SEEDS:
                cfg = SimConfig(scenario_name=f"dev_{pol}_L{L}", initial_spray_L=L, seed=s)
                trace = generate_trace(cfg)
                m, _ = simulate_policy(trace, pol, utility_weights=(0.5, 0.3, 0.2))
                assert m.causality_violations == 0 and m.tokens_conserved_ok
                crit_vals.append(m.critical_deadline_delivery)
                avail_vals.append(m.current_version_availability)
                if m.stale_revision_vs_gen_rate is not None:
                    stale_vals.append(m.stale_revision_vs_gen_rate)
                bytes_vals.append(m.total_bytes)
            mc, ma = float(np.mean(crit_vals)), float(np.mean(avail_vals))
            ms = float(np.mean(stale_vals)) if stale_vals else 0.0
            mb = float(np.mean(bytes_vals))
            score = 0.5 * mc + 0.5 * ma
            rows.append({
                "stage": "tune_L",
                "policy": pol,
                "initial_spray_L": L,
                "weights": "0.5/0.3/0.2",
                "num_dev_seeds": len(DEV_SEEDS),
                "mean_critical": round(mc, 4),
                "mean_availability": round(ma, 4),
                "dev_score": round(score, 4),
                "mean_stale_rev_rate": round(ms, 4),
                "mean_total_bytes": round(mb, 1),
            })
            if score > best_score_L + 1e-12:
                best_score_L = score
                best_L = L
        tuned_L_map[pol] = best_L

        if POLICY_SPECS[pol].use_priority_ranking:
            best_w = (0.5, 0.3, 0.2)
            best_score_w = -1.0
            for w in CANDIDATE_WEIGHTS:
                crit_vals, avail_vals, stale_vals, bytes_vals = [], [], [], []
                for s in DEV_SEEDS:
                    cfg = SimConfig(scenario_name=f"dev_{pol}_w", initial_spray_L=best_L, seed=s)
                    trace = generate_trace(cfg)
                    m, _ = simulate_policy(trace, pol, utility_weights=w)
                    assert m.causality_violations == 0 and m.tokens_conserved_ok
                    crit_vals.append(m.critical_deadline_delivery)
                    avail_vals.append(m.current_version_availability)
                    if m.stale_revision_vs_gen_rate is not None:
                        stale_vals.append(m.stale_revision_vs_gen_rate)
                    bytes_vals.append(m.total_bytes)
                mc, ma = float(np.mean(crit_vals)), float(np.mean(avail_vals))
                ms = float(np.mean(stale_vals)) if stale_vals else 0.0
                mb = float(np.mean(bytes_vals))
                score = 0.5 * mc + 0.5 * ma
                rows.append({
                    "stage": "tune_weights",
                    "policy": pol,
                    "initial_spray_L": best_L,
                    "weights": f"{w[0]}/{w[1]}/{w[2]}",
                    "num_dev_seeds": len(DEV_SEEDS),
                    "mean_critical": round(mc, 4),
                    "mean_availability": round(ma, 4),
                    "dev_score": round(score, 4),
                    "mean_stale_rev_rate": round(ms, 4),
                    "mean_total_bytes": round(mb, 1),
                })
                if score > best_score_w + 1e-12:
                    best_score_w = score
                    best_w = w
            tuned_w_map[pol] = best_w
        else:
            tuned_w_map[pol] = (0.5, 0.3, 0.2)

    return tuned_L_map, tuned_w_map, rows


def _opt_float(val: str) -> Optional[float]:
    return None if val in ("", "None", None) else float(val)


def aggregate_from_raw_csv(runs_csv: Path) -> Tuple[List[dict], List[dict], List[dict]]:
    rows: List[dict] = list(csv.DictReader(runs_csv.open()))
    by_key: Dict[Tuple[str, str], List[dict]] = {}
    scenarios_seen: List[str] = []
    for r in rows:
        scen = r["scenario_name"]
        if scen not in scenarios_seen:
            scenarios_seen.append(scen)
        by_key.setdefault((scen, r["policy"]), []).append(r)

    summary_rows = []
    for (scen, pol), items in sorted(by_key.items()):
        cm, clo, chi = _bootstrap_ci(np.array([float(x["critical_deadline_delivery"]) for x in items]))
        am, alo, ahi = _bootstrap_ci(np.array([float(x["current_version_availability"]) for x in items]))
        rm, _, _ = _bootstrap_ci(np.array([float(x["routine_deadline_delivery"]) for x in items]))
        stale_clean = [v for v in (_opt_float(x["stale_revision_vs_gen_rate"]) for x in items) if v is not None]
        post_ack_clean = [v for v in (_opt_float(x["post_hq_ack_rate"]) for x in items) if v is not None]
        cancel_clean = [v for v in (_opt_float(x["cancel_timely_delivery"]) for x in items) if v is not None]
        inapp_clean = [v for v in (_opt_float(x["inapplicable_critical_rate"]) for x in items) if v is not None]
        bpr_clean = [v for v in (_opt_float(x["bytes_per_current_report"]) for x in items) if v is not None]
        p50_clean = [v for v in (_opt_float(x["p50_latency_sec"]) for x in items) if v is not None]
        p95_clean = [v for v in (_opt_float(x["p95_latency_sec"]) for x in items) if v is not None]
        summary_rows.append({
            "scenario_name": scen,
            "policy": pol,
            "initial_spray_L": items[0]["initial_spray_L"],
            "n_seeds": len(items),
            "critical_deadline_mean": round(cm, 4),
            "critical_deadline_ci_lo": round(clo, 4),
            "critical_deadline_ci_hi": round(chi, 4),
            "current_avail_mean": round(am, 4),
            "current_avail_ci_lo": round(alo, 4),
            "current_avail_ci_hi": round(ahi, 4),
            "cancel_timely_mean": round(float(np.mean(cancel_clean)), 4) if cancel_clean else "",
            "inapplicable_crit_rate_mean": round(float(np.mean(inapp_clean)), 4) if inapp_clean else "",
            "routine_deadline_mean": round(rm, 4),
            "stale_rev_vs_gen_rate_mean": round(float(np.mean(stale_clean)), 4) if stale_clean else "",
            "stale_recv_hw_fwd_mean": round(float(np.mean([float(x["stale_recv_hw_forwards"]) for x in items])), 2),
            "post_hq_ack_rate_mean": round(float(np.mean(post_ack_clean)), 4) if post_ack_clean else "",
            "suppressed_sender_mean": round(float(np.mean([float(x["suppressed_skips_sender"]) for x in items])), 2),
            "suppressed_recv_hw_mean": round(float(np.mean([float(x["suppressed_skips_recv_hw"]) for x in items])), 2),
            "total_forwards_mean": round(float(np.mean([float(x["total_forwards"]) for x in items])), 2),
            "total_bytes_mean": round(float(np.mean([float(x["total_bytes"]) for x in items])), 1),
            "data_bytes_mean": round(float(np.mean([float(x["data_bytes"]) for x in items])), 1),
            "control_bytes_mean": round(float(np.mean([float(x["control_bytes"]) for x in items])), 1),
            "ack_sync_bytes_mean": round(float(np.mean([float(x["ack_sync_bytes"]) for x in items])), 1),
            "hw_table_bytes_mean": round(float(np.mean([float(x["hw_table_bytes"]) for x in items])), 1),
            "routing_table_bytes_mean": round(float(np.mean([float(x["routing_table_bytes"]) for x in items])), 1),
            "bytes_per_current_mean": round(float(np.mean(bpr_clean)), 1) if bpr_clean else "",
            "zero_current_count": sum(int(x["zero_current_flag"]) for x in items),
            "p50_latency_mean": round(float(np.mean(p50_clean)), 1) if p50_clean else "",
            "p95_latency_mean": round(float(np.mean(p95_clean)), 1) if p95_clean else "",
            "max_buffer_mean": round(float(np.mean([float(x["max_buffer_used"]) for x in items])), 2),
            "zero_causality_violations": all(int(x["causality_violations"]) == 0 for x in items),
            "all_tokens_conserved": all(str(x["tokens_conserved_ok"]).lower() == "true" for x in items),
        })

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

    # Primary family vs BINARY_SPRAY_WAIT: per-metric Holm (11 tests) AND joint primary Holm (22 tests)
    primary_rows = [dict(r) for r in paired_rows if r["comparison"] == f"PAAR - {PRIMARY_BASELINE}"]
    for metric_key in ("critical", "avail", "stale_rate"):
        adj_ps = _holm_bonferroni([float(r[f"p_raw_{metric_key}"]) for r in primary_rows])
        for r, ap in zip(primary_rows, adj_ps):
            r[f"p_holm_{metric_key}"] = round(ap, 6)
            r[f"sig_holm_0_05_{metric_key}"] = ap < 0.05

    joint_raw = [float(r["p_raw_critical"]) for r in primary_rows] + [float(r["p_raw_avail"]) for r in primary_rows]
    joint_adj = _holm_bonferroni(joint_raw)
    n_p = len(primary_rows)
    for i, r in enumerate(primary_rows):
        r["p_holm22_critical"] = round(joint_adj[i], 6)
        r["p_holm22_avail"] = round(joint_adj[n_p + i], 6)

    return summary_rows, paired_rows, primary_rows


def write_csv(path: Path, rows: List[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--aggregate-only", action="store_true")
    args = parser.parse_args()

    RAW_DIR.mkdir(parents=True, exist_ok=True)
    PROC_DIR.mkdir(parents=True, exist_ok=True)
    MANIFEST_DIR.mkdir(parents=True, exist_ok=True)
    VERIF_DIR.mkdir(parents=True, exist_ok=True)
    runs_csv = RAW_DIR / "routing_runs.csv"

    if args.aggregate_only:
        s_rows, p_rows, h_rows = aggregate_from_raw_csv(runs_csv)
        write_csv(PROC_DIR / "routing_summary.csv", s_rows)
        write_csv(PROC_DIR / "paired_comparisons.csv", p_rows)
        write_csv(PROC_DIR / "primary_holm_comparisons.csv", h_rows)
        print(f"[AGGREGATE-ONLY] Regenerated tables from {runs_csv}")
        return

    # 1. Per-method dev tuning on seeds 9001-9005
    tuned_L_map, tuned_w_map, dev_rows = run_per_method_dev_tuning()
    write_csv(PROC_DIR / "dev_tuning_per_method.csv", dev_rows)
    write_csv(PROC_DIR / "dev_tuning_L.csv", [r for r in dev_rows if r["policy"] == "PAAR"])
    print(f"[DEV TUNING] Per-method L={tuned_L_map}")
    print(f"[DEV TUNING] Per-method weights={tuned_w_map}")

    # 2. Fresh confirmation benchmark: 9 policies x 11 scenarios x 20 fresh seeds (3000-3019) = 1,980 runs
    scenarios = build_scenarios()
    all_runs: List[RunMetrics] = []
    sample_events: List[dict] = []

    for scen_name, kwargs in scenarios:
        for seed in CONFIRMATION_SEEDS:
            for pol in ALL_POLICIES:
                pol_L = tuned_L_map.get(pol, 8)
                pol_w = tuned_w_map.get(pol, (0.5, 0.3, 0.2))
                cfg = SimConfig(scenario_name=scen_name, seed=seed, initial_spray_L=pol_L, **kwargs)
                trace = generate_trace(cfg)
                rec_ev = (scen_name == "reference" and seed == CONFIRMATION_SEEDS[0] and pol in ("PAAR", "LATEST_EDF_SPRAY", "BINARY_SPRAY_WAIT"))
                m, evs = simulate_policy(trace, pol, record_events=rec_ev, utility_weights=pol_w)
                assert m.causality_violations == 0, f"Causality violation: {scen_name} {pol} seed={seed}"
                assert m.tokens_conserved_ok, f"Token conservation violated: {scen_name} {pol} seed={seed}"
                all_runs.append(m)
                if evs:
                    sample_events.extend(evs)

    write_csv(runs_csv, [asdict(r) for r in all_runs])
    events_jsonl = RAW_DIR / "routing_events.jsonl"
    with events_jsonl.open("w") as f:
        for ev in sample_events:
            f.write(json.dumps(ev) + "\n")

    s_rows, p_rows, h_rows = aggregate_from_raw_csv(runs_csv)
    write_csv(PROC_DIR / "routing_summary.csv", s_rows)
    write_csv(PROC_DIR / "paired_comparisons.csv", p_rows)
    write_csv(PROC_DIR / "primary_holm_comparisons.csv", h_rows)

    manifest = {
        "run_id": "paar-ictis-final-causal-2026-12-29",
        "commit": _git_commit(),
        "contact_timing_model": "Option 1: causal completion-based atomic exchange (TRANSFER_COMPLETE at end_ts BEFORE CONTACT_START at same ts; zero causality violations)",
        "provenance": "SYNTHETIC_SIMULATOR_ONLY (cooperating trusted relays; NOT physical Android trial data)",
        "metadata_accounting": {
            "summary_base_bytes": 64,
            "held_msg_id_bytes_each": 16,
            "ack_sync_id_bytes_each": 16,
            "hw_table_bytes_per_entry": 10,
            "routing_table_bytes_per_entry_prophet_maxprop": 8,
            "hw_table_codec": "SHA-256(origin_id:request_id)[:8] + uint16_be(revision), sorted canonically",
        },
        "baseline_notes": {
            "PROPHET": "Simplified adaptation (single-HQ destination, exchanged table charged 8B/entry)",
            "MAXPROP": "Simplified local-only adaptation (low-hop head-start + direct HQ meeting frequency; no global graph oracle)",
            "LATEST_EDF_SPRAY": "Revision-aware Earliest-Deadline-First binary spray sharing PAAR's exact revision suppression, CANCEL tombstones, metadata accounting, and token ledger",
        },
        "threat_model": "Cooperating trusted relays; unverified malicious relay could forge a CANCEL tombstone. On Android, hw_table_b64 is sent/parsed ONLY in TRUSTED_COOPERATIVE_DEV mode.",
        "primary_metrics": ["current_version_availability", "critical_deadline_delivery"],
        "secondary_metrics": ["cancel_timely_delivery", "inapplicable_critical_rate", "stale_revision_vs_gen_rate", "total_bytes", "bytes_per_current_report"],
        "primary_baseline": PRIMARY_BASELINE,
        "candidate_L_grid": list(CANDIDATE_L),
        "tuned_L_per_method": tuned_L_map,
        "tuned_weights_per_method": {k: list(v) for k, v in tuned_w_map.items()},
        "multiple_comparison_correction": "Holm-Bonferroni step-down per metric (11 tests) AND joint primary family (22 tests)",
        "dev_seeds": DEV_SEEDS,
        "confirmation_seeds": CONFIRMATION_SEEDS,
        "historical_seeds_not_reused": "2000-2019",
        "policies": list(ALL_POLICIES),
        "scenarios": [s for s, _ in scenarios],
        "total_runs": len(all_runs),
    }
    manifest_path = MANIFEST_DIR / "paar_eval_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")

    # Write SHA-256 checksums for all final artifacts
    tracked = [
        runs_csv,
        events_jsonl,
        PROC_DIR / "dev_tuning_per_method.csv",
        PROC_DIR / "routing_summary.csv",
        PROC_DIR / "paired_comparisons.csv",
        PROC_DIR / "primary_holm_comparisons.csv",
        manifest_path,
    ]
    sha_lines = [f"{_sha256_file(p)}  {p.relative_to(ROOT)}" for p in tracked]
    (VERIF_DIR / "final_sha256.txt").write_text("\n".join(sha_lines) + "\n")
    print(f"[CONFIRMATION] Completed {len(all_runs)} runs on fresh seeds 3000-3019; SHA-256 written to eval/verification/final_sha256.txt")


if __name__ == "__main__":
    main()
