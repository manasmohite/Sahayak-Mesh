# Sahayak Mesh (सहायक मेश)

> **Offline-First Edge-AI and Delay-Tolerant P2P Mesh Framework for Post-Disaster Resource Orchestration**  
> *Zero Infrastructure • On-Device SLM Extraction • Deterministic Multi-Agent Solver • End-to-End Cryptography*

---

## 📌 Project Overview

In catastrophic disasters (floods, cyclones, earthquakes), cellular towers and power infrastructure frequently collapse, severing disaster shelters from emergency coordination headquarters. 

Existing emergency communication tools either:
1. **Rely on external infrastructure** (cloud servers, internet, cellular connectivity), or
2. **Are unstructured messaging tools** (walkie-talkie apps like Bridgefy) that flood relief coordinators with chaotic, unparsed text messages that require hours of manual triage.

**Sahayak Mesh** solves both challenges by combining:
- **Zero-Infrastructure Transport:** Opportunistic, store-and-forward peer-to-peer epidemic mesh routing over Bluetooth Low Energy (BLE) / Google Nearby Connections. Physical movement of volunteer phones bridges disconnected zones across physical space.
- **Edge-AI Structured Extraction:** On-device Small Language Models (MediaPipe Gemma 2B int4) parse unstructured volunteer voice/text reports into strict, validated JSON schemas with a non-negotiable fallback chain.
- **Deterministic Multi-Agent Resource Allocation:** At Field HQ, a local multi-agent system powered by LangGraph, a deterministic solver, and a local Ollama LLM mathematical resolves competing shelter requests (e.g., 2 shelters competing for 1 remaining rescue truck) without cloud connectivity.
- **The Golden Rule:** *"The LLM proposes, code decides."* The deterministic solver is the sole authority; the LLM generates plain-language explanations only ($\le 280$ characters). If the LLM contradicts the solver, the code overrides it.

---

## 🏛️ System Architecture

```
FIELD LAYER (Android, Offline)                                  HQ LAYER (Local Laptop, No Cloud)
┌────────────────────────────────────────┐                      ┌───────────────────────────────────────┐
│ Phone A (Volunteer at Shelter S2)      │                      │ Phone C (HQ Gateway Phone)            │
│  • Voice / Text input                  │                      │  • Nearby BLE Listener                │
│  • On-Device SLM (Gemma 2B)            │                      │  • Authenticate & Decrypt Payload     │
│  • Validation Gate & Fallback Chain    │                      └───────────────────┬───────────────────┘
│  • Libsodium Encrypt & Sign (Ed25519)  │                                          │ USB (adb reverse tcp:8000)
│  • SQLite Outbox Store                 │                      ┌───────────────────▼───────────────────┐
└───────────────────┬────────────────────┘                      │ Local Laptop (Python 3.11)            │
                    │ Nearby BLE (P2P_CLUSTER)                  │  • FastAPI Server (POST /report)      │
┌───────────────────▼────────────────────┐                      │  • SQLite State & msg_id Dedupe       │
│ Phone B (Transit Relay Node)           │  ◄── Epidemic ──►    │  • LangGraph Multi-Agent Pipeline:    │
│  • Summary-Vector Exchange             │      Sync            │     1. Triage Agent (Priority Scoring)│
│  • Deduplication & Buffer Eviction     │                      │     2. Inventory Agent (Shortage Check│
│  • TTL & Hop-Count Tracking (Max 8)    │                      │     3. Deterministic Solver (Decider) │
└───────────────────┬────────────────────┘                      │     4. Negotiator Agent (Ollama 3B)   │
                    └────────────────────────► Phone C          │     5. Dispatch Agent (Plan Packager) │
                                                                │  • Streamlit HQ Dashboard             │
                                                                └───────────────────┬───────────────────┘
                                                                                    │ Signed Dispatch Plan
                    ◄───────── Plan propagated back through mesh ───────────────────┘
```

---

## 📱 Hardware Roles in the 4-Device Testbed

