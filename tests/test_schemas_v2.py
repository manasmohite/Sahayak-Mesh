import json
from pathlib import Path
import jsonschema
import pytest
from pydantic import ValidationError

from hq.models import (
    ReportV2Model,
    WirePacketV2Model,
    TransferRecordModel,
    DispatchPlanV2Model,
    CanonicalUnit,
    ResourceType,
)

ROOT = Path(__file__).resolve().parents[1]
SCHEMAS = ROOT / "shared" / "schemas"
FIXTURES = json.loads((ROOT / "shared" / "fixtures" / "v2_golden.json").read_text())


def load_schema(name: str) -> dict:
    return json.loads((SCHEMAS / name).read_text())


def test_v2_packet_schema_and_pydantic_valid():
    schema = load_schema("packet_v2.schema.json")
    data = FIXTURES["packet_v2_valid"]
    jsonschema.validate(data, schema)
    pkt = WirePacketV2Model(**data)
    assert pkt.protocol_ver == 2
    assert pkt.revision == 1
    assert len(pkt.msg_id) == 32


def test_v2_packet_rejects_non_hex_plan_style_id():
    schema = load_schema("packet_v2.schema.json")
    bad = dict(FIXTURES["packet_v2_valid"], msg_id="plan_p001")
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(bad, schema)
    with pytest.raises(ValidationError):
        WirePacketV2Model(**bad)


def test_v2_report_upsert_and_cancel_semantics():
    schema = load_schema("report_v2.schema.json")

    upsert = FIXTURES["upsert_report_v2"]
    revised = FIXTURES["revised_upsert_report_v2"]
    cancel = FIXTURES["cancel_report_v2"]

    for item in (upsert, revised, cancel):
        jsonschema.validate(item, schema)
        ReportV2Model(**item)

    # UPSERT with qty=0 must fail
    bad_upsert = dict(upsert, qty=0)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(bad_upsert, schema)
    with pytest.raises(ValidationError):
        ReportV2Model(**bad_upsert)

    # CANCEL with qty>0 must fail
    bad_cancel = dict(cancel, qty=5)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(bad_cancel, schema)
    with pytest.raises(ValidationError):
        ReportV2Model(**bad_cancel)

    # Canonical unit mismatch must fail Pydantic validation
    bad_unit = dict(upsert, res=ResourceType.WATER.value, unit=CanonicalUnit.PACK.value)
    with pytest.raises(ValidationError):
        ReportV2Model(**bad_unit)


def test_v2_transfer_record_schema_and_model():
    schema = load_schema("transfer_record.schema.json")
    data = FIXTURES["transfer_record_valid"]
    jsonschema.validate(data, schema)
    rec = TransferRecordModel(**data)
    assert rec.tokens_allocated == 2
    assert rec.hop_count == 1


def test_v2_plan_schema_and_model():
    schema = load_schema("plan_v2.schema.json")
    data = FIXTURES["plan_v2_valid"]
    jsonschema.validate(data, schema)
    plan = DispatchPlanV2Model(**data)
    assert len(plan.plan_id) == 32
    assert plan.allocations[0].qty == 25
    assert plan.deferred[0].deferred_qty == 1


def test_v2_packet_rejects_expiry_before_origin():
    bad = dict(FIXTURES["packet_v2_valid"], origin_ts=2000, expires_at=1000)
    with pytest.raises(ValidationError):
        WirePacketV2Model(**bad)


def test_v2_packet_rejects_mutable_hop_count_inside_envelope():
    schema = load_schema("packet_v2.schema.json")
    bad = dict(FIXTURES["packet_v2_valid"], hop_count=1)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(bad, schema)
