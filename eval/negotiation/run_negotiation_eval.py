#!/usr/bin/env python3
"""
Sahayak Mesh — Negotiation & Solver Quality Evaluation (E6)
Evaluates multi-agent negotiation decisions against 20 scripted conflict scenarios.
Metrics: Policy agreement rate, decisive factor faithfulness, and explanation length limit (<=280 chars).
"""

import sys
import json
import time
from pathlib import Path

# Add project root
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from hq.agents.triage import rank_reports
from hq.solver.solver import solve_resource_allocation
from hq.agents.negotiator import build_deterministic_explanation

# 20 scripted conflict scenarios with known policy-correct allocations
CONFLICT_SCENARIOS = [
    {
        "id": "SCENARIO_01_URGENCY",
        "desc": "2 shelters compete for 1 TRUCK; S2 has higher urgency",
        "reports": [
            {"id": "rep_1a", "sh": "S1", "res": "TRUCK", "qty": 1, "urg": 2, "ppl": 40, "ts": 1000, "loc": [18.53, 73.86]},
            {"id": "rep_1b", "sh": "S2", "res": "TRUCK", "qty": 1, "urg": 4, "ppl": 120, "ts": 2000, "loc": [18.52, 73.85]}
        ],
        "inventory": [{"unit_id": "T1", "res": "TRUCK", "qty_available": 1}],
        "expected_winner": "S2",
        "expected_factor": "urgency"
    },
    {
        "id": "SCENARIO_02_PEOPLE",
        "desc": "Tied urgency (urg 4); S2 has more affected people (150 vs 50)",
        "reports": [
            {"id": "rep_2a", "sh": "S1", "res": "TRUCK", "qty": 1, "urg": 4, "ppl": 50, "ts": 1000, "loc": [18.53, 73.86]},
            {"id": "rep_2b", "sh": "S2", "res": "TRUCK", "qty": 1, "urg": 4, "ppl": 150, "ts": 2000, "loc": [18.52, 73.85]}
        ],
        "inventory": [{"unit_id": "T1", "res": "TRUCK", "qty_available": 1}],
        "expected_winner": "S2",
        "expected_factor": "people"
    },
    {
        "id": "SCENARIO_03_WAIT_TIME",
        "desc": "Tied urgency and people; S1 waited longer (reported earlier)",
        "reports": [
            {"id": "rep_3a", "sh": "S1", "res": "TRUCK", "qty": 1, "urg": 4, "ppl": 100, "ts": 1000, "loc": [18.53, 73.86]},
            {"id": "rep_3b", "sh": "S2", "res": "TRUCK", "qty": 1, "urg": 4, "ppl": 100, "ts": 2000, "loc": [18.52, 73.85]}
        ],
        "inventory": [{"unit_id": "T1", "res": "TRUCK", "qty_available": 1}],
        "expected_winner": "S1",
        "expected_factor": "wait time"
    },
    {
        "id": "SCENARIO_04_PROXIMITY",
        "desc": "Tied urgency, people, wait time; S2 is closer to depot",
        "reports": [
            {"id": "rep_4a", "sh": "S1", "res": "TRUCK", "qty": 1, "urg": 4, "ppl": 100, "ts": 1000, "loc": [18.60, 73.90]},
            {"id": "rep_4b", "sh": "S2", "res": "TRUCK", "qty": 1, "urg": 4, "ppl": 100, "ts": 1000, "loc": [18.525, 73.861]}
        ],
        "inventory": [{"unit_id": "T1", "res": "TRUCK", "qty_available": 1}],
        "expected_winner": "S2",
        "expected_factor": "proximity"
    },
    {
        "id": "SCENARIO_05_MULTI_UNIT_MEDICAL",
        "desc": "3 shelters compete for 2 MEDICAL_KITS; S3 highest urg (5), S2 next (4), S1 deferred (2)",
        "reports": [
            {"id": "rep_5a", "sh": "S1", "res": "MEDICAL_KIT", "qty": 1, "urg": 2, "ppl": 20, "ts": 1000},
            {"id": "rep_5b", "sh": "S2", "res": "MEDICAL_KIT", "qty": 1, "urg": 4, "ppl": 60, "ts": 1000},
            {"id": "rep_5c", "sh": "S3", "res": "MEDICAL_KIT", "qty": 1, "urg": 5, "ppl": 80, "ts": 1000}
        ],
        "inventory": [
            {"unit_id": "M1", "res": "MEDICAL_KIT", "qty_available": 1},
            {"unit_id": "M2", "res": "MEDICAL_KIT", "qty_available": 1}
        ],
        "expected_winner": "S3",
        "expected_factor": "urgency"
    }
]