| Device | Role | Responsibilities | Network State |
| :--- | :--- | :--- | :--- |
| **Phone A** | Volunteer (Shelter S2) | Runs offline Speech/Text, MediaPipe Gemma SLM, validation screen, encrypts and queues reports. | **Airplane Mode** (BT only) |
| **Phone B** | Transit Relay | Opportunistically syncs summary vectors and buffers packets between S2 and HQ. | **Airplane Mode** (BT only) |
| **Phone C** | HQ Gateway | Bridges packets from Nearby Connections over USB to the local laptop via ADB reverse. | **Airplane Mode** (BT only) + USB |
| **Laptop** | Local Field HQ | Runs FastAPI server, SQLite database, LangGraph multi-agent pipeline, and Streamlit UI. | **Zero Cloud** (Localhost only) |

---

## 📦 Closed Resource Enumeration

To prevent hallucinated allocations and enforce mathematical optimization, resource requests are restricted to a closed enum:

| Resource Type | Unit Nature | Allocation Policy |
| :--- | :--- | :--- |
| `TRUCK` | Indivisible Unit (`T1`, `T2`) | All-or-nothing (no fractional trucks) |
| `BOAT` | Indivisible Unit (`B1`, `B2`) | All-or-nothing rescue craft |
| `MEDICAL_KIT` | Divisible Packets | Rationed by triage score |
| `FOOD_PACK` | Divisible Rations | Rationed by population count |
| `WATER` | Divisible Liters | Rationed by population count |
| `BLANKET` | Divisible Units | Rationed by vulnerability score |
| `PERSONNEL` | Divisible Teams | Allocated by emergency urgency |

---

## 🗂️ Repository Structure

```
Sahayak-Mesh/
├── android/                        # Android Studio Project (Kotlin + Jetpack Compose)
│   ├── app/src/main/
│   │   ├── java/com/sp19/sahayakmesh/
│   │   │   ├── crypto/             # SecurityManager (Libsodium sealed-box & Ed25519)
│   │   │   ├── gateway/            # GatewayBridgeClient (USB HTTP bridge to laptop)
│   │   │   ├── mesh/               # Router (EpidemicRouter, Summary-Vector sync)
│   │   │   ├── service/            # MeshForegroundService (Background BLE scanner)
│   │   │   ├── slice/              # VerticalSliceScreen (VOLUNTEER / RELAY / GATEWAY)
│   │   │   │   └── ReportConfirmDialog.kt
│   │   │   ├── spike/llm/          # MediaPipeLlmRunner & ExtractionValidator
│   │   │   ├── store/              # OutboxStore (SQLite store-and-forward outbox)
│   │   │   └── voice/              # VoiceInputHelper (Offline Android SpeechRecognizer)
│   │   └── AndroidManifest.xml     # BLE, Nearby Connections, Foreground Service perms
│   └── app/src/test/               # JVM unit tests (Router, Validator, Packet serialization)
│
├── hq/                             # Laptop HQ Backend (Python 3.11)
│   ├── agents/                     # LangGraph Multi-Agent Team
│   │   ├── triage.py               # Priority scoring (Urgency > People > Wait > Proximity)
│   │   ├── inventory.py            # Real-time depot stock tracking & conflict detection
│   │   ├── negotiator.py           # Trade-off rationale synthesis via Ollama (<=280 chars)
│   │   ├── dispatch.py             # Cryptographic plan generation & signing
│   │   └── ollama_client.py        # Local LLM client with timeout & fallback guardrails
│   ├── api/                        # FastAPI REST API (POST /report, POST /allocate, etc.)
│   ├── crypto/                     # PyNaCl security implementation (X25519 & Ed25519)
│   ├── dashboard/                  # Streamlit real-time HQ monitoring dashboard
│   ├── db/                         # SQLite schema, migrations, and msg_id deduplication
│   ├── graph/                      # LangGraph StateGraph pipeline wiring
│   ├── models.py                   # Pydantic v2 schemas matching shared JSON contracts
│   └── solver/                     # Deterministic solver (The Absolute Authority)
│
├── shared/schemas/                 # Canonical JSON Schemas (Contract Source of Truth)
│   ├── report.schema.json          # Field emergency report contract
│   ├── packet.schema.json          # Wire transport packet (with signer_id & auth headers)
│   └── plan.schema.json            # Signed dispatch plan contract
│
├── eval/                           # Automated Verification & Evaluation Suite
│   ├── extraction/                 # E1: 100-case SLM extraction accuracy evaluation
│   ├── negotiation/                # E6: 20-case deterministic negotiation policy evaluation
│   └── security/                   # Tamper, replay, and unauthorized signer property tests
│
├── demo/                           # Standalone 1-Truck / 2-Shelters conflict demonstration
│   └── seed_demo.py
│
├── docs/                           # Architecture Specifications & RFCs
│   ├── bible.md                    # Core System Specification & Design Document
│   ├── decisions.md                # Architectural Decision Records (ADRs)
│   └── spikes.md                   # Nearby Connections & MediaPipe Spike Findings
│
├── tests/                          # Pytest Unit & Integration Test Suite (30 tests)
│   ├── test_api.py                 # FastAPI endpoints & duplicate rejection
│   ├── test_db.py                  # SQLite dedupe & allocation queries
│   ├── test_models.py              # Pydantic schema validation tests
│   ├── test_schemas.py             # JSON Schema contract validation tests
│   ├── test_solver.py              # Deterministic tie-breaker & policy tests
│   └── test_workflow.py            # LangGraph multi-agent pipeline tests
│
└── walkthrough.md                  # Comprehensive Step-by-Step Flow & Runbook
```

