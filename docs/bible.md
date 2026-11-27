# SAHAYAK MESH — THE BIBLE

> Single source of truth for building the project. If it's not here, it's not decided. If this file and your memory disagree, this file wins. Update it via PR, not vibes.

**Project:** Sahayak Mesh — An Edge-AI and P2P Mesh Framework for Off-Grid Disaster Resource Orchestration
**Team SP-19:** Krisha Oswal, Aarika Shah, Manas Mohite, Gaurika Nawani | **Guide:** Prof. Sonali Potdar
**Status:** Pre-implementation (Level 2 synopsis approved)

---

## 0. TL;DR

Two layers, one pipeline:

1. **Field layer (offline):** volunteer phone → on-device SLM turns voice/text into a tiny structured report → SQLite outbox → encrypted epidemic relay phone-to-phone → reaches Field HQ.
2. **HQ layer (local):** Triage → Inventory → Negotiator → Dispatch agents rank, allocate, resolve conflicts, explain the trade-off in plain language → signed plan flows back down the mesh.

**The one thing that must work:** the 3-minute offline demo — file a report, watch it hop phone → phone → HQ, watch agents resolve a 2-shelter / 1-truck conflict, watch the plan come back. Everything in this doc serves that, then the evaluation story around it.

---

## 1. Goals, Non-Goals, Scope

### 1.1 Goals (must ship)

| ID | Goal | Maps to synopsis objective |
|----|------|---------------------------|
| G1 | Android app: voice/text → validated structured report, fully on-device, zero network calls | Obj. 1 |
| G2 | Store-and-forward epidemic routing over Nearby Connections between ≥3 physical devices + HQ gateway | Obj. 2 |
| G3 | HQ multi-agent system (Triage, Inventory, Negotiator, Dispatch) running on local Ollama | Obj. 3 |
| G4 | E2E encryption + signatures on every packet; replay/dup protection | Obj. 4 |
| G5 | Reverse path: dispatch plan delivered to field devices through the mesh | Obj. 2/3 |
| G6 | Live, fully offline demo of a pre-seeded 2-shelter / 1-truck conflict | Obj. 4 |
| G7 | Quantitative evaluation (extraction accuracy, routing sim, negotiation quality, crypto tests) | Obj. 4 |

### 1.2 Non-Goals (explicitly out — do not build, do not "just quickly add")

- iOS app (Nearby Connections is Android-first; iOS interop is a rabbit hole)
- Production-grade routing (PRoPHET / Spray-and-Wait are *simulated and discussed*, not shipped on devices)
- Blockchain audit trail (future work)
- Multi-language / dialect voice support (English only for demo; Hindi is a stretch goal)
- Medical advice or triage-of-patients AI (we rank *resource urgency*, not clinical care)
- A dashboard as the "main feature" (HQ UI is a thin viewer, not the product)
- Cloud anything. No API keys, no hosted LLMs, no Firebase
- Real government/NGO deployment (pilot is future work)
- Basic RAG chatbots

### 1.3 Scope tiers

- **MVP (must be demo-ready):** G1–G6, 3 phones + 1 HQ gateway, fixed resource types, English, pre-provisioned keys.
- **Target (thesis-strength):** G7 in full, routing simulator with 50+ nodes, Negotiator fairness evaluation, hop-by-hop live visualization on HQ dashboard.
- **Stretch (only if MVP + Target are done):** Spray-and-Wait toggle on device, Hindi input, ack/receipt packets to volunteers, battery-drain measurement.

### 1.4 Fixed assumptions (change only via decision log)

- Android 12+ (API 31+), Google Play Services present on all devices
- Resource types are a **closed enum**: `TRUCK`, `MEDICAL_KIT`, `FOOD_PACK`, `WATER`, `BLANKET`, `BOAT`, `PERSONNEL`
- Demo world: 2–3 shelters, 1 HQ, ≤1 hop depth of 3 (phone A → phone B → HQ gateway)
- Message timescale: minutes-to-hours (per Cao & Radenkovic and the Palu study — we are *not* an early-warning system; say this out loud in the viva)

---

## 2. System Architecture

```
FIELD LAYER (Android, offline)                         HQ LAYER (local, no cloud)
┌────────────────────────────┐                        ┌─────────────────────────────────┐
│ Volunteer Phone A          │                        │ HQ Gateway (Android tablet/phone)│
│  Voice/Text ─► SLM ─► JSON │                        │  Nearby listener ─► decrypt/verify│
│  Validate ─► Sign+Encrypt  │                        └───────────────┬─────────────────┘
│  SQLite Outbox             │                                        │ USB / local socket
└─────────────┬──────────────┘                        ┌───────────────▼─────────────────┐
              │ Nearby Connections (BLE-discovered)   │ HQ Laptop (Python)               │
┌─────────────▼──────────────┐                        │  Ingest API ─► SQLite state      │
│ Volunteer Phone B (relay)  │ ◄── epidemic sync ──►  │  LangGraph: Triage ─► Inventory  │
│  Summary-vector exchange   │                        │        ─► Negotiator ─► Dispatch │
│  Buffer / TTL / dedupe     │                        │  Ollama (local LLM)              │
└─────────────┬──────────────┘                        │  React dashboard (thin)          │
              └───────────► HQ Gateway                └───────────────┬─────────────────┘
                                                                      │ signed plan
              ◄────────────── plan propagated back through mesh ◄─────┘
```

### 2.1 The HQ-gateway decision (IMPORTANT — read this)

