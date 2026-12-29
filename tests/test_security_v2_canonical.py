import json
from pathlib import Path

from hq.crypto.security import build_canonical_v2_signed_bytes
from hq.db import database
from hq.models import ReportV2Model

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = json.loads((ROOT / "shared" / "fixtures" / "v2_golden.json").read_text())


def test_canonical_v2_signed_bytes_matches_golden_hex():
    p = FIXTURES["packet_v2_valid"]
    encoded = build_canonical_v2_signed_bytes(
        magic=p["magic"],
        protocol_ver=p["protocol_ver"],
        msg_id=p["msg_id"],
        request_id=p["request_id"],
        origin_id=p["origin_id"],
        pkt_type=p["type"],
        revision=p["revision"],
        kind=p["kind"],
        origin_ts=p["origin_ts"],
        expires_at=p["expires_at"],
        urgency=p["urgency"],
        body=p["body"],
    )
    assert encoded.hex() == FIXTURES["canonical_v2_header_expected_hex"]


def test_canonical_v2_signed_bytes_changes_on_any_header_tamper():
    p = FIXTURES["packet_v2_valid"]
    base = build_canonical_v2_signed_bytes(
        p["magic"], p["protocol_ver"], p["msg_id"], p["request_id"], p["origin_id"],
        p["type"], p["revision"], p["kind"], p["origin_ts"], p["expires_at"], p["urgency"], p["body"],
    )
    tampered_rev = build_canonical_v2_signed_bytes(
        p["magic"], p["protocol_ver"], p["msg_id"], p["request_id"], p["origin_id"],
        p["type"], p["revision"] + 1, p["kind"], p["origin_ts"], p["expires_at"], p["urgency"], p["body"],
    )
    tampered_urg = build_canonical_v2_signed_bytes(
        p["magic"], p["protocol_ver"], p["msg_id"], p["request_id"], p["origin_id"],
        p["type"], p["revision"], p["kind"], p["origin_ts"], p["expires_at"], 5, p["body"],
    )
    assert base != tampered_rev
    assert base != tampered_urg


def test_db_v2_atomic_highwater_and_cancel_tombstone(tmp_path):
    db_file = str(tmp_path / "hq_v2.db")
    database.init_db(db_file)

    r1 = ReportV2Model(**FIXTURES["upsert_report_v2"])
    r2 = ReportV2Model(**FIXTURES["revised_upsert_report_v2"])
    r3_cancel = ReportV2Model(**FIXTURES["cancel_report_v2"])

    # Out-of-order: r2 arrives before r1
    assert database.ingest_v2_report_atomic("a" * 32, r2, hops=1, authenticated=False, db_path=db_file) == "accepted"
    assert database.ingest_v2_report_atomic("a" * 32, r2, hops=1, authenticated=False, db_path=db_file) == "duplicate"
    assert database.ingest_v2_report_atomic("b" * 32, r1, hops=2, authenticated=False, db_path=db_file) == "superseded_stale"

    hw = database.get_v2_highwater(r2.origin_id, r2.request_id, db_path=db_file)
    assert hw is not None and hw["highest_revision"] == 2 and hw["kind"] == "UPSERT"

    # Cancellation v3 arrives -> tombstone supersedes active
    assert database.ingest_v2_report_atomic("c" * 32, r3_cancel, hops=1, authenticated=False, db_path=db_file) == "accepted"
    hw_cancel = database.get_v2_highwater(r2.origin_id, r2.request_id, db_path=db_file)
    assert hw_cancel is not None and hw_cancel["highest_revision"] == 3 and hw_cancel["kind"] == "CANCEL"

    # Replaying r1 with a fresh msg_id cannot resurrect cancelled demand
    assert database.ingest_v2_report_atomic("d" * 32, r1, hops=3, authenticated=False, db_path=db_file) == "superseded_stale"

    # Different origin with same shelter/resource never collides
    other_origin_r1 = r1.model_copy(update={"origin_id": "9999888877776666"})
    assert database.ingest_v2_report_atomic("e" * 32, other_origin_r1, hops=0, authenticated=False, db_path=db_file) == "accepted"
