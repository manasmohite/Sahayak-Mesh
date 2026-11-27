#!/usr/bin/env python3
"""
Sahayak Mesh — Demo Seed & Scenario Runner
Scenario: 2 Shelters (S1 and S2) compete for exactly 1 TRUCK (T1).
- S1 is pre-seeded as an existing, lower-urgency request (urg 2, ppl 40).
- S2 arrives over the mesh (urg 4, ppl 120, flooded road).
- Multi-agent solver resolves conflict: S2 wins (urgency > wait time).
- S1 is deferred with explicit rationale citing S2's higher urgency.
"""

import sys
import time
import argparse
import requests
from pathlib import Path

# Add project root to path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from hq.db import database
from hq.models import ReportModel, ResourceType
from hq.graph.workflow import run_allocation_cycle

DEFAULT_API_URL = "http://localhost:8000"

def seed_s1_request(api_url: str = None) -> dict:
    """Pre-files S1's competing truck request."""
    s1_report = {
        "v": 1,
        "id": "77d0e5a1",
        "ts": int(time.time()) - 600,  # 10 mins ago
        "sh": "S1",
        "res": "TRUCK",
        "qty": 1,
        "urg": 2,
        "ppl": 40,
        "loc": [18.5304, 73.8667],
        "note": "Routine supply transfer"
    }
    
    if api_url:
        try:
            r = requests.post(f"{api_url}/report", json=s1_report, timeout=5)
            return r.json()
        except requests.exceptions.ConnectionError:
            pass
            
    # Direct DB fallback
    model = ReportModel(**s1_report)
    database.save_report(model, hops=0)
    return {"status": "seeded_direct", "id": s1_report["id"]}

def simulate_s2_arrival(api_url: str = None) -> dict:
    """Simulates S2's critical flood report arriving from the mesh."""
    s2_report = {
        "v": 1,
        "id": "a3f9c21b",
        "ts": int(time.time()),
        "sh": "S2",
        "res": "TRUCK",
        "qty": 1,
        "urg": 4,
        "ppl": 120,
        "loc": [18.5204, 73.8567],
        "note": "road flooded, elderly stranded"
    }
    
    if api_url:
        try:
            r = requests.post(f"{api_url}/report", json=s2_report, timeout=5)
            return r.json()
        except requests.exceptions.ConnectionError:
            pass
            
    # Direct DB fallback
    model = ReportModel(**s2_report)
    database.save_report(model, hops=2)
    return {"status": "seeded_direct", "id": s2_report["id"]}

def run_demo(api_url: str = None):
    print("=" * 65)
    print("  SAHAYAK MESH — 1 TRUCK / 2 SHELTERS CONFLICT DEMO")
    print("=" * 65)
    
    # 1. Reset state
    print("\n[Step 1] Initializing HQ database & depot inventory...")
    database.reset_database()
    inv = database.get_inventory()
    trucks = [i for i in inv if i["res"] == "TRUCK"]
    print(f"  ✓ Inventory ready: Exactly {len(trucks)} TRUCK available (Unit: {trucks[0]['unit_id']}).")

    # 2. Pre-seed S1 request
    print("\n[Step 2] Pre-seeding Shelter 1 (S1) request...")
    res_s1 = seed_s1_request(api_url)
    print(f"  ✓ S1 filed request for 1 TRUCK (urg=2, ppl=40, status={res_s1.get('status')}).")

    # 3. Simulate S2 arrival
    print("\n[Step 3] Simulating Shelter 2 (S2) arrival via mesh (Phone A -> Phone B -> HQ)...")
    res_s2 = simulate_s2_arrival(api_url)
    print(f"  ✓ S2 report received (urg=4, ppl=120, note='road flooded', hops=2, status={res_s2.get('status')}).")

    # 4. Run LangGraph Multi-Agent Allocation
    print("\n[Step 4] Running LangGraph Multi-Agent Allocation Cycle...")
    print("  -> Triage: Scoring and ranking pending reports...")
    print("  -> Inventory: Checking resource availability and detecting conflict...")
    print("  -> Solver: Deterministic policy evaluation (urgency > people > wait > proximity)...")
    print("  -> Negotiator: Generating plain-language trade-off rationale...")
    print("  -> Dispatch: Packaging signed plan for reverse mesh propagation...")

    start_t = time.time()
    if api_url:
        try:
            r = requests.post(f"{api_url}/allocate", timeout=30)
            plan_data = r.json().get("plan")
        except requests.exceptions.ConnectionError:
            plan_obj = run_allocation_cycle()
            plan_data = plan_obj.model_dump() if plan_obj else None
    else:
        plan_obj = run_allocation_cycle()
        plan_data = plan_obj.model_dump() if plan_obj else None

    elapsed = round(time.time() - start_t, 2)
    print(f"  ✓ Allocation complete in {elapsed}s!")

    # 5. Output Result
    if plan_data:
        print("\n" + "=" * 65)
        print("                 DISPATCH PLAN OUTPUT")
        print("=" * 65)
        print(f"Plan ID : {plan_data.get('plan_id')}")
        print(f"Version : v{plan_data.get('v')}")
        print("\nALLOCATIONS:")
        for a in plan_data.get("allocations", []):
            print(f"  ★ UNIT {a['unit']} ({a['res']}) -> {a['to']} (ETA: {a['eta_min']} mins)")

        print("\nDEFERRED:")
        for d in plan_data.get("deferred", []):
            print(f"  ✗ Shelter {d['sh']} ({d['res']}): {d['reason']}")

        print("\nEXPLANATION (<=280 chars):")
        print(f"  \"{plan_data.get('explanation')}\"")
        print(f"  (Character count: {len(plan_data.get('explanation'))} / 280)")
        print("=" * 65)
    else:
        print("  ✗ Error: No plan generated.")

def main():
    parser = argparse.ArgumentParser(description="Sahayak Mesh Demo Seed Script")
    parser.add_argument("--api", type=str, default=None, help="FastAPI HQ host (e.g. http://localhost:8000)")
    parser.add_argument("--s1-only", action="store_true", help="Only seed S1 pre-loaded request")
    parser.add_argument("--s2-only", action="store_true", help="Only send S2 incoming request")
    args = parser.parse_args()

    if args.s1_only:
        seed_s1_request(args.api)
        print("Seeded S1 request.")
    elif args.s2_only:
        simulate_s2_arrival(args.api)
        print("Simulated S2 request arrival.")
    else:
        run_demo(args.api)

if __name__ == "__main__":
    main()
