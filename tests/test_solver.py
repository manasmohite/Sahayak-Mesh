import pytest
from hq.agents.triage import rank_reports
from hq.agents.inventory import detect_conflicts
from hq.solver.solver import solve_resource_allocation
from hq.models import ResourceType

def test_demo_conflict_urgency_wins():
    """
    Demo scenario:
    S1 requested 1 TRUCK earlier (urg 3, ppl 80, ts 1000).
    S2 requested 1 TRUCK later (urg 4, ppl 120, ts 2000).
    Only 1 TRUCK (T1) in inventory.
    Policy: urgency (4 > 3) wins over wait time.
    """
    reports = [
        {"id": "s1_rep", "sh": "S1", "res": "TRUCK", "qty": 1, "urg": 3, "ppl": 80, "ts": 1000, "loc": [18.53, 73.86]},
        {"id": "s2_rep", "sh": "S2", "res": "TRUCK", "qty": 1, "urg": 4, "ppl": 120, "ts": 2000, "loc": [18.52, 73.85]},
    ]
    shelters = {
        "S1": {"id": "S1", "name": "Shelter 1", "priority_weight": 1.0, "loc": [18.53, 73.86]},
        "S2": {"id": "S2", "name": "Shelter 2", "priority_weight": 1.0, "loc": [18.52, 73.85]}
    }
    inventory = [
        {"unit_id": "T1", "res": "TRUCK", "qty_total": 1, "qty_available": 1, "status": "AVAILABLE"}
    ]

    conflicts = detect_conflicts(reports, inventory)
    assert len(conflicts["conflicts"]) == 1
    assert conflicts["conflicts"][0]["demand"] == 2
    assert conflicts["conflicts"][0]["supply"] == 1

    ranked = rank_reports(reports, shelters)
    assert ranked[0]["sh"] == "S2"  # S2 ranked first due to urg 4
    assert ranked[1]["sh"] == "S1"

    solution = solve_resource_allocation(ranked, inventory)
    assert len(solution["allocations"]) == 1
    assert solution["allocations"][0].unit == "T1"
    assert solution["allocations"][0].to == "S2"

    assert len(solution["deferred"]) == 1
    assert solution["deferred"][0].sh == "S1"
    assert "higher urgency" in solution["deferred"][0].reason

def test_tiebreak_people_wins_when_urgency_equal():
    reports = [
        {"id": "s1_rep", "sh": "S1", "res": "TRUCK", "qty": 1, "urg": 4, "ppl": 50, "ts": 1000, "loc": [18.53, 73.86]},
        {"id": "s2_rep", "sh": "S2", "res": "TRUCK", "qty": 1, "urg": 4, "ppl": 150, "ts": 2000, "loc": [18.52, 73.85]},
    ]
    shelters = {
        "S1": {"id": "S1", "priority_weight": 1.0},
        "S2": {"id": "S2", "priority_weight": 1.0}
    }
    inventory = [{"unit_id": "T1", "res": "TRUCK", "qty_available": 1}]

    ranked = rank_reports(reports, shelters)
    assert ranked[0]["sh"] == "S2"  # 150 ppl > 50 ppl
    solution = solve_resource_allocation(ranked, inventory)
    assert solution["allocations"][0].to == "S2"
    assert "more affected people" in solution["deferred"][0].reason

def test_tiebreak_wait_time_wins_when_urgency_and_people_equal():
    reports = [
        {"id": "s1_rep", "sh": "S1", "res": "TRUCK", "qty": 1, "urg": 4, "ppl": 100, "ts": 1000, "loc": [18.53, 73.86]},
        {"id": "s2_rep", "sh": "S2", "res": "TRUCK", "qty": 1, "urg": 4, "ppl": 100, "ts": 2000, "loc": [18.52, 73.85]},
    ]
    shelters = {
        "S1": {"id": "S1", "priority_weight": 1.0},
        "S2": {"id": "S2", "priority_weight": 1.0}
    }
    inventory = [{"unit_id": "T1", "res": "TRUCK", "qty_available": 1}]

    ranked = rank_reports(reports, shelters)
    assert ranked[0]["sh"] == "S1"  # S1 waited longer (ts 1000 < 2000)
    solution = solve_resource_allocation(ranked, inventory)
    assert solution["allocations"][0].to == "S1"
    assert "longer wait time" in solution["deferred"][0].reason

def test_tiebreak_proximity_wins_when_all_else_equal():
    reports = [
        # S1 far (dist ~10km), S2 close (dist ~0.5km)
        {"id": "s1_rep", "sh": "S1", "res": "TRUCK", "qty": 1, "urg": 4, "ppl": 100, "ts": 1000, "loc": [18.60, 73.90]},
        {"id": "s2_rep", "sh": "S2", "res": "TRUCK", "qty": 1, "urg": 4, "ppl": 100, "ts": 1000, "loc": [18.525, 73.861]},
    ]
    shelters = {"S1": {"id": "S1"}, "S2": {"id": "S2"}}
    inventory = [{"unit_id": "T1", "res": "TRUCK", "qty_available": 1}]

    ranked = rank_reports(reports, shelters)
    assert ranked[0]["sh"] == "S2"  # Closer
    solution = solve_resource_allocation(ranked, inventory)
    assert solution["allocations"][0].to == "S2"
    assert "closer proximity" in solution["deferred"][0].reason
