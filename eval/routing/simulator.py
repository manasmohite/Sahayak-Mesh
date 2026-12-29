"""Deterministic discrete-event DTN simulator for PAAR and baseline policies."""
from __future__ import annotations

from dataclasses import dataclass
import heapq
import math
from typing import Dict, List, Optional, Set, Tuple

from eval.routing.policies import POLICY_SPECS, PolicyName, compute_utility
from eval.routing.trace_generator import ContactEvent, DemandEvent, SimulationTrace


@dataclass
class BufferedEntry:
    demand: DemandEvent
    hop_count: int
    tokens_remaining: int
    suppressed: bool
    inserted_ts: int


@dataclass
class RunMetrics:
    scenario_name: str
    policy: str
    seed: int
    num_nodes: int
    contact_density: str
    buffer_capacity: int
    revision_rate: float
    initial_spray_L: int
    config_hash: str
    critical_total: int
    critical_on_time: int
    critical_deadline_delivery: float
    routine_total: int
    routine_on_time: int
    routine_deadline_delivery: float
    total_keys_at_checkpoint: int
    current_keys_delivered: int
    current_version_availability: float
    zero_current_flag: int
    delivered_msgs_total: int
    undelivered_msgs_fraction: float
    p50_latency_sec: Optional[float]
    p95_latency_sec: Optional[float]
    duplicate_or_stale_forward_rate: float
    total_forwards: int
    dup_or_stale_forwards: int
    total_bytes: int
    data_bytes: int
    control_bytes: int
    bytes_per_current_report: Optional[float]
    max_buffer_used: int
    tokens_conserved_ok: bool


def _percentile(values: List[float], pct: float) -> Optional[float]:
    if not values:
        return None
    s = sorted(values)
    idx = (len(s) - 1) * (pct / 100.0)
    lo = int(math.floor(idx))
    hi = int(math.ceil(idx))
    if lo == hi:
        return s[lo]
    frac = idx - lo
    return s[lo] * (1.0 - frac) + s[hi] * frac


class NodeState:
    def __init__(self, node_idx: int, buffer_capacity: int):
        self.node_idx = node_idx
        self.buffer_capacity = buffer_capacity
        self.outbox: Dict[str, BufferedEntry] = {}
        self.seen: Set[str] = set()
        self.highwater: Dict[Tuple[str, str], Tuple[int, str, str]] = {}  # (origin, req) -> (rev, kind, msg_id)
        self.hq_acked: Set[str] = set()
        self.max_buffer_used = 0

    def _evict_for_insert(self, now_sec: int, incoming_is_cancel: bool) -> None:
        # 1. Evict expired messages; retain highwater metadata
        expired = [mid for mid, e in self.outbox.items() if e.demand.expires_at < now_sec]
        for mid in expired:
            del self.outbox[mid]
        if len(self.outbox) < self.buffer_capacity:
            return

        # 2. Evict suppressed messages first
        suppressed = sorted(
            [e for e in self.outbox.values() if e.suppressed],
            key=lambda e: (e.inserted_ts, e.demand.msg_id),
        )
        for e in suppressed:
            if len(self.outbox) < self.buffer_capacity:
                return
            del self.outbox[e.demand.msg_id]

        # 3. Evict lowest-urgency, highest-hop, oldest non-tombstone
        candidates = sorted(
            [e for e in self.outbox.values() if incoming_is_cancel or e.demand.kind != "CANCEL"],
            key=lambda e: (e.demand.urgency, -e.hop_count, e.inserted_ts, e.demand.msg_id),
        )
        for e in candidates:
            if len(self.outbox) < self.buffer_capacity:
                return
            del self.outbox[e.demand.msg_id]

    def insert(
        self,
        demand: DemandEvent,
        hop_count: int,
        initial_tokens: int,
        now_sec: int,
        suppress_older: bool,
    ) -> bool:
        mid = demand.msg_id
        if mid in self.seen:
            return False

        key = (demand.origin_id, demand.request_id)
        hw = self.highwater.get(key)
        if suppress_older and hw is not None and demand.revision <= hw[0]:
            self.seen.add(mid)
            return False

        self._evict_for_insert(now_sec, incoming_is_cancel=(demand.kind == "CANCEL"))
        if len(self.outbox) >= self.buffer_capacity:
            return False

        self.seen.add(mid)
        if suppress_older:
            for e in self.outbox.values():
                if (
                    e.demand.origin_id == demand.origin_id
                    and e.demand.request_id == demand.request_id
                    and e.demand.revision < demand.revision
                ):
                    e.suppressed = True

        self.outbox[mid] = BufferedEntry(
            demand=demand,
            hop_count=hop_count,
            tokens_remaining=max(0, initial_tokens),
            suppressed=False,
            inserted_ts=now_sec,
        )
        if hw is None or demand.revision > hw[0]:
            self.highwater[key] = (demand.revision, demand.kind, mid)

        if len(self.outbox) > self.max_buffer_used:
            self.max_buffer_used = len(self.outbox)
        return True


