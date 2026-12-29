import base64
import hashlib
import json
from typing import Dict, Optional, Tuple

try:
    import nacl.encoding
    import nacl.public
    import nacl.signing
    from nacl.exceptions import BadSignatureError, CryptoError
    HAS_PYNACL = True
except ImportError:  # pragma: no cover - depends on environment
    nacl = None  # type: ignore[assignment]
    BadSignatureError = Exception  # type: ignore[assignment,misc]
    CryptoError = Exception  # type: ignore[assignment,misc]
    HAS_PYNACL = False

from hq.models import (
    ReportModel,
    ReportV2Model,
    WirePacketModel,
    WirePacketV2Model,
)


def _ld_field(value: str) -> bytes:
    raw = value.encode("utf-8")
    return f"{len(raw)}:".encode("ascii") + raw + b";"


def build_canonical_v2_signed_bytes(
    magic: str,
    protocol_ver: int,
    msg_id: str,
    request_id: str,
    origin_id: str,
    pkt_type: str,
    revision: int,
    kind: str,
    origin_ts: int,
    expires_at: int,
    urgency: int,
    body: str,
) -> bytes:
    """
    Byte-exact canonical length-delimited encoding for v2 Ed25519 signatures.
    Format per field: "<utf8_byte_len>:<utf8_value>;"
    Covers immutable envelope metadata + body ciphertext/payload ONLY.
    Mutable transport metadata (hop_count, spray tokens) is excluded.
    """
    fields = [
        magic,
        str(protocol_ver),
        msg_id.lower(),
        request_id.lower(),
        origin_id.lower(),
        pkt_type,
        str(revision),
        kind,
        str(origin_ts),
        str(expires_at),
        str(urgency),
        body,
    ]
    return b"".join(_ld_field(f) for f in fields)


