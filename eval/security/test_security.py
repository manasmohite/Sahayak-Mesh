import base64
import json
import pytest
import nacl.signing
import nacl.public
from hq.crypto.security import HQSecurityManager
from hq.models import WirePacketModel, PacketType

@pytest.fixture
def hq_sec():
    sec = HQSecurityManager()
    return sec

@pytest.fixture
def registered_volunteer(hq_sec):
    volunteer_signing_key = nacl.signing.SigningKey.generate()
    signer_id = hq_sec.register_volunteer(volunteer_signing_key.verify_key.encode())
    return volunteer_signing_key, signer_id

def test_valid_packet_verifies_and_decrypts(hq_sec, registered_volunteer):
    v_signing_key, signer_id = registered_volunteer

    # 1. Plaintext report
    report_dict = {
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

    # 2. Encrypt to HQ public key using sealed box
    seal_box = nacl.public.SealedBox(hq_sec.hq_public_box_key)
    ciphertext = seal_box.encrypt(json.dumps(report_dict).encode("utf-8"))
    body_b64 = base64.b64encode(ciphertext).decode("utf-8")

    # 3. Sign immutable header + ciphertext body
    header_bytes = hq_sec.build_signed_header_bytes("SMSH", 1, "a3f9c21b", "REPORT", signer_id)
    sig = v_signing_key.sign(header_bytes + body_b64.encode("utf-8")).signature
    sig_b64 = base64.b64encode(sig).decode("utf-8")

    packet = WirePacketModel(
        magic="SMSH",
        ver=1,
        msg_id="a3f9c21b",
        type=PacketType.REPORT,
        signer_id=signer_id,
        hop_count=2,
        ttl_expiry=1767484800,
        body=body_b64,
        sig=sig_b64
    )

    success, report, msg = hq_sec.verify_and_decrypt_packet(packet)
    assert success is True
    assert report is not None
    assert report.id == "a3f9c21b"
    assert report.res.value == "TRUCK"
    assert report.urg == 4

def test_tampered_packet_is_rejected(hq_sec, registered_volunteer):
    v_signing_key, signer_id = registered_volunteer

    seal_box = nacl.public.SealedBox(hq_sec.hq_public_box_key)
    ciphertext = seal_box.encrypt(b'{"v":1,"id":"a3f9c21b","ts":1000,"sh":"S2","res":"TRUCK","qty":1,"urg":4}')
    body_b64 = base64.b64encode(ciphertext).decode("utf-8")

    header_bytes = hq_sec.build_signed_header_bytes("SMSH", 1, "a3f9c21b", "REPORT", signer_id)
    sig = v_signing_key.sign(header_bytes + body_b64.encode("utf-8")).signature
    sig_b64 = base64.b64encode(sig).decode("utf-8")

    # Tamper with 1 character in the body ciphertext
    tampered_body = body_b64[:-2] + ("A" if body_b64[-2] != "A" else "B") + body_b64[-1]

    packet = WirePacketModel(
        magic="SMSH",
        ver=1,
        msg_id="a3f9c21b",
        type=PacketType.REPORT,
        signer_id=signer_id,
        hop_count=1,
        ttl_expiry=1767484800,
        body=tampered_body,
        sig=sig_b64
    )

    success, report, msg = hq_sec.verify_and_decrypt_packet(packet)
    assert success is False
    assert report is None
    assert "bad signature" in msg.lower() or "tampered" in msg.lower()

def test_unknown_signer_is_rejected(hq_sec):
    # Signing key not registered in HQ allowlist
    unknown_key = nacl.signing.SigningKey.generate()
    fake_signer_id = "deadbeef"

    packet = WirePacketModel(
        magic="SMSH",
        ver=1,
        msg_id="a3f9c21b",
        type=PacketType.REPORT,
        signer_id=fake_signer_id,
        hop_count=1,
        ttl_expiry=1767484800,
        body="dGVzdA==",
        sig="c2ln"
    )

    success, report, msg = hq_sec.verify_and_decrypt_packet(packet)
    assert success is False
    assert report is None
    assert "not in hq allowlist" in msg.lower()


def test_v2_valid_tamper_and_header_mismatch(hq_sec):
    from hq.crypto.security import build_canonical_v2_signed_bytes
    from hq.models import RevisionKind, WirePacketV2Model

    v_key = nacl.signing.SigningKey.generate()
    origin_id = hq_sec.register_origin(v_key.verify_key.encode(), hex_len=16)
    req_id = "0f1e2d3c4b5a69788796a5b4c3d2e1f0"
    msg_id = "112233445566778899aabbccddeeff00"

    report_dict = {
        "protocol_ver": 2,
        "request_id": req_id,
        "origin_id": origin_id,
        "revision": 2,
        "kind": "UPSERT",
        "origin_ts": 1798500300,
        "expires_at": 1798759500,
        "as_of_ts": 1798500300,
        "sh": "S2",
        "res": "FOOD_PACK",
        "unit": "PACK",
        "qty": 40,
        "urg": 5,
    }
    seal_box = nacl.public.SealedBox(hq_sec.hq_public_box_key)
    body_b64 = base64.b64encode(seal_box.encrypt(json.dumps(report_dict).encode("utf-8"))).decode("utf-8")

    signed_bytes = build_canonical_v2_signed_bytes(
        "SMSH", 2, msg_id, req_id, origin_id, "REPORT", 2, "UPSERT", 1798500300, 1798759500, 5, body_b64
    )
    sig_b64 = base64.b64encode(v_key.sign(signed_bytes).signature).decode("utf-8")

    pkt = WirePacketV2Model(
        msg_id=msg_id,
        request_id=req_id,
        origin_id=origin_id,
        type=PacketType.REPORT,
        revision=2,
        kind=RevisionKind.UPSERT,
        origin_ts=1798500300,
        expires_at=1798759500,
        urgency=5,
        body=body_b64,
        sig=sig_b64,
    )
    ok, report, _ = hq_sec.verify_and_decrypt_v2_packet(pkt)
    assert ok is True and report is not None and report.qty == 40

    # Tamper urgency header without re-signing -> rejected
    tampered = pkt.model_copy(update={"urgency": 1})
    ok2, _, msg2 = hq_sec.verify_and_decrypt_v2_packet(tampered)
    assert ok2 is False and "signature" in msg2.lower()

    # Re-sign mismatched header urgency vs body -> rejected
    bad_signed = build_canonical_v2_signed_bytes(
        "SMSH", 2, msg_id, req_id, origin_id, "REPORT", 2, "UPSERT", 1798500300, 1798759500, 1, body_b64
    )
    bad_sig = base64.b64encode(v_key.sign(bad_signed).signature).decode("utf-8")
    mismatched = tampered.model_copy(update={"sig": bad_sig})
    ok3, _, msg3 = hq_sec.verify_and_decrypt_v2_packet(mismatched)
    assert ok3 is False and "does not match" in msg3.lower()
