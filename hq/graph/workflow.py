import time
import logging
from typing import TypedDict, List, Dict, Any, Optional
from langgraph.graph import StateGraph, START, END

from hq.models import DispatchPlanModel, AllocationItem, DeferredItem
from hq.db import database
from hq.agents.triage import rank_reports
from hq.agents.inventory import detect_conflicts
from hq.solver.solver import solve_resource_allocation
from hq.agents.negotiator import generate_explanation
from hq.agents.dispatch import create_dispatch_plan, finalize_and_store_plan
from hq.agents.ollama_client import OllamaClient

logger = logging.getLogger("Workflow")

class AgentWorkflowState(TypedDict):
    db_path: Optional[str]
    reports: List[Dict[str, Any]]
    shelters: Dict[str, Dict[str, Any]]
    inventory: List[Dict[str, Any]]
    ranked_reports: List[Dict[str, Any]]
    conflicts: Dict[str, Any]
    allocations: List[AllocationItem]
    deferred: List[DeferredItem]
    source_report_ids: List[str]
    explanation: str
    plan: Optional[DispatchPlanModel]
    error: Optional[str]

def triage_step(state: AgentWorkflowState) -> Dict[str, Any]:
    db_path = state.get("db_path")
    reports = state.get("reports", [])
    if not reports:
        reports = database.get_pending_reports(db_path=db_path)

    shelter_list = database.get_shelters(db_path=db_path)
    shelters_by_id = {s["id"]: s for s in shelter_list}

    ranked = rank_reports(reports, shelters_by_id)
    
    # Log triage step
    plan_id_stub = f"cycle_{int(time.time())}"
    summary_rank = ", ".join([f"{r.get('shelter') or r.get('sh')} (urg={r.get('urg')}, ppl={r.get('ppl')})" for r in ranked])
    database.log_negotiation_step(
        plan_id=plan_id_stub,
        step=1,
        agent="TriageAgent",
        content=f"Ranked {len(ranked)} reports by policy: {summary_rank}",
        db_path=db_path
    )

    return {
        "reports": reports,
        "shelters": shelters_by_id,
        "ranked_reports": ranked
    }

def inventory_step(state: AgentWorkflowState) -> Dict[str, Any]:
    db_path = state.get("db_path")
    ranked = state.get("ranked_reports", [])
    
    inv = database.get_inventory(db_path=db_path)
    conflict_data = detect_conflicts(ranked, inv)
    
    # Log inventory step
    plan_id_stub = f"cycle_{int(time.time())}"
    conflicts = conflict_data.get("conflicts", [])
    if conflicts:
        c_desc = "; ".join([f"{c['resource']}: demand {c['demand']} vs supply {c['supply']} ({', '.join(c['shelters'])})" for c in conflicts])
        content = f"Inventory conflict detected: {c_desc}"
    else:
        content = "Inventory sufficient for all pending requests."

    database.log_negotiation_step(
        plan_id=plan_id_stub,
        step=2,
        agent="InventoryAgent",
        content=content,
        db_path=db_path
    )

    return {
        "inventory": inv,
        "conflicts": conflict_data
    }

def solver_step(state: AgentWorkflowState) -> Dict[str, Any]:
    db_path = state.get("db_path")
    ranked = state.get("ranked_reports", [])
    inv = state.get("inventory", [])
    
    solution = solve_resource_allocation(ranked, inv)
    allocations = solution["allocations"]
    deferred = solution["deferred"]
    source_ids = solution["source_report_ids"]

    # Log solver decision
    plan_id_stub = f"cycle_{int(time.time())}"
    alloc_desc = ", ".join([f"{a.unit} -> {a.to}" for a in allocations]) or "None"
    def_desc = ", ".join([f"{d.sh} ({d.reason})" for d in deferred]) or "None"
    database.log_negotiation_step(
        plan_id=plan_id_stub,
        step=3,
        agent="DeterministicSolver",
        content=f"Policy decision: Allocated: [{alloc_desc}]. Deferred: [{def_desc}].",
        db_path=db_path
    )

    return {
        "allocations": allocations,
        "deferred": deferred,
        "source_report_ids": source_ids
    }

def negotiator_step(state: AgentWorkflowState) -> Dict[str, Any]:
    db_path = state.get("db_path")
    allocations = state.get("allocations", [])
    deferred = state.get("deferred", [])
    
    # Ollama explanation step
    explanation = generate_explanation(allocations, deferred)

    # Log negotiator rationale
    plan_id_stub = f"cycle_{int(time.time())}"
    database.log_negotiation_step(
        plan_id=plan_id_stub,
        step=4,
        agent="NegotiatorAgent",
        content=f"Verified explanation: '{explanation}'",
        db_path=db_path
    )

    return {
        "explanation": explanation
    }

def dispatch_step(state: AgentWorkflowState) -> Dict[str, Any]:
    db_path = state.get("db_path")
    allocations = state.get("allocations", [])
    deferred = state.get("deferred", [])
    explanation = state.get("explanation", "")
    source_ids = state.get("source_report_ids", [])

    plan = create_dispatch_plan(
        allocations=allocations,
        deferred=deferred,
        explanation=explanation,
        source_report_ids=source_ids
    )

    finalize_and_store_plan(plan, db_path=db_path)

    database.log_negotiation_step(
        plan_id=plan.plan_id,
        step=5,
        agent="DispatchAgent",
        content=f"Plan {plan.plan_id} stored and signed. Dispatched to mesh outbox.",
        db_path=db_path
    )

    return {
        "plan": plan
    }

def build_workflow() -> Any:
    builder = StateGraph(AgentWorkflowState)
    builder.add_node("triage", triage_step)
    builder.add_node("inventory", inventory_step)
    builder.add_node("solver", solver_step)
    builder.add_node("negotiator", negotiator_step)
    builder.add_node("dispatch", dispatch_step)

    builder.add_edge(START, "triage")
    builder.add_edge("triage", "inventory")
    builder.add_edge("inventory", "solver")
    builder.add_edge("solver", "negotiator")
    builder.add_edge("negotiator", "dispatch")
    builder.add_edge("dispatch", END)

    return builder.compile()

# Global compiled graph
allocation_workflow = build_workflow()

def run_allocation_cycle(db_path: Optional[str] = None) -> Optional[DispatchPlanModel]:
    """
    Executes one complete allocation cycle over pending reports.
    """
    initial_state: AgentWorkflowState = {
        "db_path": db_path,
        "reports": [],
        "shelters": {},
        "inventory": [],
        "ranked_reports": [],
        "conflicts": {},
        "allocations": [],
        "deferred": [],
        "source_report_ids": [],
        "explanation": "",
        "plan": None,
        "error": None
    }
    
    result = allocation_workflow.invoke(initial_state)
    return result.get("plan")
