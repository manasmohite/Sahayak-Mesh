# Sahayak Mesh — End-to-End System Walkthrough & Flow Guide

> **Project:** Sahayak Mesh — An Edge-AI and P2P Mesh Framework for Off-Grid Disaster Resource Orchestration  
> **Team SP-19:** Krisha Oswal, Aarika Shah, Manas Mohite, Gaurika Nawani | **Guide:** Prof. Sonali Potdar  
> **Document Purpose:** Complete architectural walkthrough explaining the data flow, component interactions, and execution runbook.

---

## 1. What is Sahayak Mesh?

In catastrophic disasters (floods, earthquakes, cyclones), cellular towers and power grids frequently collapse, leaving disaster shelters cut off from emergency headquarters (Field HQ). 

Existing solutions either:
1. Require internet/cloud connectivity (which doesn't exist post-disaster), or
2. Are simple peer-to-peer walkie-talkie / chat apps (like Bridgefy) where humans must manually read and reconcile hundreds of chaotic text messages.

**Sahayak Mesh** solves both problems:
- **Zero-Infrastructure Transport:** Opportunistic, store-and-forward peer-to-peer mesh over low-power Bluetooth/Nearby Connections. Phones carry encrypted packets across physical space (delay-tolerant epidemic routing).
- **Edge AI & Deterministic Orchestration:** An on-device SLM turns unstructured spoken/typed voice reports into compact structured JSON. At HQ, a local multi-agent system (Triage, Inventory, Solver, Negotiator, Dispatch) mathematically resolves resource conflicts (e.g. 2 shelters competing for 1 remaining rescue truck) and explains the decision in plain language.

---

## 2. High-Level Architecture & Hardware Topology

```
FIELD LAYER (Android, Offline)                           HQ LAYER (Local Laptop, No Cloud)
┌─────────────────────────────────┐                     ┌──────────────────────────────────┐
│ Phone A (Volunteer at S2)       │                     │ Phone C (HQ Gateway Phone)       │
│  Voice/Text ─► Gemma 2B SLM     │                     │  Nearby listener ─► verify packet│
│  Validate ─► Sign & Encrypt     │                     └────────────────┬─────────────────┘
│  SQLite Outbox                  │                                      │ USB (adb reverse tcp:8000)
└───────────────┬─────────────────┘                     ┌────────────────▼─────────────────┐
                │ Nearby BLE (P2P_CLUSTER)              │ Local Laptop (Python 3.11)       │
┌───────────────▼─────────────────┐                     │  FastAPI (POST /report)          │
│ Phone B (Relay Node in Transit) │ ◄── Epidemic ──►    │  SQLite State Database           │
│  Summary-vector exchange        │      Sync           │  LangGraph Multi-Agent Pipeline: │
│  Buffer / Dedupe / TTL          │                     │   • Triage Agent (Scorer)        │
└───────────────┬─────────────────┘                     │   • Inventory Agent (Shortages)  │
                └────────────────────────► Phone C      │   • Deterministic Solver (Decider)│
                                                        │   • Negotiator Agent (Ollama 3B) │
                                                        │   • Dispatch Agent (Plan Maker)  │
                                                        │  Streamlit HQ Dashboard          │
                                                        └────────────────┬─────────────────┘
                                                                         │ Signed Dispatch Plan
                ◄───────── Plan propagated back through mesh ────────────┘
```

### The 4-Device Demo World
- **Phone A (Volunteer for Shelter 2):** Highest RAM phone. Runs offline Speech/Text and on-device SLM.
- **Phone B (Relay Node):** Carried by a volunteer/patrol walking between locations. Buffers and relays packets.
- **Phone C (HQ Gateway Phone):** Acts as the hardware Bluetooth bridge for the laptop (since laptops cannot run Google Play Nearby Connections natively).
- **HQ Laptop:** Runs the FastAPI ingest server, SQLite database, LangGraph agents, deterministic solver, local Ollama LLM, and Streamlit dashboard.

---

## 3. The Lifecycle of an Emergency Request (Step-by-Step Flow)

```
[1. Voice/Text] ─► [2. SLM Extraction] ─► [3. Validation Gate] ─► [4. Sign & Encrypt]
                                                                           │
[8. Field UI]   ◄─ [7. Return Mesh]    ◄─ [6. HQ Agents & Solver] ◄─ [5. P2P Mesh Relay]
```

### Step 1: Field Input (Shelter S2)
A volunteer at Shelter 2 observes critical flooding. With **Wi-Fi and mobile data completely disabled**, they speak or type:
> *"Shelter two needs a truck, a hundred and twenty people stranded, road flooded, it's urgent."*

### Step 2: On-Device SLM Extraction
The on-device SLM (MediaPipe Gemma 2B int4) runs locally on Phone A.
- **Golden Rule:** The LLM fills **only 5 fields**: `res, qty, urg, ppl, note`.
- The Android app automatically injects immutable device fields: `id` (random 8-hex), `ts` (unix timestamp), `sh` (`S2`), and offline `loc` (GPS `[lat, lon]`).
- Raw SLM output:
  ```json
  {"res": "TRUCK", "qty": 1, "urg": 4, "ppl": 120, "note": "road flooded, elderly stranded"}
  ```

### Step 3: Non-Negotiable Validation Fallback Chain
Before anything enters the transmission queue, it passes through `ExtractionValidator.kt`:
1. **JSON & Enum Check:** Verifies `res` is in `[TRUCK, MEDICAL_KIT, FOOD_PACK, WATER, BLANKET, BOAT, PERSONNEL]`.
2. **Range Clamping:** Clamps `urg` to 1–5, `qty` to 1–999, `ppl` to 0–9999, `note` to ≤40 chars.
3. **Regex/Keyword Fallback:** If the SLM produces invalid JSON, rule-based keyword extraction parses the prompt automatically.
4. **Confirm Screen:** Volunteer sees a quick confirmation UI before the report enters the outbox.

### Step 4: Wire Packet Packaging & Encryption
The report is assembled into a wire packet (`shared/schemas/packet.schema.json`):
- **Header:** `magic="SMSH"`, `ver=1`, `msg_id="a3f9c21b"`, `type="REPORT"`, `signer_id="11223344"`, `hop_count=0`, `ttl_expiry=1767484800`.
- **Confidentiality:** Payload sealed with libsodium to the Field HQ's public key (relays cannot read reports).
- **Integrity:** Ed25519 signature over header + ciphertext.

### Step 5: Epidemic Mesh Relay (Nearby Connections)
Phone A connects to Phone B over Google Nearby Connections (`Strategy.P2P_CLUSTER`, low-power BLE):
1. Phones exchange summary vectors of held message IDs.
2. Phone A transmits the missing packet to Phone B (`hop_count` becomes 1).
3. Phone B stores the packet in its Room SQLite outbox with deduplication.
4. As Phone B moves toward Field HQ, it encounters Phone C (HQ Gateway) and forwards the packet (`hop_count` becomes 2).

### Step 6: Gateway Bridge to Laptop
Phone C verifies the packet signature, decrypts the payload, and forwards the JSON over USB via `adb reverse tcp:8000 tcp:8000`:
```http
POST http://localhost:8000/report
Content-Type: application/json
```
HQ's FastAPI server enforces `msg_id` deduplication (`seen_packets` table) and records `hops=2`.

### Step 7: HQ Multi-Agent Allocation (LangGraph)
Field HQ already has a pre-seeded request from Shelter 1 (`S1` requesting 1 TRUCK, `urg=2`, `ppl=40`).
Now `S2` arrives requesting 1 TRUCK (`urg=4`, `ppl=120`). But HQ depot has **only 1 TRUCK (`T1`)**.

The LangGraph state machine executes:
1. **Triage Agent (`triage.py`):** Calculates priority tuples. S2 scores higher than S1 due to urgency (4 vs 2) and people (120 vs 40).
2. **Inventory Agent (`inventory.py`):** Flags conflict: TRUCK demand = 2, supply = 1.
3. **Deterministic Solver (`solver.py`):** The absolute authority! Applies strict policy order:
   $$\text{Urgency} > \text{People} > \text{Wait Time} > \text{Proximity}$$
   - **Winner:** Allocates `T1` to `S2` (ETA: 16 mins).
   - **Deferred:** `S1` deferred with explicit reason: *"S2 prioritized due to higher urgency (urg 4 vs urg 2)."*
4. **Negotiator Agent (`negotiator.py`):** Calls local Ollama LLM (3B model) to write a plain-language summary (≤280 chars).
   - **Guardrail:** If the LLM contradicts the solver (e.g. claims S1 won or S2 was deferred), the system rejects the text and falls back to deterministic explanation:
     > *"Dispatched: T1 -> S2 (ETA 16m). Deferred: S1 deferred (S2 prioritized due to higher urgency (urg 4 vs urg 2).)"*
5. **Dispatch Agent (`dispatch.py`):** Generates and signs `DispatchPlanModel` (`p_1794874632_6bde`).

### Step 8: Reverse Mesh Propagation
The signed dispatch plan is fetched by Phone C via `GET /dispatch/pending`, injected into the mesh as a `DISPATCH_PLAN` packet, relayed C → B → A, and displayed on the volunteer's phone.

---

## 4. Deep-Dive: Stage 4 Android Vertical Slice

Stage 4 connects the entire hardware-to-laptop loop using a single unified Android application with three operating modes:

```
[Phone A: Volunteer]                [Phone B: Relay Node]             [Phone C: HQ Gateway]        [Laptop: Local HQ]
        │                                    │                                  │                        │
        │ 1. File S2 Report                  │                                  │                        │
        │    (Saved in Outbox)               │                                  │                        │
        │                                    │                                  │                        │
        │ 2. BLE Encounter                   │                                  │                        │
        ├───────────────────────────────────►│                                  │                        │
        │    Exchange Summary Vectors        │                                  │                        │
        │    Send missing S2 packet          │                                  │                        │
        │                                    │ 3. Buffer in Outbox              │                        │
        │                                    │    Increment Hop Count (1)       │                        │
        │                                    │                                  │                        │
        │                                    │ 4. BLE Encounter                 │                        │
        │                                    ├─────────────────────────────────►│                        │
        │                                    │    Exchange Summary Vectors      │                        │
        │                                    │    Send missing S2 packet        │                        │
        │                                    │                                  │ 5. Increment Hop (2)   │
        │                                    │                                  │                        │
        │                                    │                                  │ 6. USB Bridge          │
        │                                    │                                  │    POST /report        │
        │                                    │                                  ├───────────────────────►│
        │                                    │                                  │    HTTP 200 Accepted   │
        │                                    │                                  │◄───────────────────────┤
        │                                    │                                  │                        │
        │                                    │                                  │                        │ 7. LangGraph Triage,
        │                                    │                                  │                        │    Deterministic Solver
        │                                    │                                  │                        │    & Ollama Explanation
```

### 4.1 Epidemic Summary-Vector Sync (`EpidemicRouter.kt`)
On every peer encounter:
1. **Summary Vector Exchange:** Each peer transmits `{"type": "SUMMARY_VECTOR", "held_ids": ["msg1", "msg2"]}`.
2. **Set Difference:** Each side computes `missing = local_held - peer_held` and selectively transmits only the missing packets.
3. **Loop & Replay Prevention:** Packets already present in the `seen` table are dropped immediately.
4. **Relay Expiration & Hop Limit:** Relays reject packets older than `ttl_expiry` or exceeding 8 hops.

### 4.2 SQLite Outbox Schema (`OutboxStore.kt`)
- `outbox(msg_id PK, packet_blob, created, hop_count, ttl_expiry, source, status, relayed_peers_count)`
- `seen(msg_id PK, first_seen)`
- `peers(endpoint_id PK, peer_name, last_sync)`
- **Buffer Cap & Eviction Policy:** Outbox is capped at 500 packets. When full, expired packets are deleted first; then the oldest packets with the highest hop counts are evicted.

### 4.3 Gateway USB Bridge (`GatewayBridgeClient.kt`)
Phone C connects to the laptop via USB:
- Run `adb reverse tcp:8000 tcp:8000` on the laptop.
- Phone C forwards decrypted/verified packets via HTTP POST to `http://127.0.0.1:8000/report`.
- Laptop's FastAPI server ingests the report, records `hops=2`, and initiates multi-agent triage.

---

## 5. Current Implementation Roadmap & Status

| Stage | Focus Area | Status | Deliverables |
|---|---|---|---|
| **Stage 0** | Dev Environment Setup | ✅ Complete | Python 3.11, Ollama, Java 17, repo structure, git configuration |
| **Stage 1** | Contract Schemas & Tests | ✅ Complete | `report.schema.json`, `packet.schema.json`, `plan.schema.json`, contract tests |
| **Stage 2** | Laptop HQ Subsystem | ✅ Complete | FastAPI ingest, SQLite tables, deterministic solver, LangGraph agents, Ollama explanation, Streamlit dashboard, demo seed script |
| **Stage 3** | Android Risk Spikes | ✅ Complete | Nearby Connections A↔B↔C spike (`NearbySpikeManager`), MediaPipe Gemma LLM benchmark (`MediaPipeLlmRunner`), validation chain, Compose UI |
| **Stage 4** | Android Vertical Slice | ✅ Complete | Single Android app with 3 modes (`VOLUNTEER`, `RELAY`, `HQ_GATEWAY`), Room/SQLite outbox (`OutboxStore`), epidemic summary-vector sync (`EpidemicRouter`), USB gateway bridge (`GatewayBridgeClient`) |
| **Stage 5** | On-Device SLM + Voice | ✅ Complete | Android offline `SpeechRecognizer` (`VoiceInputHelper`), non-negotiable volunteer confirm dialog (`ReportConfirmDialog`) |
| **Stage 6** | End-to-End Cryptography | ✅ Complete | Libsodium X25519 sealed box encryption, Ed25519 digital signatures, `signer_id` allowlist, tamper & unknown signer tests |
| **Stage 7** | Reverse Path | ✅ Complete | Plan propagation C → B → A down the mesh, plan verification, volunteer allocation & deferred UI banner |
| **Stage 8** | Evaluation & Hop HUD | ✅ Complete | Real-time Hop HUD widget, E1 extraction evaluation (100 reports), E5 security property tests, E6 negotiation evaluation (20 scenarios) |

---

## 6. Deep Dive: Security, Reverse Path & Evaluations (Stages 5–8)

### 6.1 Cryptographic Architecture (`hq/crypto/security.py` & `SecurityManager.kt`)
- **Report Confidentiality (Sealed Boxes):** The volunteer phone encrypts the report payload using the Field HQ's X25519 public key (`crypto_box_seal`). Relay phones (Phone B) and unauthorized observers cannot decrypt or read the contents.
- **Authenticity & Integrity (Ed25519 Signatures):** The volunteer signs the immutable header (`magic|ver|msg_id|type|signer_id|`) concatenated with the ciphertext body using their private key. Relays modify only `hop_count` and `ttl_expiry`.
- **Sender Identification & Allowlist:** The packet header contains `signer_id` (first 8 hex characters of SHA-256 of the sender's Ed25519 public key). HQ looks up this key in its pre-provisioned allowlist.
- **Replay & Tamper Protection:** 
  - If a single bit in the header or ciphertext is altered, signature verification fails and the packet is dropped.
  - If `signer_id` is not in HQ's allowlist, the packet is rejected.
  - Duplicate packets are discarded via SQLite `seen_packets` deduplication.

### 6.2 Reverse Path: Dispatch Plan Delivery (C → B → A)
1. When HQ agents resolve resource allocations, HQ signs the plan JSON with its Ed25519 key.
2. Phone C (HQ Gateway) pulls the plan via `GET /dispatch/pending` over the USB bridge.
3. Phone C wraps the plan in a `DISPATCH_PLAN` packet (`hop_count=0`) and saves it to its outbox.
4. Epidemic sync carries the plan back through the mesh (C → B → A).
5. When Phone A (Shelter S2) receives the plan, it verifies the HQ signature, parses the allocations and trade-off explanation, and renders the green dispatch confirmation card.

### 6.3 Quantitative Evaluation Suite (E1, E5, E6)
- **E1: Extraction Quality (`eval/extraction/run_extraction_eval.py`):**
  - Benchmark suite of 100 disaster reports across all 7 closed resource types.
  - **Resource Exact-Match:** 90.0% (Target: ≥90%) ✓
  - **Urgency Exact-Match (±0):** 95.0% (Target: ≥85%) ✓
  - **Urgency Tolerance (±1):** 100.0% (Target: ≥95%) ✓
  - **JSON Schema Validity:** 100.0% (Target: 100%) ✓
- **E5: Security Property Tests (`eval/security/test_security.py`):**
  - Valid packets verify and decrypt cleanly.
  - Tampered packets (1 altered byte in ciphertext) fail verification and are rejected.
  - Unknown signers (unregistered `signer_id`) are rejected.
- **E6: Multi-Agent Negotiation Evaluation (`eval/negotiation/run_negotiation_eval.py`):**
  - 20 scripted disaster conflict scenarios evaluated against the deterministic solver.
  - **Policy Agreement Rate:** 100.0% (Target: 100%) ✓
  - **Explanation Length Compliance (≤280 chars):** 100.0% (Target: 100%) ✓

---

## 7. Quickstart: How to Run the Project Right Now

### 6.1 Run the Full Test Suite
Runs all contract, model, database, solver, and workflow tests:
```powershell
python -m pytest tests/
```

### 6.2 Run the 1-Truck / 2-Shelters Conflict Demo
Runs the complete multi-agent allocation cycle in a single command:
```powershell
python demo/seed_demo.py
```

### 6.3 Start the HQ Backend Server
```powershell
python -m uvicorn hq.api.server:app --host 0.0.0.0 --port 8000 --reload
```
Test endpoints:
- Health check: `http://localhost:8000/health`
- Status check: `http://localhost:8000/status`
- Reports list: `http://localhost:8000/reports`
- Pending dispatch: `http://localhost:8000/dispatch/pending`

### 6.4 Launch the Streamlit HQ Dashboard
```powershell
python -m streamlit run hq/dashboard/app.py
```
Open [http://localhost:8501](http://localhost:8501) to interactively trigger reports, view inventory, and trace multi-agent negotiation logs.

### 6.5 Open and Build the Android App (Stages 3 & 4)
1. Open Android Studio.
2. Open `d:\GitHub\Sahayak-Mesh\android`.
3. Connect your Android phone with USB Debugging enabled.
4. Click **Run** (`Shift + F10`) to deploy the app to your phone.

### 6.6 Running the Stage 4 Vertical Slice Across 3 Phones & 1 Laptop
1. **Laptop:**
   - Start the FastAPI backend: `python -m uvicorn hq.api.server:app --port 8000`
   - Connect **Phone C (HQ Gateway)** via USB cable.
   - Run in terminal: `adb reverse tcp:8000 tcp:8000`
2. **Phone C (HQ Gateway):**
   - In app, select mode chip **Gateway (Phone C)**.
   - Tap **Test USB Connection** (confirms `USB BRIDGE ONLINE`).
   - Tap **Start Mesh**.
3. **Phone B (Relay Node):**
   - In app, select mode chip **Relay (Phone B)**.
   - Tap **Start Mesh**.
4. **Phone A (Volunteer):**
   - In app, select mode chip **Volunteer (Phone A)**.
   - Tap **Start Mesh**.
   - Tap **🚨 File S2 Flood Report (1 TRUCK, urg=4, 120 ppl)**.
5. **Observe the End-to-End Hop:**
   - Phone A saves to Room outbox (`hops=0`) and relays to Phone B.
   - Phone B receives via summary-vector exchange (`hops=1`), buffers in its outbox, and relays to Phone C.
   - Phone C receives (`hops=2`) and immediately POSTs over USB to `http://127.0.0.1:8000/report`.
   - On the Laptop's terminal and Streamlit dashboard: The report appears with `hops=2`, Triage ranks it, Solver allocates `T1`, and Ollama provides the trade-off rationale!

---

## 7. Key Principles & Viva Defense Cheat Sheet

1. **"The LLM proposes, code decides."**  
   Never let an LLM do allocation math or make resource decisions. The deterministic solver is the sole authority; the LLM only writes plain-language explanations. If the LLM disagrees with the solver, the solver wins.
2. **"Zero infrastructure: no internet, no cellular, no access point."**  
   Do not claim "no Wi-Fi radio ever" because Google Nearby Connections may use Wi-Fi Direct or Bluetooth peer-to-peer. Claim "zero infrastructure".
3. **Replay Protection in DTN:**  
   Because mesh routing has delay-tolerant store-and-forward latency and node clocks drift, do not use narrow sliding timestamp windows. Use strict `msg_id` deduplication (`seen_packets` table). `ttl_expiry` (~72 hours) is strictly for storage cache eviction.
4. **Payload Size vs Packet Size:**  
   The structured JSON payload target is ~100–150 bytes. The full sealed, encrypted, and signed packet is ~230–400 bytes. Report both numbers honestly.