The synopsis says "Field HQ laptop/tablet Bluetooth listener." **Google Nearby Connections is an Android/Play-Services API — a laptop cannot be a Nearby peer.** Options:

| Option | Pros | Cons |
|---|---|---|
| **A. Android HQ Gateway app** (same codebase, "HQ mode") bridging to the laptop over USB (`adb reverse`) or a local socket | Reuses mesh code, reliable, Nearby-native | One extra device; bridge to build |
| B. Python `bleak`/BlueZ custom GATT peripheral on laptop | Laptop is the true endpoint | Custom protocol, OS-dependent flakiness, weeks of yak-shaving |

**Decision: Option A.** The gateway is a phone/tablet in HQ mode; the laptop receives decrypted, verified payloads over USB-tether / `adb reverse` localhost. Frame this in reports as "HQ base station = gateway radio + local compute." The Python side never touches Bluetooth.

### 2.2 "Fully offline" wording — be precise

Nearby Connections uses BLE for discovery/advertising but may *upgrade* to Bluetooth Classic or Wi-Fi (Direct/hotspot) for bandwidth. Set `ConnectionOptions` to low-power / disable bandwidth upgrade so transport stays BLE/BT. In every document, claim **"zero infrastructure: no internet, no cellular, no access point"** rather than "no Wi-Fi radio ever." That's defensible; the other claim isn't.

---

## 3. Data Contracts (freeze these in Phase 0 — everything depends on them)

Lives in `/shared/schemas/`. JSON Schema is the source of truth; Kotlin and Python types are generated or hand-mirrored with a contract test.

### 3.1 Report payload (what the SLM emits)

```json
{
  "v": 1,
  "id": "a3f9c21b",
  "ts": 1767225600,
  "sh": "S2",
  "res": "TRUCK",
  "qty": 1,
  "urg": 4,
  "ppl": 120,
  "loc": [18.5204, 73.8567],
  "note": "road flooded, elderly stranded"
}
```

| Field | Type | Rule |
|---|---|---|
| `v` | int | schema version, =1 |
| `id` | 4–8 byte hex | random, generated **by the app, not the LLM** |
| `ts` | int | unix seconds, set by the app, not the LLM |
| `sh` | string | shelter/site ID from onboarding list (app-injected if volunteer is bound to a shelter) |
| `res` | enum | one of the closed resource types |
| `qty` | int 1–999 | LLM-extracted |
| `urg` | int 1–5 | LLM-extracted; 5 = life-threatening |
| `ppl` | int 0–9999 | people affected, LLM-extracted, nullable |
| `loc` | [lat,lon] | from device GPS if available (GPS works offline), else null |
| `note` | string ≤ 40 chars | LLM-extracted; truncated |

**Rule: the LLM only fills `res, qty, urg, ppl, note`.** IDs, timestamps, location, and shelter come from the app. Never let a 2B model generate anything you need to be correct.

### 3.2 Wire packet (what gets relayed)

| Layer | Contents | Size |
|---|---|---|
| Header (plaintext, unauthenticated) | `magic, ver, msg_id, type, hop_count, ttl_expiry` | ~16 B |
| Body | sealed-box(CBOR(payload)) | payload + 48 B |
| Signature | Ed25519 over (header-immutable-fields ‖ ciphertext) | 64 B |

- **Report = "~150 bytes" is the *payload* target.** Measure CBOR/compact-JSON size and report honestly: payload ~100–150 B, full encrypted+signed packet ~230–280 B. Still tiny; say both numbers in the report.
- `type` ∈ `REPORT`, `DISPATCH_PLAN`, `ACK` (stretch).
- `hop_count` and TTL are mutable relay metadata, deliberately excluded from the signature.

### 3.3 Dispatch plan (HQ → field)

```json
{
  "v": 1, "plan_id": "p001", "ts": 1767225700,
  "allocations": [
    {"res": "TRUCK", "unit": "T1", "to": "S2", "eta_min": 25}
  ],
  "deferred": [{"sh": "S1", "res": "TRUCK", "reason": "..."}],
  "explanation": "Plain-language trade-off (≤ 280 chars)",
  "source_report_ids": ["a3f9c21b", "77d0e5a1"]
}
```
Signed by HQ Ed25519 key. Encrypted to registered shelter-coordinator device keys (MVP: signed + encrypted per shelter).

### 3.4 HQ state tables (SQLite)

`reports(id, ts, shelter, res, qty, urg, ppl, loc, note, hops, received_at, status)` ·
`inventory(unit_id, res, qty_total, qty_available, location, status)` ·
`shelters(id, name, loc, priority_weight, capacity)` ·
`allocations(plan_id, unit_id, shelter, res, qty, ts)` ·
`plans(plan_id, ts, explanation, raw_json, delivered_to)` ·
`negotiation_log(plan_id, step, agent, content, ts)` ← this doubles as the audit trail and evaluation dataset.

---

## 4. Component Specs

### 4.1 Field App — On-device AI (owner: Krisha)
### 4.2 Field App — Storage & Outbox (owner: Gaurika)
### 4.3 Mesh Transport (owner: Manas)
### 4.4 Security (owner: Manas; Krisha reviews)
### 4.5 HQ Gateway → Laptop bridge (owner: Manas + Gaurika)
### 4.6 HQ Multi-Agent Layer (owner: Aarika)
### 4.7 HQ Dashboard (owner: Gaurika)
### 4.8 Routing Simulator (owner: Gaurika + Manas)

---

## 5. Requirements & Rules
- Golden Rule: The LLM proposes, the code decides.
- Zero infrastructure: no internet, no cellular, no access point.