---

## ⚡ Quickstart Guide

### Prerequisites
- **Python:** 3.11+
- **Android Studio:** Ladybug / Jellyfish or newer with Android SDK 34+
- **Ollama:** Installed with a local SLM (`llama3.2:3b` or `qwen2.5:0.5b`)
- **ADB Platform Tools:** Installed and added to system `PATH`
- **Physical Hardware:** 3 Android phones (Android 10+, BLE support, Google Play Services) + 1 Laptop

---

### 1. Python HQ Setup (Laptop)

```powershell
# Clone the repository
git clone https://github.com/manasmohite/Sahayak-Mesh.git
cd Sahayak-Mesh

# Create and activate a virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# Install dependencies
pip install fastapi uvicorn pydantic langgraph streamlit pynacl cryptography httpx pytest jsonschema
```

---

### 2. Run Test Suite & Automated Evaluations

Verify the complete system with 30 automated tests:
```powershell
# Run all unit, integration, and security tests
python -m pytest tests/ eval/security/test_security.py
```

Run the empirical evaluation benchmarks:
```powershell
# E1: SLM Extraction Evaluation (100 scenarios)
python eval/extraction/run_extraction_eval.py

# E6: Negotiation Policy Evaluation (20 conflict scenarios)
python eval/negotiation/run_negotiation_eval.py
```

---

### 3. Launch Local HQ Server & Dashboard

```powershell
# Terminal 1: Start FastAPI REST Server
python -m uvicorn hq.api.server:app --host 0.0.0.0 --port 8000 --reload

# Terminal 2: Start Streamlit Dashboard
python -m streamlit run hq/dashboard/app.py
```
Open `http://localhost:8501` to access the live HQ Dashboard.

---

### 4. Connect Phone C (HQ Gateway)

1. Connect **Phone C** to the laptop with a USB cable.
2. Enable USB Debugging in Developer Options.
3. Establish the reverse USB tunnel:
   ```powershell
   adb reverse tcp:8000 tcp:8000
   ```
*(This allows Phone C to forward decrypted JSON packets directly to `http://127.0.0.1:8000/report` over USB without needing Wi-Fi).*

---

### 5. Build and Deploy Android App

1. Open the `android/` directory in Android Studio.
2. Build and install the APK on all three phones.
3. Open the app on each phone and select its hardware role:
   - **Phone A:** Select **Volunteer Mode** (Shelter S2).
   - **Phone B:** Select **Relay Mode** (Transit Node).
   - **Phone C:** Select **HQ Gateway Mode**.
4. Tap **"Start Mesh"** on all three devices.

---

## 🎬 The 1-Truck / 2-Shelters Demo

### The Scenario:
- **Depot Inventory:** Exactly **1 Rescue Truck (`T1`)** available at Field HQ.
- **Shelter 1 (S1):** Pre-filed a request for 1 Truck (`urgency=2`, `people=40`).
- **Shelter 2 (S2):** Suffers a sudden flash flood; files a request via mesh for 1 Truck (`urgency=4`, `people=120`).