class HQSecurityManager:
    """
    Implements Sahayak Mesh end-to-end security:
    - Ed25519 digital signatures for origin authenticity & tamper protection.
    - X25519 sealed box encryption for report confidentiality.
    - Signer / origin allowlist lookup using SHA-256 key fingerprint hex.
    """

    def __init__(self):
        if not HAS_PYNACL:
            raise RuntimeError(
                "PyNaCl is required for HQSecurityManager cryptographic operations. "
                "Install with: pip install pynacl"
            )
        # HQ Ed25519 signing keypair
        self.hq_signing_key = nacl.signing.SigningKey.generate()
        self.hq_verify_key = self.hq_signing_key.verify_key

        # HQ X25519 encryption keypair (sealed box recipient)
        self.hq_private_box_key = nacl.public.PrivateKey.generate()
        self.hq_public_box_key = self.hq_private_box_key.public_key

        # v1 allowlist: signer_id (8 hex) -> nacl.signing.VerifyKey
        self.allowlist: Dict[str, nacl.signing.VerifyKey] = {}
        # v2 allowlist: origin_id (16-64 hex, lowercase) -> nacl.signing.VerifyKey
        self.origin_allowlist: Dict[str, nacl.signing.VerifyKey] = {}

    @staticmethod
    def compute_signer_id(ed25519_pubkey_bytes: bytes) -> str:
        """v1: First 4 bytes (8 hex characters) of SHA-256 of Ed25519 public key."""
        return hashlib.sha256(ed25519_pubkey_bytes).hexdigest()[:8]

    @staticmethod
    def compute_origin_id(ed25519_pubkey_bytes: bytes, hex_len: int = 16) -> str:
        """v2: Collision-resistant SHA-256 fingerprint hex prefix (16..64 chars)."""
        if hex_len < 16 or hex_len > 64 or hex_len % 2 != 0:
            raise ValueError("hex_len must be an even integer in [16, 64]")
        return hashlib.sha256(ed25519_pubkey_bytes).hexdigest()[:hex_len]

    def register_volunteer(self, verify_key_bytes: bytes) -> str:
        """Registers a volunteer public key into v1 and v2 HQ allowlists."""
        v_key = nacl.signing.VerifyKey(verify_key_bytes)
        signer_id = self.compute_signer_id(v_key.encode())
        origin_id = self.compute_origin_id(v_key.encode())
        self.allowlist[signer_id] = v_key
        self.origin_allowlist[origin_id] = v_key
        return signer_id

    def register_origin(self, verify_key_bytes: bytes, hex_len: int = 16) -> str:
        """Registers a volunteer/device Ed25519 public key for v2 packets."""
        v_key = nacl.signing.VerifyKey(verify_key_bytes)
        origin_id = self.compute_origin_id(v_key.encode(), hex_len=hex_len)
        self.origin_allowlist[origin_id.lower()] = v_key
        return origin_id

    def build_signed_header_bytes(self, magic: str, ver: int, msg_id: str, pkt_type: str, signer_id: str) -> bytes:
        """v1 immutable header bytes covered by signature."""
        return f"{magic}|{ver}|{msg_id}|{pkt_type}|{signer_id}|".encode("utf-8")

    def verify_and_decrypt_packet(self, packet: WirePacketModel) -> Tuple[bool, Optional[ReportModel], str]:
        """v1 verification + decryption."""
        verify_key = self.allowlist.get(packet.signer_id)
        if not verify_key:
            return False, None, f"Unknown signer_id: {packet.signer_id} (not in HQ allowlist)"

        try:
            sig_bytes = base64.b64decode(packet.sig, validate=True)
            header_bytes = self.build_signed_header_bytes(
                packet.magic, packet.ver, packet.msg_id, packet.type.value, packet.signer_id
            )
            message_to_verify = header_bytes + packet.body.encode("utf-8")
            verify_key.verify(message_to_verify, sig_bytes)
        except (BadSignatureError, Exception) as e:
            return False, None, f"Tampered packet or bad signature: {str(e)}"

        try:
            ciphertext_bytes = base64.b64decode(packet.body, validate=True)
            unseal_box = nacl.public.SealedBox(self.hq_private_box_key)
            plaintext_bytes = unseal_box.decrypt(ciphertext_bytes)
            plaintext_json = json.loads(plaintext_bytes.decode("utf-8"))
            report = ReportModel(**plaintext_json)
            return True, report, "Verified and decrypted successfully"
        except (CryptoError, Exception) as e:
            return False, None, f"Decryption error: {str(e)}"

    def verify_and_decrypt_v2_packet(self, packet: WirePacketV2Model) -> Tuple[bool, Optional[ReportV2Model], str]:
        """
        v2 verification pipeline (MUST run before marking msg_id seen or suppressing older revisions):
        1. origin_id allowlist check
        2. Ed25519 verify over canonical length-delimited immutable header + body
        3. X25519 sealed-box decryption
        4. Schema validation + header/body consistency check
        """
        origin_id = packet.origin_id.lower()
        verify_key = self.origin_allowlist.get(origin_id)
        if not verify_key:
            return False, None, f"Unknown origin_id: {origin_id} (not in HQ allowlist)"

        try:
            sig_bytes = base64.b64decode(packet.sig, validate=True)
            signed_bytes = build_canonical_v2_signed_bytes(
                magic=packet.magic,
                protocol_ver=packet.protocol_ver,
                msg_id=packet.msg_id,
                request_id=packet.request_id,
                origin_id=origin_id,
                pkt_type=packet.type.value,
                revision=packet.revision,
                kind=packet.kind.value,
                origin_ts=packet.origin_ts,
                expires_at=packet.expires_at,
                urgency=packet.urgency,
                body=packet.body,
            )
            verify_key.verify(signed_bytes, sig_bytes)
        except (BadSignatureError, Exception) as e:
            return False, None, f"Tampered v2 packet or bad signature: {str(e)}"

        try:
            ciphertext_bytes = base64.b64decode(packet.body, validate=True)
            unseal_box = nacl.public.SealedBox(self.hq_private_box_key)
            plaintext_bytes = unseal_box.decrypt(ciphertext_bytes)
            plaintext_json = json.loads(plaintext_bytes.decode("utf-8"))
            report = ReportV2Model(**plaintext_json)
        except (CryptoError, Exception) as e:
            return False, None, f"v2 decryption/validation error: {str(e)}"

        # Header/body consistency checks prevent envelope spoofing
        if (
            report.origin_id.lower() != origin_id
            or report.request_id.lower() != packet.request_id.lower()
            or report.revision != packet.revision
            or report.kind != packet.kind
            or report.origin_ts != packet.origin_ts
            or report.expires_at != packet.expires_at
            or report.urg != packet.urgency
        ):
            return False, None, "v2 header metadata does not match decrypted report body"

        return True, report, "Verified and decrypted v2 packet successfully"

    def sign_dispatch_plan(self, plan_json: str) -> str:
        """HQ signs outgoing dispatch plan using HQ Ed25519 key."""
        sig = self.hq_signing_key.sign(plan_json.encode("utf-8")).signature
        return base64.b64encode(sig).decode("utf-8")

    def verify_dispatch_plan(self, plan_json: str, sig_b64: str) -> bool:
        """Verifies dispatch plan signature using HQ verify key."""
        try:
            sig = base64.b64decode(sig_b64, validate=True)
            self.hq_verify_key.verify(plan_json.encode("utf-8"), sig)
            return True
        except Exception:
            return False
