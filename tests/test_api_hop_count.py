"""Regression test for P1-D: malformed non-numeric hop_count returns HTTP 422, not 500."""
from fastapi.testclient import TestClient

from hq.api.server import app


def test_v2_report_malformed_hop_count_returns_422():
    client = TestClient(app)
    for bad_val in ("abc", "1.5", -1, True):
        resp = client.post("/v2/report", json={"hop_count": bad_val})
        assert resp.status_code == 422, f"Expected 422 for hop_count={bad_val!r}, got {resp.status_code}"
        resp_fix = client.post("/fixture/v2/report", json={"hop_count": bad_val})
        assert resp_fix.status_code == 422, f"Expected 422 for fixture hop_count={bad_val!r}, got {resp_fix.status_code}"
