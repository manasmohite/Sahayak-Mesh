"""Canonical compact 10-byte-per-entry high-water table codec.

Format per entry (matches Kotlin `HighWaterCodec` byte-for-byte):
  - bytes [0..7]: first 8 bytes of SHA-256("<origin_id_lower>:<request_id_lower>")
  - bytes [8..9]: revision as unsigned 16-bit big-endian integer (0..65535)
Entries are sorted lexicographically by the 8-byte digest for determinism.
"""
from __future__ import annotations

import base64
import hashlib
import struct
from typing import Dict, Mapping, Tuple

HW_ENTRY_BYTES = 10
KEY_DIGEST_BYTES = 8
MAX_REVISION_UINT16 = 65535


def key_digest_8(storage_key: str) -> bytes:
    """Computes the 8-byte SHA-256 prefix for '<origin_id_lower>:<request_id_lower>'."""
    normalized = storage_key.lower().encode("utf-8")
    return hashlib.sha256(normalized).digest()[:KEY_DIGEST_BYTES]


def encode_highwater_table(hw_map: Mapping[str, int]) -> bytes:
    """Encodes {storage_key: revision} into sorted 10-byte binary records."""
    entries: list[Tuple[bytes, int]] = []
    for key, rev in hw_map.items():
        if rev < 0 or rev > MAX_REVISION_UINT16:
            raise ValueError(f"Revision {rev} out of uint16 range [0, {MAX_REVISION_UINT16}]")
        entries.append((key_digest_8(key), int(rev)))
    entries.sort(key=lambda item: item[0])
    return b"".join(digest + struct.pack(">H", rev) for digest, rev in entries)


def encode_highwater_table_b64(hw_map: Mapping[str, int]) -> str:
    return base64.b64encode(encode_highwater_table(hw_map)).decode("ascii")


def decode_highwater_table(blob: bytes) -> Dict[str, int]:
    """Decodes 10-byte binary records into {digest_hex_16: revision}."""
    if len(blob) % HW_ENTRY_BYTES != 0:
        raise ValueError(f"High-water table length {len(blob)} is not a multiple of {HW_ENTRY_BYTES}")
    out: Dict[str, int] = {}
    for offset in range(0, len(blob), HW_ENTRY_BYTES):
        digest_hex = blob[offset : offset + KEY_DIGEST_BYTES].hex()
        (rev,) = struct.unpack(">H", blob[offset + KEY_DIGEST_BYTES : offset + HW_ENTRY_BYTES])
        out[digest_hex] = rev
    return out


def decode_highwater_table_b64(b64_str: str) -> Dict[str, int]:
    if not b64_str:
        return {}
    return decode_highwater_table(base64.b64decode(b64_str, validate=True))
