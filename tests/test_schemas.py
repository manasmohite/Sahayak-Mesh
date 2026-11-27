import json
from pathlib import Path
import pytest
import jsonschema

SCHEMAS_DIR = Path(__file__).resolve().parent.parent / "shared" / "schemas"

@pytest.fixture
def report_schema():
    with open(SCHEMAS_DIR / "report.schema.json", "r", encoding="utf-8") as f:
        return json.load(f)

@pytest.fixture
def packet_schema():
    with open(SCHEMAS_DIR / "packet.schema.json", "r", encoding="utf-8") as f:
        return json.load(f)

@pytest.fixture
def plan_schema():
    with open(SCHEMAS_DIR / "plan.schema.json", "r", encoding="utf-8") as f:
        return json.load(f)

def test_valid_report_passes(report_schema):
    valid_report = {
        "v": 1,
        "id": "a3f9c21b",
        "ts": 1767225600,
        "sh": "S2",
        "res": "TRUCK",
        "qty": 1,
        "urg": 4,
        "ppl": 120,
        "loc": [18.5204, 73.8567],
        "note": "road flooded, elderly stranded"
    }
    jsonschema.validate(instance=valid_report, schema=report_schema)

def test_invalid_resource_fails(report_schema):
    invalid_report = {
        "v": 1,
        "id": "a3f9c21b",
        "ts": 1767225600,
        "sh": "S2",
        "res": "HELICOPTER",  # Invalid enum
        "qty": 1,
        "urg": 4
    }
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(instance=invalid_report, schema=report_schema)

def test_urgency_out_of_range_fails(report_schema):
    invalid_report = {
        "v": 1,
        "id": "a3f9c21b",
        "ts": 1767225600,
        "sh": "S2",
        "res": "TRUCK",
        "qty": 1,
        "urg": 6  # Exceeds max 5
    }
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(instance=invalid_report, schema=report_schema)

def test_packet_requires_signer_id(packet_schema):
    packet_without_signer = {
        "magic": "SMSH",
        "ver": 1,
        "msg_id": "a3f9c21b",
        "type": "REPORT",
        "hop_count": 0,
        "ttl_expiry": 1767484800,
        "body": "c29tZWJvZHk=",
        "sig": "c2lnbmF0dXJl"
    }
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(instance=packet_without_signer, schema=packet_schema)

def test_valid_packet_passes(packet_schema):
    valid_packet = {
        "magic": "SMSH",
        "ver": 1,
        "msg_id": "a3f9c21b",
        "type": "REPORT",
        "signer_id": "1a2b3c4d",
        "hop_count": 1,
        "ttl_expiry": 1767484800,
        "body": "c29tZWJvZHk=",
        "sig": "c2lnbmF0dXJl"
    }
    jsonschema.validate(instance=valid_packet, schema=packet_schema)

def test_valid_plan_passes(plan_schema):
    valid_plan = {
        "v": 1,
        "plan_id": "p001",
        "ts": 1767225700,
        "allocations": [
            {"res": "TRUCK", "unit": "T1", "to": "S2", "eta_min": 25}
        ],
        "deferred": [
            {"sh": "S1", "res": "TRUCK", "reason": "S2 has higher urgency (urg 4 vs urg 2)"}
        ],
        "explanation": "Allocated T1 to S2 due to critical flood urgency. S1 deferred to next cycle.",
        "source_report_ids": ["a3f9c21b", "77d0e5a1"]
    }
    jsonschema.validate(instance=valid_plan, schema=plan_schema)

def test_plan_explanation_exceeding_280_chars_fails(plan_schema):
    invalid_plan = {
        "v": 1,
        "plan_id": "p001",
        "ts": 1767225700,
        "allocations": [],
        "deferred": [],
        "explanation": "A" * 281,  # Max length is 280
        "source_report_ids": ["a3f9c21b"]
    }
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(instance=invalid_plan, schema=plan_schema)
