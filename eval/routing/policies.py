"""Shared policy specifications for the PAAR discrete-event simulator.

Note on literature baselines:
- PROPHET and MAXPROP are explicitly labeled *simplified adaptations* (single-HQ
  destination, contact-level table exchange charged via routing_table_bytes) rather
  than full faithful protocol reproductions.
- LATEST_EDF_SPRAY is a deliberately strong revision-aware earliest-deadline-first
  baseline sharing PAAR's exact revision suppression, CANCEL tombstones, metadata
  accounting, and conserved binary spray tokens.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Literal, Tuple

PolicyName = Literal[
    "DIRECT",
    "EPIDEMIC",
    "BINARY_SPRAY_WAIT",
    "PROPHET",
    "MAXPROP",
    "PRIORITY_ONLY",
    "REVISION_ONLY",
    "LATEST_EDF_SPRAY",
    "PAAR",
]

ALL_POLICIES: Tuple[PolicyName, ...] = (
    "DIRECT",
    "EPIDEMIC",
    "BINARY_SPRAY_WAIT",
    "PROPHET",
    "MAXPROP",
    "PRIORITY_ONLY",
    "REVISION_ONLY",
    "LATEST_EDF_SPRAY",
    "PAAR",
)

# Default utility weights (mirrored in Kotlin RoutingPolicy)
DEFAULT_UTILITY_WEIGHTS: Tuple[float, float, float] = (0.5, 0.3, 0.2)


@dataclass(frozen=True)
class PolicySpec:
    name: PolicyName
    allow_relay: bool
    use_spray_tokens: bool
    use_priority_ranking: bool
    use_revision_suppression: bool
    ranking_mode: Literal["fifo", "utility", "edf", "prophet", "maxprop"] = "fifo"


POLICY_SPECS: Dict[PolicyName, PolicySpec] = {
    "DIRECT": PolicySpec("DIRECT", allow_relay=False, use_spray_tokens=False, use_priority_ranking=False, use_revision_suppression=False, ranking_mode="fifo"),
    "EPIDEMIC": PolicySpec("EPIDEMIC", allow_relay=True, use_spray_tokens=False, use_priority_ranking=False, use_revision_suppression=False, ranking_mode="fifo"),
    "BINARY_SPRAY_WAIT": PolicySpec("BINARY_SPRAY_WAIT", allow_relay=True, use_spray_tokens=True, use_priority_ranking=False, use_revision_suppression=False, ranking_mode="fifo"),
    "PROPHET": PolicySpec("PROPHET", allow_relay=True, use_spray_tokens=False, use_priority_ranking=False, use_revision_suppression=False, ranking_mode="prophet"),
    "MAXPROP": PolicySpec("MAXPROP", allow_relay=True, use_spray_tokens=False, use_priority_ranking=False, use_revision_suppression=False, ranking_mode="maxprop"),
    "PRIORITY_ONLY": PolicySpec("PRIORITY_ONLY", allow_relay=True, use_spray_tokens=True, use_priority_ranking=True, use_revision_suppression=False, ranking_mode="utility"),
    "REVISION_ONLY": PolicySpec("REVISION_ONLY", allow_relay=True, use_spray_tokens=True, use_priority_ranking=False, use_revision_suppression=True, ranking_mode="fifo"),
    "LATEST_EDF_SPRAY": PolicySpec("LATEST_EDF_SPRAY", allow_relay=True, use_spray_tokens=True, use_priority_ranking=False, use_revision_suppression=True, ranking_mode="edf"),
    "PAAR": PolicySpec("PAAR", allow_relay=True, use_spray_tokens=True, use_priority_ranking=True, use_revision_suppression=True, ranking_mode="utility"),
}


def compute_utility(
    urgency: int,
    revision: int,
    kind: str,
    origin_ts: int,
    expires_at: int,
    now_sec: int,
    weights: Tuple[float, float, float] = DEFAULT_UTILITY_WEIGHTS,
) -> float:
    """
    Matches Kotlin `RoutingPolicy.computeUtility`:
      U = w_P * P + w_C * C + w_A * A
    """
    w_p, w_c, w_a = weights
    urg_c = min(5, max(1, urgency))
    p = (urg_c - 1) / 4.0
    c = 1.0 if (revision > 1 or kind == "CANCEL") else 0.0
    span = max(1, expires_at - origin_ts)
    a = min(1.0, max(0.0, (now_sec - origin_ts) / span))
    return w_p * p + w_c * c + w_a * a
