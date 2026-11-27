import json
import base64
import os
import logging
from contextlib import asynccontextmanager
from typing import Dict, Any, Optional, Union
from fastapi import FastAPI, HTTPException, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import ValidationError

from hq.models import ReportModel, WirePacketModel, DispatchPlanModel
from hq.db import database
from hq.graph.workflow import run_allocation_cycle

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("HQServer")

DB_PATH = os.getenv("SAHAYAK_DB_PATH", None)

@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Initializing HQ database...")
    database.init_db(db_path=DB_PATH)
    inv = database.get_inventory(db_path=DB_PATH)
    if not inv:
        logger.info("Seeding initial inventory and shelters...")
        database.seed_demo_inventory_and_shelters(db_path=DB_PATH)
    yield

app = FastAPI(
    title="Sahayak Mesh HQ Gateway API",
    version="1.0.0",
    description="Local offline HQ API for mesh report ingestion, LangGraph multi-agent allocation, and dispatch delivery.",
    lifespan=lifespan
)

@app.get("/health")
def health_check():
    return {"status": "ok", "service": "sahayak-hq"}

@app.post("/report")
async def ingest_report(request: Request):
    """
    Ingests a report JSON from the HQ Gateway phone over USB (adb reverse) or local network.
    Accepts:
    1. Direct ReportModel JSON: { "v": 1, "id": "...", "sh": "S2", "res": "TRUCK", ... }
    2. WirePacketModel JSON: { "magic": "SMSH", "msg_id": "...", "body": "...", "hop_count": 2, ... }
    Enforces strict msg_id deduplication.
    """
    try:
        raw_body = await request.json()
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Invalid JSON body: {str(e)}")

    report_obj: Optional[ReportModel] = None
    hops = 0

    # Case A: Wire Packet format
    if "magic" in raw_body and raw_body.get("magic") == "SMSH":
        try:
            packet = WirePacketModel(**raw_body)
        except ValidationError as ve:
            raise HTTPException(status_code=422, detail=f"Invalid WirePacket: {ve.errors()}")

        hops = packet.hop_count
        # Check deduplication on packet msg_id
        if not database.mark_packet_seen(packet.msg_id, db_path=DB_PATH):
            logger.info(f"Duplicate wire packet ignored: msg_id={packet.msg_id}")
            return {
                "status": "duplicate",
                "message": "Packet already seen",
                "msg_id": packet.msg_id
            }

        # Decode body (can be plaintext json or base64)
        body_str = packet.body
        try:
            # Try base64 decoding
            decoded = base64.b64decode(body_str).decode("utf-8")
            body_json = json.loads(decoded)
        except Exception:
            try:
                body_json = json.loads(body_str)
            except Exception:
                raise HTTPException(status_code=400, detail="Cannot parse packet body as JSON")

        try:
            report_obj = ReportModel(**body_json)
        except ValidationError as ve:
            raise HTTPException(status_code=422, detail=f"Invalid Report payload in packet: {ve.errors()}")

    # Case B: Direct Report payload
    else:
        try:
            report_obj = ReportModel(**raw_body)
        except ValidationError as ve:
            raise HTTPException(status_code=422, detail=f"Invalid Report JSON: {ve.errors()}")

        # Deduplication on report ID
        if not database.mark_packet_seen(report_obj.id, db_path=DB_PATH):
            logger.info(f"Duplicate report ignored: id={report_obj.id}")
            return {
                "status": "duplicate",
                "message": "Report already seen",
                "id": report_obj.id
            }

    # Save to reports table
    inserted = database.save_report(report_obj, hops=hops, db_path=DB_PATH)
    if not inserted:
        return {
            "status": "duplicate",
            "message": "Report ID already stored in DB",
            "id": report_obj.id
        }

    logger.info(f"Report ingested: id={report_obj.id}, shelter={report_obj.sh}, res={report_obj.res}, hops={hops}")
    return {
        "status": "accepted",
        "id": report_obj.id,
        "shelter": report_obj.sh,
        "resource": report_obj.res,
        "urgency": report_obj.urg,
        "people": report_obj.ppl,
        "hops": hops
    }

@app.post("/allocate")
def trigger_allocation():
    """
    Triggers the LangGraph allocation workflow across pending reports.
    Returns the generated DispatchPlan.
    """
    pending = database.get_pending_reports(db_path=DB_PATH)
    if not pending:
        return {
            "status": "no_pending_reports",
            "message": "No pending reports to allocate."
        }

    logger.info(f"Triggering allocation cycle for {len(pending)} pending reports...")
    plan = run_allocation_cycle(db_path=DB_PATH)
    if not plan:
        raise HTTPException(status_code=500, detail="Failed to generate dispatch plan.")

    return {
        "status": "plan_generated",
        "plan": plan.model_dump()
    }

@app.get("/dispatch/pending")
def get_pending_dispatch():
    """
    Returns the latest dispatch plan ready to be pulled by the HQ gateway phone
    to be signed and transmitted back into the mesh.
    """
    latest = database.get_latest_plan(db_path=DB_PATH)
    if not latest:
        return {"plan": None}

    return {
        "plan": latest["plan_data"],
        "created_at": latest["ts"]
    }

@app.get("/status")
def get_system_status():
    all_reports = database.get_all_reports(db_path=DB_PATH)
    pending = [r for r in all_reports if r.get("status") == "PENDING"]
    inv = database.get_inventory(db_path=DB_PATH)
    latest_plan = database.get_latest_plan(db_path=DB_PATH)
    
    return {
        "total_reports": len(all_reports),
        "pending_reports": len(pending),
        "inventory": inv,
        "latest_plan_id": latest_plan["plan_id"] if latest_plan else None
    }

@app.get("/reports")
def get_reports():
    return database.get_all_reports(db_path=DB_PATH)

@app.get("/inventory")
def get_inventory():
    return database.get_inventory(db_path=DB_PATH)

@app.get("/shelters")
def get_shelters():
    return database.get_shelters(db_path=DB_PATH)

@app.get("/negotiation_logs")
def get_negotiation_logs(plan_id: Optional[str] = None):
    return database.get_negotiation_logs(plan_id=plan_id, db_path=DB_PATH)

@app.post("/demo/reset")
def reset_demo_state():
    """
    Resets the database and seeds the exact demo initial condition:
    - S1 and S2 shelters
    - Exactly 1 TRUCK (T1) available
    - Clears all reports and previous plans
    """
    database.reset_database(db_path=DB_PATH)
    logger.info("Demo state reset: DB wiped, inventory seeded with 1 TRUCK.")
    return {"status": "reset_successful", "inventory": database.get_inventory(db_path=DB_PATH)}
