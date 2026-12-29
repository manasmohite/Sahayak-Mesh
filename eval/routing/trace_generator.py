"""Seeded contact-trace and scripted demand-revision generator for PAAR."""
from __future__ import annotations

from dataclasses import dataclass, asdict
import hashlib
import random
from typing import Dict, List, Literal, Tuple


ContactDensity = Literal["sparse", "moderate", "dense"]


@dataclass(frozen=True)
class SimConfig:
    scenario_name: str = "reference"
    num_nodes: int = 25
    sim_duration_sec: int = 3600
    contact_density: ContactDensity = "moderate"
    buffer_capacity: int = 20
    link_bytes_per_contact: int = 4096
    packet_size_bytes: int = 512
    control_overhead_bytes: int = 96
    summary_base_bytes: int = 64
    summary_id_bytes: int = 16
    ack_bytes: int = 64
    num_requests: int = 40
    revision_rate: float = 0.20
    cancel_fraction: float = 0.25
    critical_fraction: float = 0.35
    ttl_sec: int = 2700
    critical_deadline_sec: int = 900
    routine_deadline_sec: int = 2100
    hop_limit: int = 8
    initial_spray_L: int = 4
    seed: int = 1001
    checkpoint_sec: int = 3600

    def config_hash(self) -> str:
        payload = repr(sorted(asdict(self).items())).encode("utf-8")
        return hashlib.sha256(payload).hexdigest()[:16]


@dataclass(frozen=True)
class ContactEvent:
    contact_id: int
    start_ts: int
    end_ts: int
    node_a: int
    node_b: int
    capacity_bytes: int


@dataclass(frozen=True)
class DemandEvent:
    msg_id: str
    origin_id: str
    origin_node: int
    request_id: str
    revision: int
    kind: Literal["UPSERT", "CANCEL"]
    origin_ts: int
    expires_at: int
    urgency: int
    size_bytes: int
    is_critical: bool
    deadline_ts: int


@dataclass(frozen=True)
class SimulationTrace:
    config: SimConfig
    hq_node: int
    node_ids: List[str]
    contacts: List[ContactEvent]
    demands: List[DemandEvent]


def _det_hex32(rng: random.Random) -> str:
    return f"{rng.getrandbits(128):032x}"


def _node_hex16(node_idx: int) -> str:
    return f"{node_idx + 0xA000:016x}"


def _density_params(density: ContactDensity) -> Tuple[float, float]:
    """
    Returns (contacts_per_node_per_hour, hq_encounter_prob).
    Modeled as intermittent disaster-relief shuttles bridging disconnected field zones to HQ (node 0).
    """
    if density == "sparse":
        return (5.0, 0.08)
    if density == "moderate":
        return (10.0, 0.14)
    if density == "dense":
        return (18.0, 0.22)
    raise ValueError(f"Unknown contact density: {density}")


