from typing import List, Dict, Any, Tuple
from hq.models import ResourceType

def check_inventory_availability(
    inventory: List[Dict[str, Any]],
    requested_resource: str
) -> List[Dict[str, Any]]:
    """
    Returns available inventory units matching the requested resource.
    """
    available = []
    for item in inventory:
        if item["res"] == requested_resource and item["qty_available"] > 0:
            available.append(item)
    return available

def detect_conflicts(
    reports: List[Dict[str, Any]],
    inventory: List[Dict[str, Any]]
) -> Dict[str, Any]:
    """
    Analyzes pending reports and available inventory to detect supply/demand conflicts.
    Returns:
    {
      "conflicts": [ { "resource": "TRUCK", "demand": 2, "supply": 1, "shelters": ["S1", "S2"] } ],
      "available_by_res": { "TRUCK": ["T1"], ... }
    }
    """
    # Sum demand per resource
    demand_by_res: Dict[str, int] = {}
    shelters_by_res: Dict[str, List[str]] = {}
    
    for r in reports:
        res = r.get("res")
        qty = r.get("qty", 1)
        sh = r.get("shelter") or r.get("sh")
        demand_by_res[res] = demand_by_res.get(res, 0) + qty
        if res not in shelters_by_res:
            shelters_by_res[res] = []
        if sh not in shelters_by_res[res]:
            shelters_by_res[res].append(sh)
            
    # Calculate available supply per resource
    available_by_res: Dict[str, List[str]] = {}
    supply_by_res: Dict[str, int] = {}
    for item in inventory:
        res = item["res"]
        avail = item["qty_available"]
        supply_by_res[res] = supply_by_res.get(res, 0) + avail
        if avail > 0:
            if res not in available_by_res:
                available_by_res[res] = []
            available_by_res[res].append(item["unit_id"])
            
    conflicts = []
    for res, demand in demand_by_res.items():
        supply = supply_by_res.get(res, 0)
        if demand > supply:
            conflicts.append({
                "resource": res,
                "demand": demand,
                "supply": supply,
                "shelters": shelters_by_res.get(res, [])
            })
            
    return {
        "conflicts": conflicts,
        "demand_by_res": demand_by_res,
        "supply_by_res": supply_by_res,
        "available_by_res": available_by_res
    }
