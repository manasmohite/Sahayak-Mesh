# Sahayak Mesh — Architecture Decisions & Log

## Agreed Adjustments (Superseding earlier discussions)

### 1. Hardware Topology (3 phones + 1 laptop)
- **Phone A:** Volunteer for Shelter 2 (S2) — highest RAM, runs on-device SLM.
- **Phone B:** Relay node — runs epidemic sync service.
- **Phone C:** HQ Gateway phone — bridges between Nearby Connections and laptop via USB (`adb reverse tcp:8000 tcp:8000`).
- **Laptop:** Local HQ server running FastAPI, SQLite, LangGraph multi-agent pipeline with deterministic solver, local Ollama (3B model) for explanations, and Streamlit dashboard.
- **Scenario:** S1's competing truck request is pre-seeded in the HQ database. S2's request arrives from the mesh. Plan returns C → B → A.

### 2. Signer ID in Packet Header
- Added `signer_id` to `shared/schemas/packet.schema.json` header: first 4 bytes (8 hex chars) of the SHA-256 hash of the sender's Ed25519 public key.
- Purpose: Allows HQ to immediately look up which public key from its pre-provisioned allowlist to use for signature verification.

### 3. Replay Protection & Deduplication
- DTN (Delay Tolerant Networking) inherently experiences variable latency, store-and-forward delays, and node clock drifts.
- Therefore, HQ relies on strict `msg_id` deduplication (`seen` table / `UNIQUE(id)` in SQLite) rather than narrow sliding timestamp windows.
- `ttl_expiry` remains (~72 hours) strictly for relay outbox storage housekeeping and eviction.

### 4. Wire Encoding
- Compact JSON is used initially for wire encoding to ensure debuggability and rapid iteration. CBOR can be adopted later if payload compression demands it.
- Payload size target is ~100–150 bytes; full signed and sealed packet is ~230–400 bytes. Both numbers are reported honestly.

### 5. Laptop LLM Selection
- Start with a fast local 3B model (e.g. `llama3.2:3b` or `qwen2.5:3b` or `qwen2.5:0.5b` for resource constrained environments) rather than 7B–9B, benchmark latency first.
- Golden rule strictly enforced: Solver decides, LLM only explains. If LLM disagrees with solver, solver wins.

### 6. Thin Dashboard
- Streamlit dashboard replaces complex React frontend to keep laptop layer lightweight and focused on backend orchestration and reliability.
