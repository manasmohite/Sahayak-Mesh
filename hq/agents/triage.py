import math
from typing import Dict, Any, List, Optional, Tuple

HQ_COORDS = [18.5250, 73.8600]  # Reference HQ location

def compute_distance_km(loc: Optional[List[float]], hq_loc: List[float] = HQ_COORDS) -> float:
    """Computes approximate distance in km from HQ using spherical approximation."""
    if not loc or len(loc) != 2:
        return 10.0  # default fallback distance
    lat1, lon1 = loc
    lat2, lon2 = hq_loc
    # 1 deg latitude ~ 111 km, longitude scaled by cos(lat)
    d_lat = (lat1 - lat2) * 111.0
    d_lon = (lon1 - lon2) * 111.0 * math.cos(math.radians((lat1 + lat2) / 2))
    return round(math.sqrt(d_lat * d_lat + d_lon * d_lon), 2)

def calculate_triage_score(
    report: Dict[str, Any],
    shelter_info: Optional[Dict[str, Any]] = None
) -> float:
    """
    Computes a composite numeric triage score for dashboard/reporting:
    score = (urg * 100) + (min(ppl, 1000) * 0.1) * weight
    """
    urg = float(report.get("urg", 1))
    ppl = float(report.get("ppl") or 0)
    weight = float(shelter_info.get("priority_weight", 1.0)) if shelter_info else 1.0
    
    score = (urg * 100.0) + (min(ppl, 1000.0) * 0.1)
    score *= weight
    return round(score, 2)

def get_policy_sort_key(
    report: Dict[str, Any],
    shelter_info: Optional[Dict[str, Any]] = None
) -> Tuple[int, int, int, float]:
    """
    Strict policy order for resource allocation tie-breaking:
    1. Urgency (descending: 5 -> 1)
    2. People affected (descending: more people -> fewer)
    3. Wait time (descending: earlier report timestamp waited longer)
    4. Proximity (ascending: closer distance to HQ comes first)

    Returns a tuple suitable for Python sort (with descending values negated or max-inverted):
    ( -urg, -ppl, ts, distance_km )
    So that sorted(..., key=get_policy_sort_key) puts the highest priority item first.
    """
    urg = int(report.get("urg", 1))
    ppl = int(report.get("ppl") or 0)
    ts = int(report.get("ts", 0))
    loc = report.get("loc")
    if not loc and shelter_info and shelter_info.get("loc"):
        loc = shelter_info["loc"]
    dist = compute_distance_km(loc)
    
    # Priority order:
    # 1. Higher urgency first (-urg)
    # 2. More people first (-ppl)
    # 3. Older report / longer wait first (+ts, smaller ts means older)
    # 4. Closer proximity first (+dist, smaller dist means closer)
    return (-urg, -ppl, ts, dist)

def rank_reports(
    reports: List[Dict[str, Any]],
    shelters_by_id: Dict[str, Dict[str, Any]]
) -> List[Dict[str, Any]]:
    """
    Ranks reports according to the strict deterministic policy.
    Each report is annotated with triage_score and distance_km.
    """
    ranked = []
    for r in reports:
        r_copy = dict(r)
        sh_id = r_copy.get("shelter") or r_copy.get("sh")
        sh_info = shelters_by_id.get(sh_id)
        
        # Determine location
        loc = r_copy.get("loc")
        if not loc and sh_info and sh_info.get("loc"):
            loc = sh_info["loc"]
            r_copy["loc"] = loc
            
        r_copy["distance_km"] = compute_distance_km(loc)
        r_copy["triage_score"] = calculate_triage_score(r_copy, sh_info)
        ranked.append(r_copy)
    
    ranked.sort(key=lambda r: get_policy_sort_key(r, shelters_by_id.get(r.get("shelter") or r.get("sh"))))
    return ranked