def simulate_policy(
    trace: SimulationTrace,
    policy_name: PolicyName,
    record_events: bool = False,
) -> Tuple[RunMetrics, List[dict]]:
    cfg = trace.config
    spec = POLICY_SPECS[policy_name]
    n = cfg.num_nodes
    hq = trace.hq_node
    nodes = [NodeState(i, cfg.buffer_capacity) for i in range(n)]
    # HQ stores complete archive of authorized latest revisions for evaluation checkpoints.
    hq_highwater: Dict[Tuple[str, str], int] = {}
    hq_delivered_at: Dict[str, int] = {}
    hq_acked_global: Set[str] = set()
    # Ground-truth latest generated revision per key as of checkpoint
    latest_generated: Dict[Tuple[str, str], DemandEvent] = {}
    generated_demands: Dict[str, DemandEvent] = {}

    # Priority event queue: (timestamp, kind_order, tie_id, payload)
    # kind_order: 0 = demand generation, 1 = contact encounter
    events: List[Tuple[int, int, int, object]] = []
    for idx, d in enumerate(trace.demands):
        heapq.heappush(events, (d.origin_ts, 0, idx, d))
    for c in trace.contacts:
        heapq.heappush(events, (c.start_ts, 1, c.contact_id, c))

    data_bytes = 0
    control_bytes = 0
    total_forwards = 0
    dup_or_stale_forwards = 0
    event_log: List[dict] = []

    def transfer_one_way(sender_idx: int, recv_idx: int, contact: ContactEvent, budget_left: int) -> int:
        nonlocal data_bytes, control_bytes, total_forwards, dup_or_stale_forwards
        is_dest = recv_idx == hq
        if not spec.allow_relay and not is_dest:
            return budget_left

        sender = nodes[sender_idx]
        recv = nodes[recv_idx]
        now = contact.start_ts

        # Exchange summary vector cost (one-way contribution)
        active_sender_ids = [
            mid for mid, e in sender.outbox.items()
            if e.demand.expires_at >= now and (not spec.use_revision_suppression or not e.suppressed)
        ]
        sv_cost = cfg.summary_base_bytes + len(active_sender_ids) * cfg.summary_id_bytes
        if sv_cost > budget_left:
            return 0
        budget_left -= sv_cost
        control_bytes += sv_cost

        # Sync HQ delivery ACKs between peers
        if recv.hq_acked:
            sender.hq_acked.update(recv.hq_acked)
        if sender.hq_acked:
            recv.hq_acked.update(sender.hq_acked)

        # Build eligible candidates
        candidates: List[Tuple[float, int, str, BufferedEntry]] = []
        for mid, entry in sender.outbox.items():
            d = entry.demand
            if d.expires_at < now:
                continue
            if mid in sender.hq_acked or mid in recv.seen:
                continue
            if entry.hop_count >= cfg.hop_limit:
                continue
            if spec.use_revision_suppression:
                if entry.suppressed:
                    continue
                key = (d.origin_id, d.request_id)
                r_hw = recv.highwater.get(key)
                if r_hw is not None and d.revision <= r_hw[0]:
                    continue
            if spec.use_spray_tokens and not is_dest and entry.tokens_remaining <= 1:
                continue

            if spec.use_priority_ranking:
                u = compute_utility(d.urgency, d.revision, d.kind, d.origin_ts, d.expires_at, now)
                candidates.append((-u, d.origin_ts, mid, entry))
            else:
                candidates.append((0.0, d.origin_ts, mid, entry))

        candidates.sort(key=lambda x: (x[0], x[1], x[2]))

        for _, _, mid, entry in candidates:
            d = entry.demand
            pkt_cost = d.size_bytes + cfg.control_overhead_bytes
            ack_cost = cfg.ack_bytes
            if pkt_cost + ack_cost > budget_left:
                continue

            # Check whether this forward is duplicate or stale relative to global latest generated/seen
            key = (d.origin_id, d.request_id)
            is_stale_or_dup = False
            if mid in recv.seen:
                is_stale_or_dup = True
            elif key in recv.highwater and d.revision <= recv.highwater[key][0]:
                is_stale_or_dup = True
            elif mid in hq_acked_global:
                is_stale_or_dup = True

            # Token split: floor(n/2) granted, ceil(n/2) retained; direct HQ consumes 0 relay tokens
            if spec.use_spray_tokens and not is_dest:
                grant = entry.tokens_remaining // 2
                if grant < 1:
                    continue
                entry.tokens_remaining -= grant
            else:
                grant = 0

            budget_left -= (pkt_cost + ack_cost)
            data_bytes += d.size_bytes
            control_bytes += cfg.control_overhead_bytes + ack_cost
            total_forwards += 1
            if is_stale_or_dup:
                dup_or_stale_forwards += 1

            # Receiver commits atomically
            accepted = recv.insert(
                demand=d,
                hop_count=entry.hop_count + 1,
                initial_tokens=grant if spec.use_spray_tokens else 0,
                now_sec=now,
                suppress_older=spec.use_revision_suppression or is_dest,
            )

            if is_dest and accepted:
                hq_delivered_at.setdefault(mid, contact.end_ts)
                hq_acked_global.add(mid)
                sender.hq_acked.add(mid)
                recv.hq_acked.add(mid)
                prev_hq = hq_highwater.get(key)
                if prev_hq is None or d.revision > prev_hq:
                    hq_highwater[key] = d.revision
                if record_events and len(event_log) < 2000:
                    event_log.append({
                        "ts": contact.end_ts,
                        "policy": policy_name,
                        "event": "hq_delivered",
                        "msg_id": mid,
                        "request_id": d.request_id,
                        "revision": d.revision,
                        "kind": d.kind,
                        "hops": entry.hop_count + 1,
                        "latency_sec": contact.end_ts - d.origin_ts,
                        "is_critical": d.is_critical,
                    })
            elif not accepted and spec.use_spray_tokens and not is_dest:
                # Cooperative peer explicitly rejected (e.g. buffer full) -> sender keeps tokens
                entry.tokens_remaining += grant

        return budget_left

    while events:
        ts, kind_ord, _, obj = heapq.heappop(events)
        if ts > cfg.checkpoint_sec:
            break
        if kind_ord == 0:
            d: DemandEvent = obj  # type: ignore[assignment]
            generated_demands[d.msg_id] = d
            key = (d.origin_id, d.request_id)
            prev_gen = latest_generated.get(key)
            if prev_gen is None or d.revision > prev_gen.revision:
                latest_generated[key] = d
            init_tokens = cfg.initial_spray_L if spec.use_spray_tokens else 0
            nodes[d.origin_node].insert(
                demand=d,
                hop_count=0,
                initial_tokens=init_tokens,
                now_sec=ts,
                suppress_older=spec.use_revision_suppression,
            )
        else:
            c: ContactEvent = obj  # type: ignore[assignment]
            half_cap = c.capacity_bytes // 2
            left_ab = transfer_one_way(c.node_a, c.node_b, c, half_cap)
            transfer_one_way(c.node_b, c.node_a, c, c.capacity_bytes - half_cap + left_ab)

    # Verify strict token conservation invariant for spray policies
    tokens_ok = True
    if spec.use_spray_tokens:
        for mid, d in generated_demands.items():
            held_sum = sum(
                node.outbox[mid].tokens_remaining
                for idx, node in enumerate(nodes)
                if idx != hq and mid in node.outbox
            )
            if held_sum > cfg.initial_spray_L:
                tokens_ok = False
                break

    # Compute metrics
    critical_total = 0
    critical_on_time = 0
    routine_total = 0
    routine_on_time = 0
    latencies: List[float] = []
    delivered_msgs = 0

    for mid, d in generated_demands.items():
        deliv_ts = hq_delivered_at.get(mid)
        if deliv_ts is not None:
            delivered_msgs += 1
            latencies.append(float(deliv_ts - d.origin_ts))
        if d.is_critical:
            critical_total += 1
            if deliv_ts is not None and deliv_ts <= d.deadline_ts:
                critical_on_time += 1
        else:
            routine_total += 1
            if deliv_ts is not None and deliv_ts <= d.deadline_ts:
                routine_on_time += 1

    total_keys = len(latest_generated)
    current_keys_delivered = sum(
        1 for key, latest_d in latest_generated.items()
        if hq_highwater.get(key) == latest_d.revision
    )
    total_bytes = data_bytes + control_bytes
    bytes_per_current = (total_bytes / current_keys_delivered) if current_keys_delivered > 0 else None
    max_buf = max((node.max_buffer_used for idx, node in enumerate(nodes) if idx != hq), default=0)

    metrics = RunMetrics(
        scenario_name=cfg.scenario_name,
        policy=policy_name,
        seed=cfg.seed,
        num_nodes=cfg.num_nodes,
        contact_density=cfg.contact_density,
        buffer_capacity=cfg.buffer_capacity,
        revision_rate=cfg.revision_rate,
        initial_spray_L=cfg.initial_spray_L,
        config_hash=cfg.config_hash(),
        critical_total=critical_total,
        critical_on_time=critical_on_time,
        critical_deadline_delivery=(critical_on_time / critical_total) if critical_total else 0.0,
        routine_total=routine_total,
        routine_on_time=routine_on_time,
        routine_deadline_delivery=(routine_on_time / routine_total) if routine_total else 0.0,
        total_keys_at_checkpoint=total_keys,
        current_keys_delivered=current_keys_delivered,
        current_version_availability=(current_keys_delivered / total_keys) if total_keys else 0.0,
        zero_current_flag=1 if current_keys_delivered == 0 else 0,
        delivered_msgs_total=delivered_msgs,
        undelivered_msgs_fraction=(1.0 - delivered_msgs / len(generated_demands)) if generated_demands else 0.0,
        p50_latency_sec=_percentile(latencies, 50.0),
        p95_latency_sec=_percentile(latencies, 95.0),
        duplicate_or_stale_forward_rate=(dup_or_stale_forwards / total_forwards) if total_forwards else 0.0,
        total_forwards=total_forwards,
        dup_or_stale_forwards=dup_or_stale_forwards,
        total_bytes=total_bytes,
        data_bytes=data_bytes,
        control_bytes=control_bytes,
        bytes_per_current_report=bytes_per_current,
        max_buffer_used=max_buf,
        tokens_conserved_ok=tokens_ok,
    )
    return metrics, event_log
