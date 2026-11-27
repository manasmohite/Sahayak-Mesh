from typing import List, Dict, Any, Tuple
from hq.models import ResourceType, AllocationItem, DeferredItem

def solve_resource_allocation(
    ranked_reports: List[Dict[str, Any]],
    inventory: List[Dict[str, Any]]
) -> Dict[str, Any]:
    """
    Deterministic solver adhering strictly to the policy hierarchy:
    1. Urgency (5 to 1)
    2. People affected (descending)
    3. Wait time (earlier ts has waited longer)
    4. Proximity (closer distance to HQ)

    Resource allocation is indivisible for units like TRUCK.
    Units are assigned from available inventory.
    Excess demand goes to deferred with explicit reasons citing the decisive factors.
    """
    # Track available inventory unit IDs per resource
    available_units: Dict[str, List[str]] = {}
    for item in inventory:
        res = item["res"]
        avail = item.get("qty_available", 0)
        uid = item.get("unit_id")
        if avail > 0 and uid:
            if res not in available_units:
                available_units[res] = []
            # Add unit instances
            for _ in range(avail):
                available_units[res].append(uid)

    allocations: List[AllocationItem] = []
    deferred: List[DeferredItem] = []
    source_report_ids: List[str] = []
    
    # Track who got what resource to explain conflicts
    allocated_by_res: Dict[str, List[Dict[str, Any]]] = {}

    for report in ranked_reports:
        rep_id = report.get("id")
        if rep_id:
            source_report_ids.append(rep_id)
            
        sh = report.get("shelter") or report.get("sh")
        res = report.get("res")
        qty = report.get("qty", 1)
        dist = report.get("distance_km", 5.0)
        eta_min = max(15, int(15 + dist * 2))

        units = available_units.get(res, [])
        if units:
            assigned_unit = units.pop(0)
            alloc = AllocationItem(
                res=ResourceType(res),
                unit=assigned_unit,
                to=sh,
                eta_min=eta_min
            )
            allocations.append(alloc)
            if res not in allocated_by_res:
                allocated_by_res[res] = []
            allocated_by_res[res].append({
                "shelter": sh,
                "unit": assigned_unit,
                "report": report
            })
        else:
            # Shortage / conflict: resource unavailable
            # Build decisive reason against the allocated winner
            winners = allocated_by_res.get(res, [])
            if winners:
                winner_sh = winners[0]["shelter"]
                winner_rep = winners[0]["report"]
                reason = build_decisive_reason(loser_rep=report, winner_rep=winner_rep, winner_sh=winner_sh)
            else:
                reason = f"No {res} units available at HQ depot."

            deferred.append(DeferredItem(
                sh=sh,
                res=ResourceType(res),
                reason=reason
            ))

    return {
        "allocations": allocations,
        "deferred": deferred,
        "source_report_ids": source_report_ids,
        "allocated_by_res": allocated_by_res
    }

def build_decisive_reason(loser_rep: Dict[str, Any], winner_rep: Dict[str, Any], winner_sh: str) -> str:
    """
    Explains specifically why winner_rep won over loser_rep according to the policy hierarchy:
    urgency > people > wait time > proximity.
    """
    w_urg = int(winner_rep.get("urg", 1))
    l_urg = int(loser_rep.get("urg", 1))
    if w_urg > l_urg:
        return f"{winner_sh} prioritized due to higher urgency (urg {w_urg} vs urg {l_urg})."

    w_ppl = int(winner_rep.get("ppl") or 0)
    l_ppl = int(loser_rep.get("ppl") or 0)
    if w_ppl > l_ppl:
        return f"{winner_sh} prioritized due to more affected people ({w_ppl} vs {l_ppl} people)."

    w_ts = int(winner_rep.get("ts", 0))
    l_ts = int(loser_rep.get("ts", 0))
    if w_ts < l_ts:
        return f"{winner_sh} prioritized due to longer wait time (reported earlier)."

    w_dist = float(winner_rep.get("distance_km", 5.0))
    l_dist = float(loser_rep.get("distance_km", 5.0))
    if w_dist < l_dist:
        return f"{winner_sh} prioritized due to closer proximity to depot ({w_dist} km vs {l_dist} km)."

    return f"{winner_sh} prioritized by policy tie-breaker."
