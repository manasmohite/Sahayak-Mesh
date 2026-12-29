"""Causal completion-based discrete-event DTN simulator for PAAR and baselines.

Contact-timing semantics (Option 1 — strictly causal):
- Event ordering at equal timestamps:
    0 = DEMAND_GENERATED  (origin_ts)
    1 = TRANSFER_COMPLETE (end_ts — completes BEFORE any CONTACT_START at same t)
    2 = CONTACT_START     (start_ts)
- At CONTACT_START:
    * Metadata exchanges consume contact capacity (base framing + held msg_ids
      + ACK IDs + 10B/entry HW table for revision-aware policies + 8B/entry routing
      table for PRoPHET/MaxProp simplified adaptations).
    * Eligible transfers are selected strictly from state committed BEFORE start_ts.
    * Spray tokens are atomically RESERVED (debited from spendable tokens and held
      in `in_flight_grants`) until TRANSFER_COMPLETE at end_ts.
- At TRANSFER_COMPLETE (end_ts):
    * Packets still non-expired commit into receiver state (or HQ sink state).
    * Granted tokens transfer from `in_flight_grants` to receiver spendable tokens
      (or return to sender if cooperative receiver rejects, e.g., buffer full).
    * HQ ACK knowledge propagates back to sender ONLY upon completion at end_ts.
- Therefore, a packet received in a contact [50, 100] CANNOT be forwarded in an
  overlapping contact [70, 80]. `causality_violations` is audited and asserted == 0.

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

# PRoPHET standard RFC 6693 defaults (simplified adaptation)
PROPHET_P_INIT = 0.75
PROPHET_BETA = 0.25
PROPHET_GAMMA = 0.98
PROPHET_AGE_UNIT_SEC = 60.0
ROUTING_TABLE_ENTRY_BYTES = 8  # compact (node_id + quantized score) per exchanged table entry


@dataclass
class BufferedEntry:
    demand: DemandEvent
    hop_count: int
    tokens_remaining: int
    suppressed: bool
    inserted_ts: int
    available_from_ts: int  # causal timestamp when packet became ready to forward


@dataclass
class PendingTransfer:
    contact: ContactEvent
    sender_idx: int
    recv_idx: int
    demand: DemandEvent
    next_hop_count: int
    grant_tokens: int
    is_dest: bool
    is_stale_recv_hw_at_start: bool
    is_stale_vs_gen_at_start: bool
    is_post_hq_ack_at_start: bool
    is_dup_at_start: bool


@dataclass
class PendingAckSync:
    sender_idx: int
    recv_idx: int
    acked_ids: Set[str]
    prophet_snapshot: Optional[Dict[int, float]]
    maxprop_peer_idx: Optional[int]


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
    # Cancellation & applicability metrics (P1-B)
    cancel_total: int
    cancel_on_time: int
    cancel_timely_delivery: Optional[float]
    inapplicable_critical_deliveries: int
    inapplicable_critical_rate: Optional[float]
    # Secondary delivery metrics
    routine_total: int
    routine_on_time: int
    routine_deadline_delivery: float
    delivered_msgs_total: int
    total_msgs_generated: int
    undelivered_msgs_fraction: float
    p50_latency_sec: Optional[float]
    p95_latency_sec: Optional[float]
    # Disaggregated forwarding & waste metrics
    total_forwards: int
    duplicate_msg_forwards: int
    stale_recv_hw_forwards: int
    stale_vs_gen_forwards: int
    stale_revision_vs_gen_rate: Optional[float]
    post_hq_ack_forwards: int
    post_hq_ack_rate: Optional[float]
    suppressed_skips_sender: int
    suppressed_skips_recv_hw: int
    # Communication cost ledger
    total_bytes: int
    data_bytes: int
    control_bytes: int
    ack_sync_bytes: int
    hw_table_bytes: int
    routing_table_bytes: int
    bytes_per_current_report: Optional[float]
    max_buffer_used: int
    causality_violations: int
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
        # Simplified PRoPHET predictability table (local only)
        self.predictability: Dict[int, float] = {}
        self.last_pred_age_ts: int = 0
        # Simplified MaxProp local encounter frequency table (no global oracle!)
        self.meeting_freq: Dict[int, float] = {}

    def age_predictabilities(self, now_sec: int) -> None:
        dt = now_sec - self.last_pred_age_ts
        if dt <= 0:
            return
        factor = PROPHET_GAMMA ** (dt / PROPHET_AGE_UNIT_SEC)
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
        expired = [mid for mid, e in self.outbox.items() if e.demand.expires_at < now_sec]
        for mid in expired:
            del self.outbox[mid]
        if len(self.outbox) < self.buffer_capacity:
            return

        suppressed = sorted(
            [e for e in self.outbox.values() if e.suppressed],
            key=lambda e: (e.inserted_ts, e.demand.msg_id),
        )
        for e in suppressed:
            if len(self.outbox) < self.buffer_capacity:
                return
            del self.outbox[e.demand.msg_id]

        if maxprop_mode:
            # Simplified MaxProp: evict highest hop-count packets first (oldest tie-break)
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
            available_from_ts=now_sec,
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
    utility_weights: Tuple[float, float, float] = DEFAULT_UTILITY_WEIGHTS,
) -> Tuple[RunMetrics, List[dict]]:
    cfg = trace.config
    spec = POLICY_SPECS[policy_name]
    n = cfg.num_nodes
    hq = trace.hq_node
    nodes = [NodeState(i, cfg.buffer_capacity) for i in range(n)]

    # Distinct HQ application sink state (independent of relay outbox eviction!)
    hq_seen: Set[str] = set()
    hq_highwater: Dict[Tuple[str, str], int] = {}
    hq_delivered_at: Dict[str, int] = {}
    hq_acked_global: Set[str] = set()
    hq_inapplicable_critical = 0

    latest_generated: Dict[Tuple[str, str], DemandEvent] = {}
    latest_gen_rev_at_time: Dict[Tuple[str, str], int] = {}
    generated_demands: Dict[str, DemandEvent] = {}

    # Reserved spray grants currently in flight across active contacts: msg_id -> total reserved
    in_flight_grants: Dict[str, int] = {}

    # Event priority queue: (timestamp, kind_order, tie_id, payload)
    # 0 = DEMAND_GENERATED, 1 = TRANSFER_COMPLETE (before starts at same ts!), 2 = CONTACT_START
    events: List[Tuple[int, int, int, object]] = []
    next_tie_id = 0
    for d in trace.demands:
        heapq.heappush(events, (d.origin_ts, 0, next_tie_id, d))
        next_tie_id += 1
    for c in trace.contacts:
        heapq.heappush(events, (c.start_ts, 2, next_tie_id, c))
        next_tie_id += 1

    data_bytes = 0
    control_bytes = 0
    ack_sync_bytes = 0
    hw_table_bytes = 0
    routing_table_bytes = 0
    total_forwards = 0
    duplicate_msg_forwards = 0
    stale_recv_hw_forwards = 0
    stale_vs_gen_forwards = 0
    post_hq_ack_forwards = 0
    suppressed_skips_sender = 0
    suppressed_skips_recv_hw = 0
    causality_violations = 0
    tokens_ok = True
    event_log: List[dict] = []

    def check_token_invariant() -> None:
        nonlocal tokens_ok
        if not spec.use_spray_tokens or not tokens_ok:
            return
        for mid in generated_demands:
            spendable = sum(
                node.outbox[mid].tokens_remaining
                for idx, node in enumerate(nodes)
                if idx != hq and mid in node.outbox
            )
            reserved = in_flight_grants.get(mid, 0)
            if spendable + reserved > cfg.initial_spray_L:
                tokens_ok = False
                return

    def start_one_way(
        sender_idx: int,
        recv_idx: int,
        contact: ContactEvent,
        budget_left: int,
        pending_tx_list: List[PendingTransfer],
        pending_ack_list: List[PendingAckSync],
        prophet_snap_sender: Optional[Dict[int, float]],
    ) -> int:
        nonlocal data_bytes, control_bytes, ack_sync_bytes, hw_table_bytes, routing_table_bytes
        nonlocal total_forwards, duplicate_msg_forwards, stale_recv_hw_forwards
        nonlocal stale_vs_gen_forwards, post_hq_ack_forwards
        nonlocal suppressed_skips_sender, suppressed_skips_recv_hw, causality_violations

        is_dest = recv_idx == hq
        if not spec.allow_relay and not is_dest:
            return budget_left

        sender = nodes[sender_idx]
        recv = nodes[recv_idx]
        now = contact.start_ts

        active_sender_ids = [
            mid for mid, e in sender.outbox.items()
            if e.demand.expires_at >= now and (not spec.use_revision_suppression or not e.suppressed)
        ]
        ack_ids_to_sync = set(hq_acked_global & sender.hq_acked) if sender_idx == hq else set(sender.hq_acked)
        if sender_idx == hq:
            ack_ids_to_sync = set(hq_seen)
        ack_cost_sv = len(ack_ids_to_sync) * cfg.summary_id_bytes
        hw_cost_sv = (len(sender.highwater) * HW_ENTRY_BYTES) if spec.use_revision_suppression else 0

        rt_cost_sv = 0
        if spec.ranking_mode == "prophet" and prophet_snap_sender is not None:
            rt_cost_sv = len(prophet_snap_sender) * ROUTING_TABLE_ENTRY_BYTES
        elif spec.ranking_mode == "maxprop":
            rt_cost_sv = len(sender.meeting_freq) * ROUTING_TABLE_ENTRY_BYTES

        sv_cost = cfg.summary_base_bytes + len(active_sender_ids) * cfg.summary_id_bytes + ack_cost_sv + hw_cost_sv + rt_cost_sv
        if sv_cost > budget_left:
            return 0
        budget_left -= sv_cost
        control_bytes += sv_cost
        ack_sync_bytes += ack_cost_sv
        hw_table_bytes += hw_cost_sv
        routing_table_bytes += rt_cost_sv

        # Schedule ACK / routing-table metadata delivery at contact END (causal!)
        pending_ack_list.append(
            PendingAckSync(
                sender_idx=sender_idx,
                recv_idx=recv_idx,
                acked_ids=ack_ids_to_sync,
                prophet_snapshot=prophet_snap_sender,
                maxprop_peer_idx=sender_idx if spec.ranking_mode == "maxprop" else None,
            )
        )

        # Simplified PRoPHET forwarding gate using pre-contact predictability
        if spec.ranking_mode == "prophet" and not is_dest:
            sender.age_predictabilities(now)
            recv.age_predictabilities(now)
            if recv.predictability.get(hq, 0.0) <= sender.predictability.get(hq, 0.0):
                return budget_left

        # Check receiver known state (for destination sink, use hq_seen/hq_highwater)
        recv_seen_view = hq_seen if is_dest else recv.seen
        recv_hw_view = hq_highwater if is_dest else {k: v[0] for k, v in recv.highwater.items()}

        candidates: List[Tuple[tuple, BufferedEntry]] = []
        for mid, entry in sender.outbox.items():
            d = entry.demand
            if entry.available_from_ts > now:
                causality_violations += 1
                continue
            if d.expires_at < now:
                continue
            if mid in sender.hq_acked or mid in recv_seen_view:
                continue
            if entry.hop_count >= cfg.hop_limit:
                continue
            if spec.use_revision_suppression:
                if entry.suppressed:
                    suppressed_skips_sender += 1
                    continue
                key = (d.origin_id, d.request_id)
                r_rev = recv_hw_view.get(key)
                if r_rev is not None and d.revision <= r_rev:
                    suppressed_skips_recv_hw += 1
                    continue
            if spec.use_spray_tokens and not is_dest and entry.tokens_remaining <= 1:
                continue

            if spec.ranking_mode == "utility":
                u = compute_utility(
                    d.urgency, d.revision, d.kind, d.origin_ts, d.expires_at, now, weights=utility_weights
                )
                rank_key: tuple = (-u, d.origin_ts, mid)
            elif spec.ranking_mode == "edf":
                # Revision-aware Earliest Deadline First (tie-break: higher urgency, older origin, msg_id)
                rank_key = (d.deadline_ts, -d.urgency, d.origin_ts, mid)
            elif spec.ranking_mode == "maxprop":
                # Simplified MaxProp local-only ranking: low hop-count head-start, then higher direct HQ freq
                rank_key = (entry.hop_count, -recv.meeting_freq.get(hq, 0.0), d.origin_ts, mid)
            else:
                rank_key = (d.origin_ts, mid)
            candidates.append((rank_key, entry))

        candidates.sort(key=lambda x: x[0])

        for _, entry in candidates:
            d = entry.demand
            mid = d.msg_id
            pkt_cost = d.size_bytes + cfg.control_overhead_bytes
            ack_cost = cfg.ack_bytes
            if pkt_cost + ack_cost > budget_left:
                continue

            key = (d.origin_id, d.request_id)
            is_dup = mid in recv_seen_view
            is_stale_recv_hw = (key in recv_hw_view) and (d.revision <= recv_hw_view[key])
            is_stale_vs_gen = d.revision < latest_gen_rev_at_time.get(key, d.revision)
            is_post_hq_ack = mid in hq_acked_global

            if spec.use_spray_tokens and not is_dest:
                grant = entry.tokens_remaining // 2
                if grant < 1:
                    continue
                # Atomically reserve grant BEFORE completion!
                entry.tokens_remaining -= grant
                in_flight_grants[mid] = in_flight_grants.get(mid, 0) + grant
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

            pending_tx_list.append(
                PendingTransfer(
                    contact=contact,
                    sender_idx=sender_idx,
                    recv_idx=recv_idx,
                    demand=d,
                    next_hop_count=entry.hop_count + 1,
                    grant_tokens=grant,
                    is_dest=is_dest,
                    is_stale_recv_hw_at_start=is_stale_recv_hw,
                    is_stale_vs_gen_at_start=is_stale_vs_gen,
                    is_post_hq_ack_at_start=is_post_hq_ack,
                    is_dup_at_start=is_dup,
                )
            )
        return budget_left

    while events:
        ts, kind_ord, _, obj = heapq.heappop(events)
        if ts > cfg.checkpoint_sec:
            break

        if kind_ord == 0:
            # DEMAND_GENERATED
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
            check_token_invariant()

        elif kind_ord == 1:
            # TRANSFER_COMPLETE (executes at contact end_ts BEFORE new CONTACT_START at same ts!)
            tx_list, ack_list = obj  # type: ignore[misc]
            for a in ack_list:
                if a.acked_ids and a.recv_idx != hq:
                    nodes[a.recv_idx].hq_acked.update(a.acked_ids)
                if spec.ranking_mode == "prophet" and a.prophet_snapshot is not None:
                    nodes[a.recv_idx].update_prophet_encounter(a.sender_idx, a.prophet_snapshot, ts)
                elif spec.ranking_mode == "maxprop" and a.maxprop_peer_idx is not None:
                    nodes[a.recv_idx].update_maxprop_encounter(a.maxprop_peer_idx)

            for tx in tx_list:
                d = tx.demand
                mid = d.msg_id
                key = (d.origin_id, d.request_id)
                if tx.grant_tokens > 0:
                    in_flight_grants[mid] = max(0, in_flight_grants.get(mid, 0) - tx.grant_tokens)

                # Ignore if expired before completion
                if d.expires_at < ts:
                    if tx.grant_tokens > 0 and mid in nodes[tx.sender_idx].outbox:
                        nodes[tx.sender_idx].outbox[mid].tokens_remaining += tx.grant_tokens
                    continue

                if tx.is_dest:
                    # Distinct HQ sink state — immune to relay buffer eviction
                    if mid not in hq_seen:
                        hq_seen.add(mid)
                        prev_hq = hq_highwater.get(key)
                        if prev_hq is None or d.revision > prev_hq:
                            hq_highwater[key] = d.revision
                        hq_delivered_at.setdefault(mid, ts)
                        hq_acked_global.add(mid)
                        # Sender learns ACK upon completion of this contact
                        nodes[tx.sender_idx].hq_acked.add(mid)
                        if d.is_critical and d.revision < latest_gen_rev_at_time.get(key, d.revision):
                            hq_inapplicable_critical += 1
                        if record_events and len(event_log) < 2000:
                            event_log.append({
                                "ts": ts,
                                "policy": policy_name,
                                "event": "hq_delivered",
                                "msg_id": mid,
                                "request_id": d.request_id,
                                "revision": d.revision,
                                "kind": d.kind,
                                "hops": tx.next_hop_count,
                                "latency_sec": ts - d.origin_ts,
                                "is_critical": d.is_critical,
                            })
                    else:
                        nodes[tx.sender_idx].hq_acked.add(mid)
                else:
                    accepted = nodes[tx.recv_idx].insert(
                        demand=d,
                        hop_count=tx.next_hop_count,
                        initial_tokens=tx.grant_tokens if spec.use_spray_tokens else 0,
                        now_sec=ts,
                        suppress_older=spec.use_revision_suppression,
                        maxprop_mode=(spec.ranking_mode == "maxprop"),
                    )
                    if not accepted and tx.grant_tokens > 0 and mid in nodes[tx.sender_idx].outbox:
                        nodes[tx.sender_idx].outbox[mid].tokens_remaining += tx.grant_tokens
            check_token_invariant()

        else:
            # CONTACT_START (selects strictly from pre-existing committed state; commits at end_ts!)
            c: ContactEvent = obj  # type: ignore[assignment]
            snap_a = None
            snap_b = None
            if spec.ranking_mode == "prophet":
                nodes[c.node_a].age_predictabilities(c.start_ts)
                nodes[c.node_b].age_predictabilities(c.start_ts)
                snap_a = dict(nodes[c.node_a].predictability)
                snap_b = dict(nodes[c.node_b].predictability)

            tx_list: List[PendingTransfer] = []
            ack_list: List[PendingAckSync] = []
            half_cap = c.capacity_bytes // 2
            left_ab = start_one_way(c.node_a, c.node_b, c, half_cap, tx_list, ack_list, snap_a)
            start_one_way(c.node_b, c.node_a, c, c.capacity_bytes - half_cap + left_ab, tx_list, ack_list, snap_b)

            # Schedule completion at end_ts (never beyond checkpoint if we only count receipts by T)
            heapq.heappush(events, (c.end_ts, 1, next_tie_id, (tx_list, ack_list)))
            next_tie_id += 1
            check_token_invariant()

    # Final conservation sanity check
    check_token_invariant()

    critical_total = 0
    critical_on_time = 0
    routine_total = 0
    routine_on_time = 0
    cancel_total = 0
    cancel_on_time = 0
    latencies: List[float] = []
    delivered_msgs = 0

    for mid, d in generated_demands.items():
        deliv_ts = hq_delivered_at.get(mid)
        if deliv_ts is not None:
            delivered_msgs += 1
            latencies.append(float(deliv_ts - d.origin_ts))
        if d.kind == "CANCEL":
            cancel_total += 1
            if deliv_ts is not None and deliv_ts <= d.deadline_ts:
                cancel_on_time += 1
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
    crit_delivered_count = sum(
        1 for mid, d in generated_demands.items()
        if d.is_critical and mid in hq_delivered_at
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
        cancel_total=cancel_total,
        cancel_on_time=cancel_on_time,
        cancel_timely_delivery=(cancel_on_time / cancel_total) if cancel_total else None,
        inapplicable_critical_deliveries=hq_inapplicable_critical,
        inapplicable_critical_rate=(hq_inapplicable_critical / crit_delivered_count) if crit_delivered_count else None,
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
        routing_table_bytes=routing_table_bytes,
        bytes_per_current_report=bytes_per_current,
        max_buffer_used=max_buf,
        causality_violations=causality_violations,
        tokens_conserved_ok=tokens_ok,
    )
    return metrics, event_log
