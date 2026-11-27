import hashlib
import base64
import json
from typing import Dict, Optional, Tuple
import nacl.signing
import nacl.public
import nacl.encoding
from nacl.exceptions import BadSignatureError, CryptoError

from hq.models import WirePacketModel, ReportModel

class HQSecurityManager:
    """
    Implements Sahayak Mesh end-to-end security per Bible §4.4:
    - Ed25519 digital signatures for origin authenticity & tamper protection.
    - X25519 sealed box encryption for report confidentiality.
    - Signer ID lookup against HQ allowlist of registered volunteer public keys.
    """

    def __init__(self):
        # HQ Ed25519 signing keypair
        self.hq_signing_key = nacl.signing.SigningKey.generate()
        self.hq_verify_key = self.hq_signing_key.verify_key

        # HQ X25519 encryption keypair (sealed box recipient)
        self.hq_private_box_key = nacl.public.PrivateKey.generate()
        self.hq_public_box_key = self.hq_private_box_key.public_key

        # Allowlist: signer_id (8 hex) -> nacl.signing.VerifyKey
        self.allowlist: Dict[str, nacl.signing.VerifyKey] = {}

    @staticmethod
    def compute_signer_id(ed25519_pubkey_bytes: bytes) -> str:
        """First 4 bytes (8 hex characters) of SHA-256 of Ed25519 public key."""
        return hashlib.sha256(ed25519_pubkey_bytes).hexdigest()[:8]

    def register_volunteer(self, verify_key_bytes: bytes) -> str:
        """Registers a volunteer public key into the HQ allowlist."""
        v_key = nacl.signing.VerifyKey(verify_key_bytes)
        signer_id = self.compute_signer_id(v_key.encode())
        self.allowlist[signer_id] = v_key
        return signer_id

    def build_signed_header_bytes(self, magic: str, ver: int, msg_id: str, pkt_type: str, signer_id: str) -> bytes:
        """Builds immutable header bytes covered by signature."""
        return f"{magic}|{ver}|{msg_id}|{pkt_type}|{signer_id}|".encode("utf-8")

    def verify_and_decrypt_packet(self, packet: WirePacketModel) -> Tuple[bool, Optional[ReportModel], str]:
        """
        1. Checks signer_id in allowlist.
        2. Verifies Ed25519 signature over immutable header + ciphertext body.
        3. Decrypts sealed box using HQ private key.
        4. Validates plaintext report JSON.
        """
        # 1. Allowlist check
        verify_key = self.allowlist.get(packet.signer_id)
        if not verify_key:
            return False, None, f"Unknown signer_id: {packet.signer_id} (not in HQ allowlist)"

        # 2. Verify Signature
        try:
            sig_bytes = base64.b64decode(packet.sig)
            header_bytes = self.build_signed_header_bytes(
                packet.magic, packet.ver, packet.msg_id, packet.type.value, packet.signer_id
            )
            message_to_verify = header_bytes + packet.body.encode("utf-8")
            verify_key.verify(message_to_verify, sig_bytes)
        except (BadSignatureError, Exception) as e:
            return False, None, f"Tampered packet or bad signature: {str(e)}"

        # 3. Decrypt sealed box body
        try:
            ciphertext_bytes = base64.b64decode(packet.body)
            unseal_box = nacl.public.SealedBox(self.hq_private_box_key)
            plaintext_bytes = unseal_box.decrypt(ciphertext_bytes)
            plaintext_json = json.loads(plaintext_bytes.decode("utf-8"))
            report = ReportModel(**plaintext_json)
            return True, report, "Verified and decrypted successfully"
        except (CryptoError, Exception) as e:
            return False, None, f"Decryption error: {str(e)}"

    def sign_dispatch_plan(self, plan_json: str) -> str:
        """HQ signs outgoing dispatch plan using HQ Ed25519 key."""
        sig = self.hq_signing_key.sign(plan_json.encode("utf-8")).signature
        return base64.b64encode(sig).decode("utf-8")

    def verify_dispatch_plan(self, plan_json: str, sig_b64: str) -> bool:
        """Verifies dispatch plan signature using HQ verify key."""
        try:
            sig = base64.b64decode(sig_b64)
            self.hq_verify_key.verify(plan_json.encode("utf-8"), sig)
            return True
        except Exception:
            return false
