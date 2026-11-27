import sqlite3
import json
import time
from pathlib import Path
from typing import List, Optional, Dict, Any
from hq.models import (
    ReportModel,
    ReportRecord,
    InventoryRecord,
    ShelterRecord,
    DispatchPlanModel,
    ResourceType
)

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "sahayak_hq.db"
SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"

def get_connection(db_path: Optional[str] = None) -> sqlite3.Connection:
    target_path = db_path or str(DEFAULT_DB_PATH)
    conn = sqlite3.connect(target_path)
    conn.row_factory = sqlite3.Row
    return conn

def init_db(db_path: Optional[str] = None) -> None:
    conn = get_connection(db_path)
    with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
        schema_sql = f.read()
    with conn:
        conn.executescript(schema_sql)
    conn.close()

def reset_database(db_path: Optional[str] = None) -> None:
    """Drops existing tables and re-initializes clean schema."""
    conn = get_connection(db_path)
    tables = ["reports", "inventory", "shelters", "allocations", "plans", "negotiation_log", "seen_packets"]
    with conn:
        for t in tables:
            conn.execute(f"DROP TABLE IF EXISTS {t}")
    conn.close()
    init_db(db_path)
    seed_demo_inventory_and_shelters(db_path)

def is_packet_seen(msg_id: str, db_path: Optional[str] = None) -> bool:
    conn = get_connection(db_path)
    cursor = conn.cursor()
    cursor.execute("SELECT 1 FROM seen_packets WHERE msg_id = ?", (msg_id,))
    row = cursor.fetchone()
    conn.close()
    return row is not None

def mark_packet_seen(msg_id: str, db_path: Optional[str] = None) -> bool:
    """Returns True if newly marked, False if already seen (duplicate)."""
    conn = get_connection(db_path)
    try:
        with conn:
            conn.execute(
                "INSERT INTO seen_packets (msg_id, first_seen) VALUES (?, ?)",
                (msg_id, int(time.time()))
            )
        return True
    except sqlite3.IntegrityError:
        return False
    finally:
        conn.close()

def save_report(report: ReportModel, hops: int = 0, db_path: Optional[str] = None) -> bool:
    """
    Inserts a report. Returns True if inserted, False if duplicate id exists.
    """
    conn = get_connection(db_path)
    loc_json = json.dumps(report.loc) if report.loc is not None else None
    now = int(time.time())
    try:
        with conn:
            conn.execute(
                """
                INSERT INTO reports (id, ts, shelter, res, qty, urg, ppl, loc, note, hops, received_at, status)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'PENDING')
                """,
                (
                    report.id,
                    report.ts,
                    report.sh,
                    report.res.value,
                    report.qty,
                    report.urg,
                    report.ppl,
                    loc_json,
                    report.note,
                    hops,
                    now
                )
            )
        return True
    except sqlite3.IntegrityError:
        return False
    finally:
        conn.close()

def get_report(report_id: str, db_path: Optional[str] = None) -> Optional[Dict[str, Any]]:
    conn = get_connection(db_path)
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM reports WHERE id = ?", (report_id,))
    row = cursor.fetchone()
    conn.close()
    if not row:
        return None
    d = dict(row)
    if d["loc"]:
        d["loc"] = json.loads(d["loc"])
    return d

def get_pending_reports(db_path: Optional[str] = None) -> List[Dict[str, Any]]:
    conn = get_connection(db_path)
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM reports WHERE status = 'PENDING' ORDER BY ts ASC")
    rows = cursor.fetchall()
    conn.close()
    results = []
    for r in rows:
        d = dict(r)
        if d["loc"]:
            d["loc"] = json.loads(d["loc"])
        results.append(d)
    return results

def get_all_reports(db_path: Optional[str] = None) -> List[Dict[str, Any]]:
    conn = get_connection(db_path)
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM reports ORDER BY received_at DESC")
    rows = cursor.fetchall()
    conn.close()
    results = []
    for r in rows:
        d = dict(r)
        if d["loc"]:
            d["loc"] = json.loads(d["loc"])
        results.append(d)
    return results

def update_report_status(report_id: str, status: str, db_path: Optional[str] = None) -> None:
    conn = get_connection(db_path)
    with conn:
        conn.execute("UPDATE reports SET status = ? WHERE id = ?", (status, report_id))
    conn.close()

