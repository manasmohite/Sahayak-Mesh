import streamlit as st
import time
import json
import pandas as pd
from pathlib import Path
import sys

# Add project root to path
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from hq.db import database
from hq.graph.workflow import run_allocation_cycle
from hq.models import ReportModel, ResourceType

st.set_page_config(
    page_title="Sahayak Mesh — HQ Dashboard",
    page_icon="📡",
    layout="wide"
)

# Custom header
st.title("📡 Sahayak Mesh — Local HQ Operations")
st.caption("Offline-first disaster resource orchestration base station. Zero cloud dependencies.")

# Sidebar controls
st.sidebar.header("🕹️ Demo Controls")

if st.sidebar.button("🔄 Reset Demo State (1 Truck, Clean)"):
    database.reset_database()
    st.sidebar.success("Database reset. 1 Truck available in depot.")
    st.rerun()

if st.sidebar.button("📝 Pre-Seed S1 Request (Low Urgency)"):
    s1_report = ReportModel(
        v=1,
        id="77d0e5a1",
        ts=int(time.time()) - 600,
        sh="S1",
        res=ResourceType.TRUCK,
        qty=1,
        urg=2,
        ppl=40,
        loc=[18.5304, 73.8667],
        note="Routine supply transfer"
    )
    if database.save_report(s1_report, hops=0):
        st.sidebar.success("S1 report pre-seeded (urg 2, ppl 40).")
    else:
        st.sidebar.warning("S1 report already exists.")
    st.rerun()

if st.sidebar.button("📲 Ingest S2 Mesh Report (High Urgency, 2 Hops)"):
    s2_report = ReportModel(
        v=1,
        id="a3f9c21b",
        ts=int(time.time()),
        sh="S2",
        res=ResourceType.TRUCK,
        qty=1,
        urg=4,
        ppl=120,
        loc=[18.5204, 73.8567],
        note="road flooded, elderly stranded"
    )
    if database.save_report(s2_report, hops=2):
        st.sidebar.success("S2 report arrived via mesh (urg 4, ppl 120, hops=2).")
    else:
        st.sidebar.warning("S2 report already exists.")
    st.rerun()

if st.sidebar.button("⚡ Run Multi-Agent Allocation", type="primary"):
    with st.spinner("Agents resolving allocation..."):
        plan = run_allocation_cycle()
        if plan:
            st.sidebar.success(f"Plan {plan.plan_id} generated!")
        else:
            st.sidebar.info("No pending reports.")
    st.rerun()

st.sidebar.divider()
auto_refresh = st.sidebar.checkbox("Auto-refresh data (every 3s)", value=False)
if auto_refresh:
    time.sleep(3)
    st.rerun()

# Data fetching
reports = database.get_all_reports()
inventory = database.get_inventory()
latest_plan = database.get_latest_plan()
logs = database.get_negotiation_logs()

# Top metric bar
m1, m2, m3, m4 = st.columns(4)
pending_count = len([r for r in reports if r.get("status") == "PENDING"])
truck_avail = sum(i["qty_available"] for i in inventory if i["res"] == "TRUCK")

m1.metric("Pending Reports", pending_count)
m2.metric("Available Trucks", truck_avail)
m3.metric("Total Ingested", len(reports))
m4.metric("Active Plan", latest_plan["plan_id"] if latest_plan else "None")

st.divider()

col_left, col_right = st.columns([1.1, 0.9])

with col_left:
    st.subheader("📥 Incoming Mesh Reports")
    if reports:
        df_reports = pd.DataFrame(reports)
        display_cols = ["id", "shelter", "res", "qty", "urg", "ppl", "hops", "status", "note"]
        avail_cols = [c for c in display_cols if c in df_reports.columns]
        st.dataframe(df_reports[avail_cols], use_container_width=True, hide_index=True)
    else:
        st.info("No reports ingested yet. Use sidebar to pre-seed or ingest reports.")

    st.subheader("📦 HQ Depot Inventory")
    if inventory:
        df_inv = pd.DataFrame(inventory)
        st.dataframe(df_inv[["unit_id", "res", "qty_available", "qty_total", "status", "location"]], use_container_width=True, hide_index=True)
    else:
        st.info("Inventory empty.")

with col_right:
    st.subheader("📋 Latest Dispatch Plan")
    if latest_plan:
        plan_data = latest_plan.get("plan_data", {})
        st.markdown(f"**Plan ID:** `{latest_plan['plan_id']}` (Version {plan_data.get('v')})")
        
        # Allocations
        st.markdown("**Allocations:**")
        allocations = plan_data.get("allocations", [])
        if allocations:
            for a in allocations:
                st.success(f"★ **{a['unit']}** ({a['res']}) → **{a['to']}** (ETA: {a['eta_min']} mins)")
        else:
            st.write("None")

        # Deferred
        deferred = plan_data.get("deferred", [])
        if deferred:
            st.markdown("**Deferred Shelters:**")
            for d in deferred:
                st.error(f"✗ **{d['sh']}** ({d['res']}): {d['reason']}")

        # Explanation
        st.markdown("**Agent Explanation (≤280 chars):**")
        st.info(f"💬 \"{plan_data.get('explanation')}\"")
        st.caption(f"Length: {len(plan_data.get('explanation', ''))} / 280 characters")
    else:
        st.info("No dispatch plan generated yet.")

    st.subheader("📜 Negotiation Audit Log")
    if logs:
        for entry in logs[:8]:
            st.markdown(f"**Step {entry['step']} — {entry['agent']}**  \n_{entry['content']}_")
    else:
        st.caption("No negotiation logs yet.")
