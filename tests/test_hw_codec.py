"""Unit tests for canonical 10-byte-per-entry high-water table codec."""
import json
from pathlib import Path
import pytest

from eval.routing.hw_codec import (
    HW_ENTRY_BYTES,
    decode_highwater_table,
    decode_highwater_table_b64,
    encode_highwater_table,
    encode_highwater_table_b64,
)

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = json.loads((ROOT / "shared" / "fixtures" / "hw_table_golden.json").read_text())


def test_hw_codec_matches_golden_two_entry_vector():
    raw = encode_highwater_table(GOLDEN["entries"])
    assert len(raw) == HW_ENTRY_BYTES * 2 == GOLDEN["expected_byte_len"]
    assert raw.hex() == GOLDEN["expected_hex"]
    assert encode_highwater_table_b64(GOLDEN["entries"]) == GOLDEN["expected_b64"]
    assert decode_highwater_table(raw) == GOLDEN["expected_decoded_digests"]
    assert decode_highwater_table_b64(GOLDEN["expected_b64"]) == GOLDEN["expected_decoded_digests"]


def test_hw_codec_rejects_bad_length_and_rev_overflow():
    with pytest.raises(ValueError):
        decode_highwater_table(b"\x00" * 9)
    with pytest.raises(ValueError):
        encode_highwater_table({"000000000000a001:20000000000000000000000000000001": 70000})