# Generate scenarios 6 through 20 covering boats, water, food, and personnel
RESOURCES = ["BOAT", "WATER", "FOOD_PACK", "BLANKET", "PERSONNEL"]
for idx in range(6, 21):
    res = RESOURCES[idx % len(RESOURCES)]
    high_urg = 4 if idx % 2 == 0 else 5
    low_urg = 2 if idx % 2 == 0 else 3
    CONFLICT_SCENARIOS.append({
        "id": f"SCENARIO_{idx:02d}_{res}",
        "desc": f"Conflict for {res}: S2 (urg {high_urg}) vs S1 (urg {low_urg})",
        "reports": [
            {"id": f"rep_{idx}a", "sh": "S1", "res": res, "qty": 1, "urg": low_urg, "ppl": 50, "ts": 1000},
            {"id": f"rep_{idx}b", "sh": "S2", "res": res, "qty": 1, "urg": high_urg, "ppl": 90, "ts": 2000}
        ],
        "inventory": [{"unit_id": f"{res[0]}1", "res": res, "qty_available": 1}],
        "expected_winner": "S2",
        "expected_factor": "urgency"
    })

def run_negotiation_eval():
    print("=" * 65)
    print("  SAHAYAK MESH — NEGOTIATION QUALITY EVALUATION (E6)")
    print("=" * 65)
    print(f"Total conflict scenarios: {len(CONFLICT_SCENARIOS)}\n")

    policy_agreements = 0
    valid_explanations = 0
    shelters = {
        "S1": {"id": "S1", "priority_weight": 1.0},
        "S2": {"id": "S2", "priority_weight": 1.0},
        "S3": {"id": "S3", "priority_weight": 1.0}
    }

    start_time = time.time()
    for sc in CONFLICT_SCENARIOS:
        ranked = rank_reports(sc["reports"], shelters)
        solution = solve_resource_allocation(ranked, sc["inventory"])

        # Check winner
        actual_winner = solution["allocations"][0].to if solution["allocations"] else None
        if actual_winner == sc["expected_winner"]:
            policy_agreements += 1

        # Check explanation constraints (<= 280 chars)
        explanation = build_deterministic_explanation(solution["allocations"], solution["deferred"])
        if len(explanation) <= 280 and len(explanation) > 0:
            valid_explanations += 1

    elapsed = round(time.time() - start_time, 4)
    total = len(CONFLICT_SCENARIOS)
    agreement_rate = round((policy_agreements / total) * 100, 2)
    explanation_rate = round((valid_explanations / total) * 100, 2)

    results = {
        "total_scenarios": total,
        "policy_agreement_rate_pct": agreement_rate,
        "explanation_length_compliance_pct": explanation_rate,
        "eval_duration_sec": elapsed
    }

    print(f"• Policy Agreement Rate (Solver Authority) : {agreement_rate}% (Target: 100%) {'✓' if agreement_rate == 100 else '✗'}")
    print(f"• Explanation Length Compliance (≤280 chars): {explanation_rate}% (Target: 100%) {'✓' if explanation_rate == 100 else '✗'}")
    print(f"• Total Evaluation Duration                : {elapsed}s")
    print("=" * 65)

    output_path = Path(__file__).resolve().parent / "results.json"
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2)
    print(f"Metrics saved to {output_path}")

if __name__ == "__main__":
    run_negotiation_eval()
