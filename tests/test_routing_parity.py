"""Cross-language parity test: Python simulator/policy vs golden trace (mirrored in Kotlin RoutingParityTest.kt)."""
import json
from pathlib import Path

from eval.routing.policies import compute_utility
from eval.routing.simulator import NodeState
from eval.routing.trace_generator import DemandEvent

ROOT = Path(__file__).resolve().parents[1]
TRACE = json.loads((ROOT / "shared" / "fixtures" / "routing_parity_trace.json").read_text())


def test_python_matches_golden_routing_parity_trace():
    L = TRACE["initial_spray_L"]
    weights = tuple(TRACE["utility_weights"])
    nodes = {name: NodeState(i, buffer_capacity=10) for i, name in enumerate(TRACE["nodes"].keys())}

    # Originate all demands on F1
    for d in TRACE["demands"]:
        ev = DemandEvent(
            msg_id=d["msg_id"],
            origin_id=d["origin_id"],
            origin_node=2,
            request_id=d["request_id"],
            revision=d["revision"],
            kind=d["kind"],
            origin_ts=d["origin_ts"],
            expires_at=d["expires_at"],
            urgency=d["urgency"],
            size_bytes=512,
            is_critical=d["urgency"] >= 4,
            deadline_ts=d["origin_ts"] + 900,
        )
        assert nodes["F1"].insert(ev, hop_count=0, initial_tokens=L, now_sec=d["origin_ts"], suppress_older=True)

    for contact, expected in zip(TRACE["contacts"], TRACE["expected_decisions"]):
        sender = nodes[contact["sender"]]
        recv = nodes[contact["receiver"]]
        now = contact["ts"]
        is_dest = contact["is_dest"]

        cands = []
        for mid, e in sender.outbox.items():
            d = e.demand
            if d.expires_at < now or mid in sender.hq_acked or mid in recv.seen or e.suppressed:
                continue
            hw = recv.highwater.get((d.origin_id, d.request_id))
            if hw is not None and d.revision <= hw[0]:
                continue
            if not is_dest and e.tokens_remaining <= 1:
                continue
            u = compute_utility(d.urgency, d.revision, d.kind, d.origin_ts, d.expires_at, now, weights=weights)
            cands.append((-u, d.origin_ts, mid, e))
        cands.sort(key=lambda x: (x[0], x[1], x[2]))

        got_ids, got_grants, got_after = [], [], []
        for _, _, mid, e in cands:
            grant = 0 if is_dest else (e.tokens_remaining // 2)
            if not is_dest:
                e.tokens_remaining -= grant
            accepted = recv.insert(e.demand, e.hop_count + 1, grant, now, suppress_older=True)
            assert accepted
            if is_dest:
                sender.hq_acked.add(mid)
                recv.hq_acked.add(mid)
            got_ids.append(mid)
            got_grants.append(grant)
            got_after.append(e.tokens_remaining)

        assert got_ids == expected["ordered_msg_ids"], contact["id"]
        assert got_grants == expected["tokens_granted"], contact["id"]
        assert got_after == expected["sender_tokens_after"], contact["id"]

    # Check HQ high-water state
    hq_hw = {f"{k[0]}:{k[1]}": v[0] for k, v in nodes["HQ"].highwater.items()}
    assert hq_hw == TRACE["expected_hq_highwater"]
