import pytest
from pydantic import ValidationError
from hq.models import (
    ReportModel,
    WirePacketModel,
    DispatchPlanModel,
    ResourceType,
    PacketType,
    AllocationItem,
    DeferredItem
)

def test_report_model_valid():
    data = {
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
    report = ReportModel(**data)
    assert report.id == "a3f9c21b"
    assert report.res == ResourceType.TRUCK
    assert report.urg == 4
    assert report.ppl == 120
    assert report.loc == [18.5204, 73.8567]

def test_report_model_invalid_resource():
    with pytest.raises(ValidationError):
        ReportModel(
            v=1,
            id="a3f9c21b",
            ts=1767225600,
            sh="S2",
            res="DRONE",  # Invalid
            qty=1,
            urg=4
        )

def test_report_model_invalid_urgency():
    with pytest.raises(ValidationError):
        ReportModel(
            v=1,
            id="a3f9c21b",
            ts=1767225600,
            sh="S2",
            res="TRUCK",
            qty=1,
            urg=0  # Out of range (1-5)
        )

def test_wire_packet_model():
    packet_data = {
        "magic": "SMSH",
        "ver": 1,
        "msg_id": "a3f9c21b",
        "type": "REPORT",
        "signer_id": "1a2b3c4d",
        "hop_count": 2,
        "ttl_expiry": 1767484800,
        "body": "eyJyZXMiOiAiVFJVQ0sifQ==",
        "sig": "abcdef0123456789"
    }
    pkt = WirePacketModel(**packet_data)
    assert pkt.magic == "SMSH"
    assert pkt.type == PacketType.REPORT
    assert pkt.signer_id == "1a2b3c4d"
    assert pkt.hop_count == 2

def test_dispatch_plan_model():
    plan_data = {
        "v": 1,
        "plan_id": "p001",
        "ts": 1767225700,
        "allocations": [
            AllocationItem(res=ResourceType.TRUCK, unit="T1", to="S2", eta_min=25)
        ],
        "deferred": [
            DeferredItem(sh="S1", res=ResourceType.TRUCK, reason="S2 has higher urgency")
        ],
        "explanation": "T1 dispatched to S2 due to severe flooding. S1 queued next.",
        "source_report_ids": ["a3f9c21b", "77d0e5a1"]
    }
    plan = DispatchPlanModel(**plan_data)
    assert plan.plan_id == "p001"
    assert len(plan.allocations) == 1
    assert plan.allocations[0].to == "S2"
    assert plan.deferred[0].sh == "S1"

def test_plan_explanation_length_limit():
    with pytest.raises(ValidationError):
        DispatchPlanModel(
            v=1,
            plan_id="p001",
            ts=1767225700,
            allocations=[],
            deferred=[],
            explanation="X" * 281,
            source_report_ids=[]
        )
