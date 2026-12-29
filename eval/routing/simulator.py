"""Deterministic discrete-event DTN simulator for PAAR and baseline policies.

Baselines included under identical TTL, buffer cap, hop limit, contact byte budget,
summary-vector overhead, and ACK overhead:
- DIRECT
- EPIDEMIC
- BINARY_SPRAY_WAIT (primary comparison baseline)
- PROPHET (Lindgren et al., delivery predictability forwarding)
- MAXPROP (Burgess et al., path-cost + hop-count priority & eviction)
- PRIORITY_ONLY (utility + spray tokens, no relay revision suppression)
- REVISION_ONLY (revision suppression + spray tokens, FIFO ordering)
- PAAR (utility + revision suppression + conserved binary spray tokens)

Threat-model note: Simulation assumes cooperating trusted relays. Without verified
cryptographic origin signatures, a malicious relay could forge a CANCEL revision.
"""
from __future__ import annotations

from dataclasses import dataclass
import heapq
import math
from typing import Dict, List, Optional, Set, Tuple

from eval.routing.hw_codec import HW_ENTRY_BYTES
from eval.routing.policies import (
    DEFAULT_UTILITY_WEIGHTS,
    POLICY_SPECS,
    PolicyName,
    compute_utility,
)
from eval.routing.trace_generator import ContactEvent, DemandEvent, SimulationTrace

# PRoPHET standard parameters (RFC 6693 defaults)
PROPHET_P_INIT = 0.75
PROPHET_BETA = 0.25
PROPHET_GAMMA = 0.98
PROPHET_AGE_UNIT_SEC = 60.0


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
    utility_weights: str
    config_hash: str
    # Primary metrics
    critical_total: int
    critical_on_time: int
    critical_deadline_delivery: float
    total_keys_at_checkpoint: int
    current_keys_delivered: int
    current_version_availability: float
    zero_current_flag: int
    # Secondary delivery metrics
    routine_total: int
    routine_on_time: int
    routine_deadline_delivery: float
    delivered_msgs_total: int
    total_msgs_generated: int
    undelivered_msgs_fraction: float
    p50_latency_sec: Optional[float]
    p95_latency_sec: Optional[float]
    # Disaggregated forwarding & waste metrics (fixes prior conflated metric!)
    total_forwards: int
    duplicate_msg_forwards: int
    stale_recv_hw_forwards: int
    stale_vs_gen_forwards: int
    stale_revision_vs_gen_rate: Optional[float]
    post_hq_ack_forwards: int
    post_hq_ack_rate: Optional[float]
    suppressed_skips_sender: int
    suppressed_skips_recv_hw: int
    # Communication cost metrics (raw totals always reported alongside ratio!)
    total_bytes: int
    data_bytes: int
    control_bytes: int
    ack_sync_bytes: int
    hw_table_bytes: int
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
        self.highwater: Dict[Tuple[str, str], Tuple[int, str, str]] = {}
        self.hq_acked: Set[str] = set()
        self.max_buffer_used = 0
        # PRoPHET delivery predictability table: dest_node -> P in [0, 1]
        self.predictability: Dict[int, float] = {}
        self.last_pred_age_ts: int = 0
        # MaxProp meeting counts: peer_node -> float (exponentially normalized)
        self.meeting_freq: Dict[int, float] = {}

    def age_predictabilities(self, now_sec: int) -> None:
        dt = now_sec - self.last_pred_age_ts
        if dt <= 0:
            return
        k = dt / PROPHET_AGE_UNIT_SEC
        factor = PROPHET_GAMMA ** k
        for dest in list(self.predictability.keys()):
            self.predictability[dest] *= factor
        self.last_pred_age_ts = now_sec

    def update_prophet_encounter(self, peer_idx: int, peer_preds: Dict[int, float], now_sec: int) -> None:
        self.age_predictabilities(now_sec)
        p_old = self.predictability.get(peer_idx, 0.0)
        p_direct = p_old + (1.0 - p_old) * PROPHET_P_INIT
        self.predictability[peer_idx] = p_direct
        for dest, p_peer_dest in peer_preds.items():
            if dest == self.node_idx or dest == peer_idx:
                continue
            cur = self.predictability.get(dest, 0.0)
            trans = p_direct * p_peer_dest * PROPHET_BETA
            if trans > cur:
                self.predictability[dest] = trans

    def update_maxprop_encounter(self, peer_idx: int) -> None:
        self.meeting_freq[peer_idx] = self.meeting_freq.get(peer_idx, 0.0) + 1.0
        total = sum(self.meeting_freq.values())
        if total > 0:
            for k in list(self.meeting_freq.keys()):
                self.meeting_freq[k] /= total

    def _evict_for_insert(
        self,
        now_sec: int,
        incoming_is_cancel: bool,
        maxprop_mode: bool = False,
    ) -> None:
        # 1. Evict expired messages first; retain high-water metadata
        expired = [mid for mid, e in self.outbox.items() if e.demand.expires_at < now_sec]
        for mid in expired:
            del self.outbox[mid]
        if len(self.outbox) < self.buffer_capacity:
            return

        # 2. Evict suppressed messages first (only present in revision-aware policies)
        suppressed = sorted(
            [e for e in self.outbox.values() if e.suppressed],
            key=lambda e: (e.inserted_ts, e.demand.msg_id),
        )
        for e in suppressed:
            if len(self.outbox) < self.buffer_capacity:
                return
            del self.outbox[e.demand.msg_id]

        # 3. Policy eviction
        if maxprop_mode:
            # MaxProp drops highest hop-count packets first (oldest tie-break)
            candidates = sorted(
                list(self.outbox.values()),
                key=lambda e: (-e.hop_count, e.inserted_ts, e.demand.msg_id),
            )
        else:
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
        maxprop_mode: bool = False,
    ) -> bool:
        mid = demand.msg_id
        if mid in self.seen:
            return False

        key = (demand.origin_id, demand.request_id)
        hw = self.highwater.get(key)
        if suppress_older and hw is not None and demand.revision <= hw[0]:
            self.seen.add(mid)
            return False

        self._evict_for_insert(
            now_sec,
            incoming_is_cancel=(demand.kind == "CANCEL"),
            maxprop_mode=maxprop_mode,
        )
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