def generate_trace(config: SimConfig) -> SimulationTrace:
    rng = random.Random(config.seed)
    n = config.num_nodes
    assert n >= 3, "Need at least 3 nodes (HQ + field + relay)"
    hq_node = 0
    node_ids = [_node_hex16(i) for i in range(n)]

    # Split non-HQ nodes: ~25% shuttle relays that visit HQ, ~75% field nodes rarely/never reaching HQ directly
    num_relays = max(1, (n - 1) // 4)
    relay_nodes = list(range(1, 1 + num_relays))
    field_nodes = list(range(1 + num_relays, n))
    if not field_nodes:
        field_nodes = list(range(1, n))

    contacts_per_node, hq_prob = _density_params(config.contact_density)
    hours = config.sim_duration_sec / 3600.0
    total_contacts = max(10, int(round(n * contacts_per_node * hours * 0.5)))

    contacts_raw: List[Tuple[int, int, int, int, int]] = []
    for _ in range(total_contacts):
        start = rng.randint(10, max(11, config.sim_duration_sec - 60))
        dur = rng.randint(20, 90)
        end = min(config.sim_duration_sec, start + dur)

        r = rng.random()
        if r < hq_prob:
            # Relay reaches HQ gateway; rare direct field->HQ contact
            if rng.random() < 0.85:
                a, b = hq_node, rng.choice(relay_nodes)
            else:
                a, b = hq_node, rng.choice(field_nodes)
        elif r < hq_prob + 0.55:
            # Field node meets shuttle relay
            a, b = rng.choice(field_nodes), rng.choice(relay_nodes)
        else:
            # Field-field or relay-relay opportunistic encounter
            a, b = rng.sample(range(1, n), 2)

        if a > b:
            a, b = b, a
        # Slight jitter around configured finite contact byte budget
        cap = max(config.packet_size_bytes + 256, int(config.link_bytes_per_contact * rng.uniform(0.85, 1.15)))
        contacts_raw.append((start, end, a, b, cap))

    contacts_raw.sort(key=lambda c: (c[0], c[1], c[2], c[3]))
    contacts = [
        ContactEvent(contact_id=i, start_ts=c[0], end_ts=c[1], node_a=c[2], node_b=c[3], capacity_bytes=c[4])
        for i, c in enumerate(contacts_raw)
    ]

    # Scripted confirmed demand updates (independent of SLM or HQ allocation)
    demands: List[DemandEvent] = []
    gen_window = max(60, int(config.sim_duration_sec * 0.65))
    for _ in range(config.num_requests):
        origin_node = rng.choice(field_nodes)
        origin_id = node_ids[origin_node]
        request_id = _det_hex32(rng)
        is_critical = rng.random() < config.critical_fraction
        urg = rng.choice([4, 5]) if is_critical else rng.choice([1, 2, 3])
        base_ts = rng.randint(0, gen_window)
        size = max(256, int(config.packet_size_bytes * rng.uniform(0.85, 1.15)))
        deadline = base_ts + (config.critical_deadline_sec if is_critical else config.routine_deadline_sec)

        demands.append(
            DemandEvent(
                msg_id=_det_hex32(rng),
                origin_id=origin_id,
                origin_node=origin_node,
                request_id=request_id,
                revision=1,
                kind="UPSERT",
                origin_ts=base_ts,
                expires_at=base_ts + config.ttl_sec,
                urgency=urg,
                size_bytes=size,
                is_critical=is_critical,
                deadline_ts=deadline,
            )
        )

        # Optional subsequent revisions (UPSERT correction or CANCEL tombstone)
        if rng.random() < config.revision_rate:
            n_revs = 2 if rng.random() < 0.35 else 1
            prev_ts = base_ts
            for rev in range(2, 2 + n_revs):
                rev_ts = min(config.checkpoint_sec - 120, prev_ts + rng.randint(90, 480))
                if rev_ts <= prev_ts:
                    break
                is_cancel = (rev == 1 + n_revs) and (rng.random() < config.cancel_fraction)
                rev_urg = urg if not is_cancel else max(urg, 4)
                rev_critical = is_critical or is_cancel or rev_urg >= 4
                rev_deadline = rev_ts + (config.critical_deadline_sec if rev_critical else config.routine_deadline_sec)
                demands.append(
                    DemandEvent(
                        msg_id=_det_hex32(rng),
                        origin_id=origin_id,
                        origin_node=origin_node,
                        request_id=request_id,
                        revision=rev,
                        kind="CANCEL" if is_cancel else "UPSERT",
                        origin_ts=rev_ts,
                        expires_at=rev_ts + config.ttl_sec,
                        urgency=rev_urg,
                        size_bytes=size,
                        is_critical=rev_critical,
                        deadline_ts=rev_deadline,
                    )
                )
                prev_ts = rev_ts

    demands.sort(key=lambda d: (d.origin_ts, d.origin_id, d.request_id, d.revision, d.msg_id))
    return SimulationTrace(config=config, hq_node=hq_node, node_ids=node_ids, contacts=contacts, demands=demands)
