import time
import uuid
from typing import List, Dict, Any, Optional
from hq.models import (
    DispatchPlanModel,
    AllocationItem,
    DeferredItem
)
from hq.db import database

def create_dispatch_plan(
    allocations: List[AllocationItem],
    deferred: List[DeferredItem],
    explanation: str,
    source_report_ids: List[str],
    plan_id: Optional[str] = None
) -> DispatchPlanModel:
    """
    Constructs and validates the final DispatchPlanModel.
    """
    pid = plan_id or f"p_{int(time.time())}_{uuid.uuid4().hex[:4]}"
    now = int(time.time())
    
    # Ensure explanation does not exceed 280 chars
    safe_explanation = explanation[:280] if len(explanation) > 280 else explanation

    return DispatchPlanModel(
        v=1,
        plan_id=pid,
        ts=now,
        allocations=allocations,
        deferred=deferred,
        explanation=safe_explanation,
        source_report_ids=source_report_ids
    )

def finalize_and_store_plan(
    plan: DispatchPlanModel,
    db_path: Optional[str] = None
) -> None:
    """
    Persists the plan in SQLite and updates report statuses to ALLOCATED or DEFERRED.
    """
    database.save_plan(plan, db_path=db_path)
    
    # Mark reports appropriately
    allocated_shelters = {a.to for a in plan.allocations}
    for rep_id in plan.source_report_ids:
        rep = database.get_report(rep_id, db_path=db_path)
        if rep:
            sh = rep.get("shelter")
            if sh in allocated_shelters:
                database.update_report_status(rep_id, "ALLOCATED", db_path=db_path)
            else:
                database.update_report_status(rep_id, "DEFERRED", db_path=db_path)