def get_inventory(db_path: Optional[str] = None) -> List[Dict[str, Any]]:
    conn = get_connection(db_path)
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM inventory")
    rows = cursor.fetchall()
    conn.close()
    return [dict(r) for r in rows]

def get_shelters(db_path: Optional[str] = None) -> List[Dict[str, Any]]:
    conn = get_connection(db_path)
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM shelters")
    rows = cursor.fetchall()
    conn.close()
    results = []
    for r in rows:
        d = dict(r)
        if d["loc"]:
            d["loc"] = json.loads(d["loc"])
        results.append(d)
    return results

def seed_demo_inventory_and_shelters(db_path: Optional[str] = None) -> None:
    """
    Seeds the demo world:
    - Exactly 1 truck (T1) available at HQ
    - Shelters S1 (Shelter One) and S2 (Shelter Two)
    """
    conn = get_connection(db_path)
    with conn:
        # Shelters
        conn.execute(
            """
            INSERT OR REPLACE INTO shelters (id, name, loc, priority_weight, capacity)
            VALUES (?, ?, ?, ?, ?)
            """,
            ("S1", "Shelter One (North Ridge)", json.dumps([18.5304, 73.8667]), 1.0, 150)
        )
        conn.execute(
            """
            INSERT OR REPLACE INTO shelters (id, name, loc, priority_weight, capacity)
            VALUES (?, ?, ?, ?, ?)
            """,
            ("S2", "Shelter Two (Riverbank)", json.dumps([18.5204, 73.8567]), 1.2, 200)
        )

        # Inventory - exactly 1 TRUCK
        conn.execute(
            """
            INSERT OR REPLACE INTO inventory (unit_id, res, qty_total, qty_available, location, status)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            ("T1", "TRUCK", 1, 1, "HQ_DEPOT", "AVAILABLE")
        )
        # Some fallback supplies
        conn.execute(
            """
            INSERT OR REPLACE INTO inventory (unit_id, res, qty_total, qty_available, location, status)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            ("F1", "FOOD_PACK", 50, 50, "HQ_DEPOT", "AVAILABLE")
        )
    conn.close()

def save_plan(plan: DispatchPlanModel, db_path: Optional[str] = None) -> None:
    conn = get_connection(db_path)
    raw_json = plan.model_dump_json()
    with conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO plans (plan_id, ts, explanation, raw_json, delivered_to)
            VALUES (?, ?, ?, ?, ?)
            """,
            (plan.plan_id, plan.ts, plan.explanation, raw_json, None)
        )
        for alloc in plan.allocations:
            conn.execute(
                """
                INSERT INTO allocations (plan_id, unit_id, shelter, res, qty, ts)
                VALUES (?, ?, ?, ?, 1, ?)
                """,
                (plan.plan_id, alloc.unit, alloc.to, alloc.res.value, plan.ts)
            )
            # Update inventory status
            conn.execute(
                """
                UPDATE inventory
                SET qty_available = MAX(0, qty_available - 1),
                    status = CASE WHEN qty_available <= 1 THEN 'DISPATCHED' ELSE status END
                WHERE unit_id = ?
                """,
                (alloc.unit,)
            )
    conn.close()

def log_negotiation_step(plan_id: str, step: int, agent: str, content: str, db_path: Optional[str] = None) -> None:
    conn = get_connection(db_path)
    now = int(time.time())
    with conn:
        conn.execute(
            """
            INSERT INTO negotiation_log (plan_id, step, agent, content, ts)
            VALUES (?, ?, ?, ?, ?)
            """,
            (plan_id, step, agent, content, now)
        )
    conn.close()

def get_negotiation_logs(plan_id: Optional[str] = None, db_path: Optional[str] = None) -> List[Dict[str, Any]]:
    conn = get_connection(db_path)
    cursor = conn.cursor()
    if plan_id:
        cursor.execute("SELECT * FROM negotiation_log WHERE plan_id = ? ORDER BY step ASC", (plan_id,))
    else:
        cursor.execute("SELECT * FROM negotiation_log ORDER BY id DESC LIMIT 50")
    rows = cursor.fetchall()
    conn.close()
    return [dict(r) for r in rows]

def get_latest_plan(db_path: Optional[str] = None) -> Optional[Dict[str, Any]]:
    conn = get_connection(db_path)
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM plans ORDER BY ts DESC LIMIT 1")
    row = cursor.fetchone()
    conn.close()
    if not row:
        return None
    d = dict(row)
    d["plan_data"] = json.loads(d["raw_json"])
    return d
