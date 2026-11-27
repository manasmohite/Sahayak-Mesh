import pytest
import tempfile
import os
from hq.db import database
from hq.models import ReportModel, ResourceType
from hq.graph.workflow import run_allocation_cycle

@pytest.fixture
def test_hq_db():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    database.init_db(path)
    database.seed_demo_inventory_and_shelters(path)
    yield path
    if os.path.exists(path):
        os.remove(path)

def test_full_allocation_workflow_s2_wins(test_hq_db):
    # S1 pre-seeded report (urgency 2, people 40)
    rep_s1 = ReportModel(
        v=1,
        id="1111aaaa",
        ts=1767225000,
        sh="S1",
        res=ResourceType.TRUCK,
        qty=1,
        urg=2,
        ppl=40,
        note="Need supply transport"
    )
    database.save_report(rep_s1, hops=0, db_path=test_hq_db)

    # S2 incoming mesh report (urgency 4, people 120, flooding)
    rep_s2 = ReportModel(
        v=1,
        id="2222bbbb",
        ts=1767225600,
        sh="S2",
        res=ResourceType.TRUCK,
        qty=1,
        urg=4,
        ppl=120,
        note="road flooded, elderly stranded"
    )
    database.save_report(rep_s2, hops=2, db_path=test_hq_db)

    # Execute LangGraph allocation cycle
    plan = run_allocation_cycle(db_path=test_hq_db)

    assert plan is not None
    assert plan.v == 1
    assert len(plan.allocations) == 1
    assert plan.allocations[0].to == "S2"
    assert plan.allocations[0].unit == "T1"
    assert plan.allocations[0].res == ResourceType.TRUCK

    assert len(plan.deferred) == 1
    assert plan.deferred[0].sh == "S1"
    assert "higher urgency" in plan.deferred[0].reason

    # Explanation limits and content
    assert len(plan.explanation) <= 280
    assert "S2" in plan.explanation

    # Check report statuses in DB
    s2_record = database.get_report("2222bbbb", db_path=test_hq_db)
    s1_record = database.get_report("1111aaaa", db_path=test_hq_db)
    assert s2_record["status"] == "ALLOCATED"
    assert s1_record["status"] == "DEFERRED"

    # Check negotiation logs in DB
    logs = database.get_negotiation_logs(db_path=test_hq_db)
    assert len(logs) >= 5

def test_workflow_determinism_repeated_runs(test_hq_db):
    """Confirm repeated runs consistently select S2 as winner."""
    for i in range(3):
        # Re-initialize DB
        database.init_db(test_hq_db)
        database.seed_demo_inventory_and_shelters(test_hq_db)

        rep_s1 = ReportModel(
            v=1,
            id=f"1111aaa{i}",
            ts=1767225000,
            sh="S1",
            res=ResourceType.TRUCK,
            qty=1,
            urg=2,
            ppl=40
        )
        database.save_report(rep_s1, db_path=test_hq_db)

        rep_s2 = ReportModel(
            v=1,
            id=f"2222bbb{i}",
            ts=1767225600,
            sh="S2",
            res=ResourceType.TRUCK,
            qty=1,
            urg=4,
            ppl=120
        )
        database.save_report(rep_s2, db_path=test_hq_db)

        plan = run_allocation_cycle(db_path=test_hq_db)
        assert plan.allocations[0].to == "S2"
        assert plan.deferred[0].sh == "S1"
