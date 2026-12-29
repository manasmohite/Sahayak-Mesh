"""Causal contact-timing, EDF, cancellation, and token-conservation tests."""
import pytest

from eval.routing.policies import ALL_POLICIES, compute_utility
from eval.routing.simulator import simulate_policy
from eval.routing.trace_generator import ContactEvent, DemandEvent, SimConfig, SimulationTrace, generate_trace


def test_utility_formula_matches_kotlin_spec():
    u = compute_utility(urgency=5, revision=2, kind="UPSERT", origin_ts=1000, expires_at=2000, now_sec=1500)
    assert u == pytest.approx(0.5 * 1.0 + 0.3 * 1.0 + 0.2 * 0.5, abs=1e-9)
    u_cancel = compute_utility(urgency=1, revision=1, kind="CANCEL", origin_ts=1000, expires_at=2000, now_sec=1000)
    assert u_cancel == pytest.approx(0.3, abs=1e-9)


def test_overlapping_contacts_cannot_deliver_before_completion():
    """P0-B regression probe: Field->Relay [50,100], Relay->HQ [70,80] MUST NOT deliver at 80."""
    cfg = SimConfig(
        scenario_name="overlap_probe",
        num_nodes=3,
        buffer_capacity=10,
        link_bytes_per_contact=4096,
        packet_size_bytes=512,
        initial_spray_L=4,
        checkpoint_sec=500,
    )
    origin = "000000000000a002"
    demands = [
        DemandEvent("a" * 32, origin, 2, "1" * 32, 1, "UPSERT", 10, 2000, 5, 512, True, 200),
    ]
    contacts = [
        ContactEvent(0, 50, 100, 1, 2, 4096),  # Relay receives only at t=100
        ContactEvent(1, 70, 80, 0, 1, 4096),   # Starts at 70 < 100: CANNOT carry packet!
    ]
    trace = SimulationTrace(cfg, hq_node=0, node_ids=["000000000000a000", "000000000000a001", origin], contacts=contacts, demands=demands)
    for pol in ("EPIDEMIC", "BINARY_SPRAY_WAIT", "REVISION_ONLY", "LATEST_EDF_SPRAY", "PAAR"):
        m, _ = simulate_policy(trace, pol)
        assert m.causality_violations == 0
        assert m.delivered_msgs_total == 0, f"{pol} violated causality on overlapping contacts!"
        assert m.current_version_availability == 0.0

    # Non-overlapping contact [100, 120] starting right at end_ts=100 MUST deliver at 120!
    contacts_ok = contacts + [ContactEvent(2, 100, 120, 0, 1, 4096)]
    trace_ok = SimulationTrace(cfg, hq_node=0, node_ids=["000000000000a000", "000000000000a001", origin], contacts=contacts_ok, demands=demands)
    m_ok, evs = simulate_policy(trace_ok, "PAAR", record_events=True)
    assert m_ok.causality_violations == 0
    assert m_ok.delivered_msgs_total == 1
    assert evs[0]["ts"] == 120
    assert m_ok.critical_deadline_delivery == 1.0


def test_cancel_timely_delivery_and_edf_ranking():
    cfg = SimConfig(
        scenario_name="edf_cancel_probe",
        num_nodes=3,
        buffer_capacity=10,
        link_bytes_per_contact=2048,
        packet_size_bytes=512,
        initial_spray_L=4,
        checkpoint_sec=1000,
    )
    origin = "000000000000a002"
    demands = [
        # Urgent=3 but very early deadline (t=150)
        DemandEvent("a" * 32, origin, 2, "1" * 32, 1, "UPSERT", 10, 2000, 3, 512, False, 150),
        # Cancel rev=2 on req2, urgent=5, later deadline (t=600)
        DemandEvent("b" * 32, origin, 2, "2" * 32, 1, "UPSERT", 10, 2000, 2, 512, False, 900),
        DemandEvent("c" * 32, origin, 2, "2" * 32, 2, "CANCEL", 20, 2000, 5, 512, True, 600),
    ]
    # Single tight direct contact only fits 1 packet after metadata!
    contacts = [ContactEvent(0, 50, 100, 0, 2, 950)]
    trace = SimulationTrace(cfg, hq_node=0, node_ids=["000000000000a000", "000000000000a001", origin], contacts=contacts, demands=demands)

    m_edf, _ = simulate_policy(trace, "LATEST_EDF_SPRAY")
    m_paar, _ = simulate_policy(trace, "PAAR")
    assert m_edf.causality_violations == 0 and m_paar.causality_violations == 0
    # EDF picks earliest deadline (req1 rev=1, deadline=150); PAAR picks higher utility (req2 CANCEL, urg=5)
    assert m_edf.routine_on_time == 1 and m_edf.cancel_timely_delivery == 0.0
    assert m_paar.cancel_timely_delivery == 1.0 and m_paar.routine_on_time == 0


def test_all_nine_policies_deterministic_causal_and_token_conserved():
    cfg = SimConfig(scenario_name="unit", num_nodes=12, num_requests=20, revision_rate=0.3, seed=77)
    trace = generate_trace(cfg)
    for pol in ALL_POLICIES:
        m1, _ = simulate_policy(trace, pol)
        m2, _ = simulate_policy(trace, pol)
        assert m1 == m2, f"Non-deterministic output for {pol}"
        assert m1.causality_violations == 0, f"Causality violation for {pol}"
        assert m1.tokens_conserved_ok, f"Token conservation failed for {pol}"
        assert m1.max_buffer_used <= cfg.buffer_capacity
