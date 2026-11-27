import pytest
import tempfile
import os
from hq.db import database
from hq.models import (
    ReportModel,
    DispatchPlanModel,
    AllocationItem,
    DeferredItem,
    ResourceType
)

@pytest.fixture
def temp_db():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    database.init_db(path)
    yield path
    if os.path.exists(path):
        os.remove(path)

def test_db_init_and_seed(temp_db):
    database.seed_demo_inventory_and_shelters(temp_db)
    
    shelters = database.get_shelters(temp_db)
    assert len(shelters) == 2
    shelter_ids = {s["id"] for s in shelters}
    assert "S1" in shelter_ids
    assert "S2" in shelter_ids
    
    inv = database.get_inventory(temp_db)
    assert len(inv) >= 1
    trucks = [i for i in inv if i["res"] == "TRUCK"]
    assert len(trucks) == 1
    assert trucks[0]["qty_available"] == 1

def test_save_report_and_dedupe(temp_db):
    report = ReportModel(
        v=1,
        id="a3f9c21b",
        ts=1767225600,
        sh="S2",
        res=ResourceType.TRUCK,
        qty=1,
        urg=4,
        ppl=120,
        loc=[18.5204, 73.8567],
        note="road flooded"
    )
    # First save succeeds
    inserted = database.save_report(report, hops=2, db_path=temp_db)
    assert inserted is True
    
    # Duplicate save with same ID fails (deduplication)
    dup_inserted = database.save_report(report, hops=3, db_path=temp_db)
    assert dup_inserted is False
    
    # Query pending reports
    pending = database.get_pending_reports(temp_db)
    assert len(pending) == 1
    assert pending[0]["id"] == "a3f9c21b"
    assert pending[0]["hops"] == 2
    assert pending[0]["status"] == "PENDING"

def test_save_plan_and_allocations(temp_db):
    database.seed_demo_inventory_and_shelters(temp_db)
    
    plan = DispatchPlanModel(
        v=1,
        plan_id="p001",
        ts=1767225700,
        allocations=[
            AllocationItem(res=ResourceType.TRUCK, unit="T1", to="S2", eta_min=25)
        ],
        deferred=[
            DeferredItem(sh="S1", res=ResourceType.TRUCK, reason="S2 higher urgency")
        ],
        explanation="T1 dispatched to S2.",
        source_report_ids=["a3f9c21b", "77d0e5a1"]
    )
    database.save_plan(plan, temp_db)
    
    # Verify truck is now dispatched (0 available)
    inv = database.get_inventory(temp_db)
    truck = next(i for i in inv if i["unit_id"] == "T1")
    assert truck["qty_available"] == 0
    assert truck["status"] == "DISPATCHED"
    
    # Check latest plan
    latest = database.get_latest_plan(temp_db)
    assert latest is not None
    assert latest["plan_id"] == "p001"
    assert latest["plan_data"]["allocations"][0]["unit"] == "T1"

def test_negotiation_logging(temp_db):
    database.log_negotiation_step("p001", 1, "TriageAgent", "Ranked S2 above S1", temp_db)
    database.log_negotiation_step("p001", 2, "Solver", "Allocated T1 to S2", temp_db)
    
    logs = database.get_negotiation_logs("p001", temp_db)
    assert len(logs) == 2
    assert logs[0]["agent"] == "TriageAgent"
    assert logs[1]["agent"] == "Solver"
