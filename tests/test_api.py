import pytest
import tempfile
import os
import base64
import json
from fastapi.testclient import TestClient

from hq.api.server import app, DB_PATH
from hq.db import database
from hq.models import ResourceType

@pytest.fixture
def client_with_db():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    database.init_db(path)
    database.seed_demo_inventory_and_shelters(path)
    
    # Override server DB path
    import hq.api.server as srv
    srv.DB_PATH = path
    
    client = TestClient(app)
    yield client
    
    if os.path.exists(path):
        os.remove(path)

def test_api_health(client_with_db):
    res = client_with_db.get("/health")
    assert res.status_code == 200
    assert res.json()["status"] == "ok"

def test_api_ingest_direct_report_and_dedupe(client_with_db):
    report_data = {
        "v": 1,
        "id": "a3f9c21b",
        "ts": 1767225600,
        "sh": "S2",
        "res": "TRUCK",
        "qty": 1,
        "urg": 4,
        "ppl": 120,
        "loc": [18.5204, 73.8567],
        "note": "road flooded"
    }
    # First ingest: accepted
    r1 = client_with_db.post("/report", json=report_data)
    assert r1.status_code == 200
    assert r1.json()["status"] == "accepted"
    assert r1.json()["id"] == "a3f9c21b"

    # Second ingest of same report: duplicate
    r2 = client_with_db.post("/report", json=report_data)
    assert r2.status_code == 200
    assert r2.json()["status"] == "duplicate"

def test_api_ingest_wire_packet(client_with_db):
    inner_report = {
        "v": 1,
        "id": "77d0e5a1",
        "ts": 1767225600,
        "sh": "S1",
        "res": "TRUCK",
        "qty": 1,
        "urg": 2,
        "ppl": 40
    }
    body_b64 = base64.b64encode(json.dumps(inner_report).encode()).decode()

    wire_packet = {
        "magic": "SMSH",
        "ver": 1,
        "msg_id": "77d0e5a1",
        "type": "REPORT",
        "signer_id": "11223344",
        "hop_count": 2,
        "ttl_expiry": 1767484800,
        "body": body_b64,
        "sig": "ZmFrZXNpZw=="
    }
    r = client_with_db.post("/report", json=wire_packet)
    assert r.status_code == 200
    assert r.json()["status"] == "accepted"
    assert r.json()["hops"] == 2
    assert r.json()["shelter"] == "S1"

def test_api_allocate_and_pending_dispatch(client_with_db):
    # Ingest S1 (urg 2)
    client_with_db.post("/report", json={
        "v": 1, "id": "11111111", "ts": 1000, "sh": "S1", "res": "TRUCK", "qty": 1, "urg": 2, "ppl": 50
    })
    # Ingest S2 (urg 4)
    client_with_db.post("/report", json={
        "v": 1, "id": "22222222", "ts": 2000, "sh": "S2", "res": "TRUCK", "qty": 1, "urg": 4, "ppl": 120
    })

    # Trigger allocation
    r_alloc = client_with_db.post("/allocate")
    assert r_alloc.status_code == 200
    plan = r_alloc.json()["plan"]
    assert len(plan["allocations"]) == 1
    assert plan["allocations"][0]["to"] == "S2"
    assert plan["allocations"][0]["unit"] == "T1"
    assert len(plan["deferred"]) == 1
    assert plan["deferred"][0]["sh"] == "S1"

    # Query pending dispatch
    r_disp = client_with_db.get("/dispatch/pending")
    assert r_disp.status_code == 200
    retrieved_plan = r_disp.json()["plan"]
    assert retrieved_plan["allocations"][0]["to"] == "S2"