def _maxprop_hq_cost(nodes: List[NodeState], src_idx: int, hq_idx: int) -> float:
    """Shortest path cost from src_idx to hq_idx using edge weight (1 - f(u,v))."""
    if src_idx == hq_idx:
        return 0.0
    dist: Dict[int, float] = {src_idx: 0.0}
    pq: List[Tuple[float, int]] = [(0.0, src_idx)]
    while pq:
        cost, u = heapq.heappop(pq)
        if u == hq_idx:
            return cost
        if cost > dist.get(u, math.inf):
            continue
        for v, prob in nodes[u].meeting_freq.items():
            w = max(0.0, 1.0 - prob)
            nc = cost + w
            if nc < dist.get(v, math.inf):
                dist[v] = nc
                heapq.heappush(pq, (nc, v))
    return math.inf


def simulate_policy(
    trace: SimulationTrace,
    policy_name: PolicyName,
    record_events: bool = False,
    utility_weights: Tuple[float, float, float] = DEFAULT_UTILITY_WEIGHTS,
) -> Tuple[RunMetrics, List[dict]]:
    cfg = trace.config
    spec = POLICY_SPECS[policy_name]
    n = cfg.num_nodes
    hq = trace.hq_node
    nodes = [NodeState(i, cfg.buffer_capacity) for i in range(n)]
    hq_highwater: Dict[Tuple[str, str], int] = {}
    hq_delivered_at: Dict[str, int] = {}
    hq_acked_global: Set[str] = set()
    latest_generated: Dict[Tuple[str, str], DemandEvent] = {}
    latest_gen_rev_at_time: Dict[Tuple[str, str], int] = {}
    generated_demands: Dict[str, DemandEvent] = {}

    events: List[Tuple[int, int, int, object]] = []
    for idx, d in enumerate(trace.demands):
        heapq.heappush(events, (d.origin_ts, 0, idx, d))
    for c in trace.contacts:
        heapq.heappush(events, (c.start_ts, 1, c.contact_id, c))

    data_bytes = 0
    control_bytes = 0
    ack_sync_bytes = 0
    hw_table_bytes = 0
    total_forwards = 0
    duplicate_msg_forwards = 0
    stale_recv_hw_forwards = 0
    stale_vs_gen_forwards = 0
    post_hq_ack_forwards = 0
    suppressed_skips_sender = 0
    suppressed_skips_recv_hw = 0
    event_log: List[dict] = []

    def transfer_one_way(sender_idx: int, recv_idx: int, contact: ContactEvent, budget_left: int) -> int:
        nonlocal data_bytes, control_bytes, ack_sync_bytes, hw_table_bytes, total_forwards
        nonlocal duplicate_msg_forwards, stale_recv_hw_forwards, stale_vs_gen_forwards
        nonlocal post_hq_ack_forwards, suppressed_skips_sender, suppressed_skips_recv_hw

        is_dest = recv_idx == hq
        if not spec.allow_relay and not is_dest:
            return budget_left

        sender = nodes[sender_idx]
        recv = nodes[recv_idx]
        now = contact.start_ts

        # Exchange summary vector cost INCLUDING:
        #  1) base framing
        #  2) active held msg_ids (16 bytes each)
        #  3) HQ-delivered ACK IDs synced (16 bytes each)
        #  4) compact 10-byte/entry high-water table (revision-aware policies only)
        active_sender_ids = [
            mid for mid, e in sender.outbox.items()
            if e.demand.expires_at >= now and (not spec.use_revision_suppression or not e.suppressed)
        ]
        ack_cost_sv = len(sender.hq_acked) * cfg.summary_id_bytes
        hw_cost_sv = (len(sender.highwater) * HW_ENTRY_BYTES) if spec.use_revision_suppression else 0
        sv_cost = cfg.summary_base_bytes + len(active_sender_ids) * cfg.summary_id_bytes + ack_cost_sv + hw_cost_sv
        if sv_cost > budget_left:
            return 0
        budget_left -= sv_cost
        control_bytes += sv_cost
        ack_sync_bytes += ack_cost_sv
        hw_table_bytes += hw_cost_sv

        # Sync HQ delivery ACKs between peers
        if recv.hq_acked:
            sender.hq_acked.update(recv.hq_acked)
        if sender.hq_acked:
            recv.hq_acked.update(sender.hq_acked)

        # PRoPHET forwarding gate: only forward to relay with strictly higher HQ predictability
        if spec.ranking_mode == "prophet" and not is_dest:
            sender.age_predictabilities(now)
            recv.age_predictabilities(now)
            p_sender_hq = sender.predictability.get(hq, 0.0)
            p_recv_hq = recv.predictability.get(hq, 0.0)
            if p_recv_hq <= p_sender_hq:
                return budget_left

        # MaxProp receiver path cost (cached per contact direction)
        maxprop_rank_key = 0.0
        if spec.ranking_mode == "maxprop" and not is_dest:
            maxprop_rank_key = _maxprop_hq_cost(nodes, recv_idx, hq)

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
                    suppressed_skips_sender += 1
                    continue
                key = (d.origin_id, d.request_id)
                r_hw = recv.highwater.get(key)
                if r_hw is not None and d.revision <= r_hw[0]:
                    suppressed_skips_recv_hw += 1
                    continue
            if spec.use_spray_tokens and not is_dest and entry.tokens_remaining <= 1:
                continue

            if spec.ranking_mode == "utility":
                u = compute_utility(
                    d.urgency, d.revision, d.kind, d.origin_ts, d.expires_at, now, weights=utility_weights
                )
                candidates.append((-u, d.origin_ts, mid, entry))
            elif spec.ranking_mode == "maxprop":
                # Lower hop count first, then lower estimated HQ path cost
                candidates.append((entry.hop_count + 0.01 * min(maxprop_rank_key, 99.0), d.origin_ts, mid, entry))
            else:
                candidates.append((0.0, d.origin_ts, mid, entry))

        candidates.sort(key=lambda x: (x[0], x[1], x[2]))

        for _, _, mid, entry in candidates:
            d = entry.demand
            pkt_cost = d.size_bytes + cfg.control_overhead_bytes
            ack_cost = cfg.ack_bytes
            if pkt_cost + ack_cost > budget_left:
                continue

            key = (d.origin_id, d.request_id)
            is_dup = mid in recv.seen
            is_stale_recv_hw = (key in recv.highwater) and (d.revision <= recv.highwater[key][0])
            is_stale_vs_gen = d.revision < latest_gen_rev_at_time.get(key, d.revision)
            is_post_hq_ack = mid in hq_acked_global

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
            if is_dup:
                duplicate_msg_forwards += 1
            if is_stale_recv_hw:
                stale_recv_hw_forwards += 1
            if is_stale_vs_gen:
                stale_vs_gen_forwards += 1
            if is_post_hq_ack:
                post_hq_ack_forwards += 1

            accepted = recv.insert(
                demand=d,
                hop_count=entry.hop_count + 1,
                initial_tokens=grant if spec.use_spray_tokens else 0,
                now_sec=now,
                suppress_older=spec.use_revision_suppression or is_dest,
                maxprop_mode=(spec.ranking_mode == "maxprop"),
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
            latest_gen_rev_at_time[key] = max(latest_gen_rev_at_time.get(key, 0), d.revision)
            init_tokens = cfg.initial_spray_L if spec.use_spray_tokens else 0
            nodes[d.origin_node].insert(
                demand=d,
                hop_count=0,
                initial_tokens=init_tokens,
                now_sec=ts,
                suppress_older=spec.use_revision_suppression,
                maxprop_mode=(spec.ranking_mode == "maxprop"),
            )
        else:
            c: ContactEvent = obj  # type: ignore[assignment]
            # Update PRoPHET / MaxProp encounter metadata symmetrically on contact
            if spec.ranking_mode == "prophet":
                nodes[c.node_a].age_predictabilities(c.start_ts)
                nodes[c.node_b].age_predictabilities(c.start_ts)
                snap_a = dict(nodes[c.node_a].predictability)
                snap_b = dict(nodes[c.node_b].predictability)
                nodes[c.node_a].update_prophet_encounter(c.node_b, snap_b, c.start_ts)
                nodes[c.node_b].update_prophet_encounter(c.node_a, snap_a, c.start_ts)
            elif spec.ranking_mode == "maxprop":
                nodes[c.node_a].update_maxprop_encounter(c.node_b)
                nodes[c.node_b].update_maxprop_encounter(c.node_a)

            half_cap = c.capacity_bytes // 2
            left_ab = transfer_one_way(c.node_a, c.node_b, c, half_cap)
            transfer_one_way(c.node_b, c.node_a, c, c.capacity_bytes - half_cap + left_ab)

    # Strict token conservation check for spray-based policies
    tokens_ok = True
    if spec.use_spray_tokens:
        for mid in generated_demands:
            held_sum = sum(
                node.outbox[mid].tokens_remaining
                for idx, node in enumerate(nodes)
                if idx != hq and mid in node.outbox
            )
            if held_sum > cfg.initial_spray_L:
                tokens_ok = False
                break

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
        utility_weights=f"{utility_weights[0]}/{utility_weights[1]}/{utility_weights[2]}",
        config_hash=cfg.config_hash(),
        critical_total=critical_total,
        critical_on_time=critical_on_time,
        critical_deadline_delivery=(critical_on_time / critical_total) if critical_total else 0.0,
        total_keys_at_checkpoint=total_keys,
        current_keys_delivered=current_keys_delivered,
        current_version_availability=(current_keys_delivered / total_keys) if total_keys else 0.0,
        zero_current_flag=1 if current_keys_delivered == 0 else 0,
        routine_total=routine_total,
        routine_on_time=routine_on_time,
        routine_deadline_delivery=(routine_on_time / routine_total) if routine_total else 0.0,
        delivered_msgs_total=delivered_msgs,
        total_msgs_generated=len(generated_demands),
        undelivered_msgs_fraction=(1.0 - delivered_msgs / len(generated_demands)) if generated_demands else 0.0,
        p50_latency_sec=_percentile(latencies, 50.0),
        p95_latency_sec=_percentile(latencies, 95.0),
        total_forwards=total_forwards,
        duplicate_msg_forwards=duplicate_msg_forwards,
        stale_recv_hw_forwards=stale_recv_hw_forwards,
        stale_vs_gen_forwards=stale_vs_gen_forwards,
        stale_revision_vs_gen_rate=(stale_vs_gen_forwards / total_forwards) if total_forwards else None,
        post_hq_ack_forwards=post_hq_ack_forwards,
        post_hq_ack_rate=(post_hq_ack_forwards / total_forwards) if total_forwards else None,
        suppressed_skips_sender=suppressed_skips_sender,
        suppressed_skips_recv_hw=suppressed_skips_recv_hw,
        total_bytes=total_bytes,
        data_bytes=data_bytes,
        control_bytes=control_bytes,
        ack_sync_bytes=ack_sync_bytes,
        hw_table_bytes=hw_table_bytes,
        bytes_per_current_report=bytes_per_current,
        max_buffer_used=max_buf,
        tokens_conserved_ok=tokens_ok,
    )
    return metrics, event_log
