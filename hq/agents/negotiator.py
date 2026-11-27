import logging
from typing import List, Dict, Any, Optional
from hq.agents.ollama_client import OllamaClient
from hq.models import AllocationItem, DeferredItem

logger = logging.getLogger("Negotiator")

def build_deterministic_explanation(
    allocations: List[AllocationItem],
    deferred: List[DeferredItem]
) -> str:
    """
    Guaranteed deterministic fallback explanation adhering to the 280 char limit.
    """
    parts = []
    if allocations:
        alloc_strs = [f"{a.unit} -> {a.to} (ETA {a.eta_min}m)" for a in allocations]
        parts.append(f"Dispatched: {', '.join(alloc_strs)}.")
    
    if deferred:
        def_strs = [f"{d.sh} deferred ({d.reason})" for d in deferred]
        parts.append(f"Deferred: {'; '.join(def_strs)}")
        
    explanation = " ".join(parts)
    if len(explanation) > 280:
        explanation = explanation[:277] + "..."
    return explanation

def verify_explanation(
    llm_text: str,
    allocations: List[AllocationItem],
    deferred: List[DeferredItem]
) -> bool:
    """
    Enforces golden rule: LLM must not contradict solver decision.
    1. Must be <= 280 chars.
    2. Must mention the winner shelter(s) if allocations exist.
    3. Must NOT claim the allocated winner was deferred.
    4. Must NOT claim the deferred shelter won the allocated unit.
    """
    if not llm_text or len(llm_text) > 280:
        return False
        
    text_lower = llm_text.lower()
    
    # Check that winner shelters are acknowledged and NOT marked deferred
    for alloc in allocations:
        winner = alloc.to.lower()
        if winner not in text_lower:
            logger.warning(f"LLM explanation omitted winner: {alloc.to}")
            return False
        if f"{winner} deferred" in text_lower or f"{winner} was deferred" in text_lower:
            logger.warning(f"LLM contradicted solver: claimed winner {alloc.to} was deferred")
            return False

    # Check that deferred shelters are not falsely reported as receiving the unit
    for d in deferred:
        loser = d.sh.lower()
        bad_phrases = [
            f"allocated to {loser}",
            f"dispatched to {loser}",
            f"sent to {loser}",
            f"assigned to {loser}"
        ]
        if any(bp in text_lower for bp in bad_phrases):
            logger.warning(f"LLM explanation contradicted solver: claimed {d.sh} received resource")
            return False

    return True

def generate_explanation(
    allocations: List[AllocationItem],
    deferred: List[DeferredItem],
    ollama_client: Optional[OllamaClient] = None
) -> str:
    """
    Coordinates explanation generation:
    1. Tries Ollama LLM for a natural summary citing decisive factors.
    2. Validates against solver decision.
    3. If LLM fails, times out, or hallucinates, uses deterministic fallback.
    """
    fallback = build_deterministic_explanation(allocations, deferred)
    
    client = ollama_client or OllamaClient()
    
    # Construct structured prompt
    alloc_summary = ", ".join([f"Unit {a.unit} ({a.res.value}) allocated to {a.to} (ETA: {a.eta_min} min)" for a in allocations])
    def_summary = "; ".join([f"Shelter {d.sh} deferred: {d.reason}" for d in deferred])
    
    prompt = (
        "You are the HQ Disaster Response Coordinator. Provide a clear, concise trade-off summary (UNDER 250 CHARACTERS). "
        "Strictly adhere to these facts:\n"
        f"Allocated: {alloc_summary}\n"
        f"Deferred: {def_summary}\n"
        "Write 1-2 factual sentences stating who received the resource and who was deferred with the decisive factor. "
        "Do NOT invert or alter the decision. Output only the concise summary."
    )
    
    llm_output = client.generate(prompt)
    if llm_output:
        cleaned = llm_output.strip().strip('"')
        if verify_explanation(cleaned, allocations, deferred):
            return cleaned
        logger.info("LLM explanation failed validation or exceeded 280 chars; using deterministic fallback.")

    return fallback
