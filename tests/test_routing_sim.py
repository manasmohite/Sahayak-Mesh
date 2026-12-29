"""Unit & golden-trace parity tests for the PAAR DTN simulator."""
import pytest

from eval.routing.policies import ALL_POLICIES, compute_utility
from eval.routing.simulator import simulate_policy
from eval.routing.trace_generator import ContactEvent, DemandEvent, SimConfig, SimulationTrace, generate_trace


def test_utility_formula_matches_kotlin_spec():
    # urgency=5 -> P=1.0; revision=2 -> C=1.0; midpoint -> A=0.5
    u = compute_utility(urgency=5, revision=2, kind="UPSERT", origin_ts=1000, expires_at=2000, now_sec=1500)
    assert u == pytest.approx(0.5 * 1.0 + 0.3 * 1.0 + 0.2 * 0.5, abs=1e-9)

    # cancel counts as C=1.0 even if revision=1
    u_cancel = compute_utility(urgency=1, revision=1, kind="CANCEL", origin_ts=1000, expires_at=2000, now_sec=1000)
    assert u_cancel == pytest.approx(0.3, abs=1e-9)


def test_all_policies_run_deterministically_and_conserve_tokens():
    cfg = SimConfig(scenario_name="unit", num_nodes=12, num_requests=20, revision_rate=0.3, seed=77)
    trace = generate_trace(cfg)
    for pol in ALL_POLICIES:
        m1, _ = simulate_policy(trace, pol)
        m2, _ = simulate_policy(trace, pol)
        assert m1 == m2, f"Non-deterministic output for {pol}"
        assert m1.tokens_conserved_ok, f"Token conservation failed for {pol}"
        assert 0.0 <= m1.critical_deadline_delivery <= 1.0
        assert 0.0 <= m1.current_version_availability <= 1.0
        assert m1.max_buffer_used <= cfg.buffer_capacity


def test_golden_two_hop_revision_suppression_parity():
    # Field node 2 creates v1 then v2 before meeting relay node 1, which later meets HQ node 0.
    cfg = SimConfig(
        scenario_name="golden_2hop",
        num_nodes=3,
        buffer_capacity=10,
        link_bytes_per_contact=2048,
        packet_size_bytes=512,
        initial_spray_L=4,
        checkpoint_sec=1000,
    )
    req_id = "0f1e2d3c4b5a69788796a5b4c3d2e1f0"
    origin = "000000000000a002"
    demands = [
        DemandEvent("a" * 32, origin, 2, req_id, 1, "UPSERT", 10, 2000, 3, 512, False, 900),
        DemandEvent("b" * 32, origin, 2, req_id, 2, "CANCEL", 20, 2000, 5, 512, True, 500),
    ]
    contacts = [
        ContactEvent(0, 50, 80, 1, 2, 4096),   # Relay meets Field
        ContactEvent(1, 120, 150, 0, 1, 4096), # HQ meets Relay
    ]
    trace = SimulationTrace(cfg, hq_node=0, node_ids=["000000000000a000", "000000000000a001", origin], contacts=contacts, demands=demands)

    m_direct, _ = simulate_policy(trace, "DIRECT")
    m_paar, _ = simulate_policy(trace, "PAAR")
    m_epi, _ = simulate_policy(trace, "EPIDEMIC")

    # DIRECT cannot cross 2-hop gap
    assert m_direct.current_version_availability == 0.0
    assert m_direct.zero_current_flag == 1
    assert m_direct.bytes_per_current_report is None

    # PAAR suppresses v1 and delivers ONLY v2 CANCEL -> fewer bytes than EPIDEMIC!
    assert m_paar.current_version_availability == 1.0
    assert m_paar.critical_deadline_delivery == 1.0
    assert m_epi.current_version_availability == 1.0
    assert m_paar.total_bytes < m_epi.total_bytes
    assert m_paar.total_forwards == 2  # 2->1 and 1->0 (only v2!)
    assert m_epi.total_forwards == 4   # forwards both v1 and v2 on both hops!
