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
