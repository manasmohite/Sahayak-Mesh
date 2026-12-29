"""Shared policy specifications for the PAAR discrete-event simulator."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Literal, Tuple

PolicyName = Literal[
    "DIRECT",
    "EPIDEMIC",
    "BINARY_SPRAY_WAIT",
    "PRIORITY_ONLY",
    "REVISION_ONLY",
    "PAAR",
]

ALL_POLICIES: Tuple[PolicyName, ...] = (
    "DIRECT",
    "EPIDEMIC",
    "BINARY_SPRAY_WAIT",
    "PRIORITY_ONLY",
    "REVISION_ONLY",
    "PAAR",
)


@dataclass(frozen=True)
class PolicySpec:
    name: PolicyName
    allow_relay: bool
    use_spray_tokens: bool
    use_priority_ranking: bool
    use_revision_suppression: bool


POLICY_SPECS: Dict[PolicyName, PolicySpec] = {
    "DIRECT": PolicySpec("DIRECT", allow_relay=False, use_spray_tokens=False, use_priority_ranking=False, use_revision_suppression=False),
    "EPIDEMIC": PolicySpec("EPIDEMIC", allow_relay=True, use_spray_tokens=False, use_priority_ranking=False, use_revision_suppression=False),
    "BINARY_SPRAY_WAIT": PolicySpec("BINARY_SPRAY_WAIT", allow_relay=True, use_spray_tokens=True, use_priority_ranking=False, use_revision_suppression=False),
    "PRIORITY_ONLY": PolicySpec("PRIORITY_ONLY", allow_relay=True, use_spray_tokens=True, use_priority_ranking=True, use_revision_suppression=False),
    "REVISION_ONLY": PolicySpec("REVISION_ONLY", allow_relay=True, use_spray_tokens=True, use_priority_ranking=False, use_revision_suppression=True),
    "PAAR": PolicySpec("PAAR", allow_relay=True, use_spray_tokens=True, use_priority_ranking=True, use_revision_suppression=True),
}


def compute_utility(
    urgency: int,
    revision: int,
    kind: str,
    origin_ts: int,
    expires_at: int,
    now_sec: int,
) -> float:
    """
    Matches Kotlin `RoutingPolicy.computeUtility` exactly:
      U = 0.5 * P + 0.3 * C + 0.2 * A
    """
    urg_c = min(5, max(1, urgency))
    p = (urg_c - 1) / 4.0
    c = 1.0 if (revision > 1 or kind == "CANCEL") else 0.0
    span = max(1, expires_at - origin_ts)
    a = min(1.0, max(0.0, (now_sec - origin_ts) / span))
    return 0.5 * p + 0.3 * c + 0.2 * a