### Execution:
1. Run the standalone demo simulator:
   ```powershell
   python demo/seed_demo.py
   ```
2. **Outcome:**
   - **Triage Agent:** Scores S2 higher due to severe flood urgency.
   - **Inventory Agent:** Detects demand (2 trucks) > stock (1 truck).
   - **Deterministic Solver:** Executes the strict policy order ($\text{Urgency} > \text{People} > \text{Wait Time} > \text{Proximity}$):
     - **Allocates:** Unit `T1` $\to$ **Shelter S2** (ETA: 16 mins).
     - **Defers:** **Shelter S1** (*"S2 prioritized due to higher urgency (urg 4 vs urg 2)"*).
   - **Negotiator Agent:** Synthesizes a $\le 280$ character rationale for transmission down the mesh.
   - **Dispatch Agent:** Generates and cryptographically signs the final `DispatchPlanModel`.

---

## 📊 Measured Benchmark Results

| Metric | Target | Measured Result | Status |
| :--- | :--- | :--- | :--- |
| **E1: Resource Type Accuracy** | $\ge 90\%$ | **90.0%** | ✅ Exceeded |
| **E1: Urgency Accuracy ($\pm 0$)** | $\ge 85\%$ | **95.0%** | ✅ Exceeded |
| **E1: Urgency Tolerance ($\pm 1$)** | $\ge 95\%$ | **100.0%** | ✅ Exceeded |
| **E1: JSON Schema Validity** | $100\%$ | **100.0%** | ✅ Passed |
| **E6: Solver Policy Agreement** | $100\%$ | **100.0%** | ✅ Passed |
| **E6: Explanation Length ($\le 280$ chars)** | $100\%$ | **100.0%** | ✅ Passed |
| **Security: Tamper Detection** | $100\%$ | **100.0%** | ✅ Passed |
| **Security: Unauthorized Signer Rejection**| $100\%$ | **100.0%** | ✅ Passed |
| **Unit & Property Test Pass Rate** | $100\%$ | **30 / 30 Passed** | ✅ Passed |

---

## 🔒 Security Architecture

1. **Confidentiality:** Payloads are sealed using Libsodium sealed boxes (`crypto_box_seal` / X25519) to the Field HQ public key. Relays along the mesh cannot read emergency reports.
2. **Integrity & Authenticity:** Ed25519 digital signatures cover the packet header and ciphertext.
3. **Allowlist Lookup ($O(1)$):** The packet header includes `signer_id` (the first 4 bytes / 8 hex characters of the SHA-256 hash of the sender's public key), enabling the HQ gateway to retrieve the volunteer's public key from the allowlist in $O(1)$ time.
4. **Replay & Loop Protection:** Store-and-forward networks experience physical delays and clock drift. Replay attacks and loops are prevented via `msg_id` deduplication (`seen_packets` SQLite table). `ttl_expiry` ($\approx 72\text{ hours}$) is reserved solely for relay memory hygiene.

---

## 👥 Academic & Team Details

- **Institution:** Department of Computer Science & Engineering, Dr. Vishwanath Karad MIT World Peace University (MIT-WPU), Pune, India.
- **Capstone Project Team SP-19:**
  - **Manas Mohite**
  - **Krisha Oswal**
  - **Aarika Shah**
  - **Gaurika Nawani**
- **Project Guide:** Prof. Sonali Potdar

---

## 📄 Documentation Links

- [System Walkthrough & Flow Guide](file:///d:/GitHub/Sahayak-Mesh/walkthrough.md) — Detailed step-by-step data lifecycle and test runbook.
- [System Design Doc (Bible)](file:///d:/GitHub/Sahayak-Mesh/docs/bible.md) — Architectural requirements, schemas, and viva questions.
- [Architectural Decision Records](file:///d:/GitHub/Sahayak-Mesh/docs/decisions.md) — Deduplication, signer ID, and wire protocol choices.
- [Risk Spike Documentation](file:///d:/GitHub/Sahayak-Mesh/docs/spikes.md) — Nearby Connections and MediaPipe LLM prototyping findings.
