# Sahayak Mesh — PAAR Foundation & Implementation Report

- **Repository:** `https://github.com/manasmohite/Sahayak-Mesh`
- **Local Checkout:** `/Users/kriii/.gemini/antigravity/scratch/Sahayak-Mesh`
- **Frozen Baseline Tag:** `research-base` → `ccec366beb211b468cb255412e8e4f0d038aaa74` (27 Nov 2026)
- **Active Branch:** `research/paar` (local only; nothing pushed upstream)
- **Report Date:** 29 December 2026
- **Scope:** Shared Foundation (**S0, S1, S2**), Paper 1 **PAAR** (**P1–P4**, ICTIS Track 01), full Python & Kotlin test verification, Android Compose UI polish, and Android SDK 34 + Gradle 8.5 build setup.

> **Superseded by [`docs/METADATA_ACCOUNTING_REPORT.md`](METADATA_ACCOUNTING_REPORT.md):** The CSV numbers below predate full ACK-sync + 10-byte/entry high-water table accounting and independent per-method `L ∈ {2,4,8,16,32}` tuning on branch `metadata-accounting`. Use `docs/METADATA_ACCOUNTING_REPORT.md` and current CSVs in `eval/processed/` for the paper.

> **Updated Audit Note (Post-Hostile Review):** See [`docs/PAAR_HOSTILE_REVIEW_RESPONSE.md`](PAAR_HOSTILE_REVIEW_RESPONSE.md) for the **fixed stale-traffic metric** (the earlier combined `dup_or_stale_forward_rate` conflated post-HQ-ACK forwards with obsolete revisions!), **PRoPHET & MaxProp** baselines (1,760 paired runs), **`L=2/4/8/16` + utility-weight dev tuning**, **Holm-Bonferroni corrected primary tables** (`eval/processed/primary_holm_comparisons.csv`), **Kotlin↔Python forwarding-decision parity test** (`RoutingParityTest.kt` + `tests/test_routing_parity.py`), and explicit **cooperating-node threat model / removed overclaims / Springer AI-disclosure checklist**.
> - All simulation outputs in `eval/raw/` and `eval/processed/` are **synthetic discrete-event simulator results only**. Never present simulation outputs as physical Android trial data.
> - Paper 1 (**PAAR**) uses scripted confirmed demand updates independent of on-device SLM extraction and HQ allocation.
> - Until verified libsodium/Ed25519+X25519 interop runs on physical Android devices, scope PAAR security claims to **cooperative trusted nodes** (canonical v2 signing and Python verification are implemented and unit-tested).

---

## 1. Executive Summary

| Phase | Goal | Status | Key Verification |
| --- | --- | :---: | --- |
| **S0** | Freeze baseline, record environment & audit | Done | Tag `research-base`, `eval/manifests/baseline_manifest.json`, `docs/baseline_audit.md`; baseline runnable tests 21/21 passed |
| **S1** | Versioned v2 contracts & golden fixtures (v1 untouched) | Done | 4 Draft-07 JSON schemas, Pydantic v2 models, Kotlin `PacketV2Model.kt`, `shared/fixtures/v2_golden.json`; 7/7 schema tests passed |
| **S2** | Canonical signing, DB v2 atomic high-water, separated ingress | Done | Byte-exact Kotlin↔Python canonical encoding verified; `ingest_v2_report_atomic`; `/v2/report` vs `/fixture/v2/report`; `eval/security/test_security.py` 4/4 passed |
| **P1** | Routing policy interface, configurable topology, stable IDs | Done | `RoutingPolicy.kt`, `TopologyConfig`, refactored `VerticalSliceManager.kt`, fixed `VerticalSliceScreen.kt` package & duplicate card, `Router.kt` accounting split |
| **P2** | Version-aware `OutboxStore` DB v2 & non-destructive migration | Done | `OutboxStoreCore.kt` (pure JVM) + `OutboxStore.kt` (SQLite v2 migration, injectable clock, strict capacity eviction, tombstone protection) |
| **P3** | Priority utility & conserved binary spray tokens | Done | `PaarRouter.kt` (6 policies, `U = 0.5P + 0.3C + 0.2A`, `floor(n/2)`/`ceil(n/2)` atomic reserve + same-peer retry); 17/17 Kotlin + interop checks passed |
| **P4** | Controlled DTN simulator, evaluation & 3 figures | Done | Dev tuning (`L=8`, 5 seeds) + held-out paired benchmark (20 seeds × 11 scenarios × 6 policies = **1,320 runs**), 95% trace-level bootstrap CIs, 3 figures |
| **UI** | Material 3 Android UI polish & compiler fixes | Done | Bottom `NavigationBar`, live header pill, role/policy/security card, updated Hop HUD, terminal logs, 2×2 Edge AI KPI grid |
| **Build** | Full Python venv + Android SDK 34 & Gradle 8.5 wrapper | **Done** | Python `.venv` **44/44 passed**; Android SDK 34 + Gradle 8.5 wrapper generated; `:app:testDebugUnitTest` **16/16 passed**; `:app:assembleDebug` built **`app-debug.apk` (26 MB)** |

---

## 2. Source Audit Findings & Fixes Applied

In addition to confirming the initial snapshot audit findings, three extra blockers were discovered and resolved:

| File | Finding | Fix Applied |
| --- | --- | --- |
| `android/.../store/OutboxStore.kt` | **Compiler blocker:** implemented `IOutboxStore` without `override` keywords; DB v1 used `CONFLICT_REPLACE`, evicted before insert, dropped tables on upgrade | Split pure JVM interfaces/in-memory store into `OutboxStoreCore.kt`; upgraded `OutboxStore.kt` to DB v2 with non-destructive `onUpgrade`, injectable clock, `override` modifiers, atomic transactions, strict capacity enforcement, and tombstone protection |
| `android/.../slice/VerticalSliceScreen.kt` | **Compiler blockers:** missing `package com.sp19.sahayakmesh.slice`; **duplicate `OutboxItemCard` definition**; hardcoded `LLM_JSON` label | Added package declaration, removed duplicate composable, switched demo intake label to honest `MANUAL`, redesigned layout with policy/security badges |
| `android/.../MainActivity.kt` | **Compiler blocker:** missing `sp` and `Color` imports | Added imports, upgraded Material 3 theme, added live status pill and bottom `NavigationBar` |
| `hq/crypto/security.py` | **Runtime bug (`NameError`):** `verify_dispatch_plan` returned lowercase `false` | Fixed to `return False`; added canonical length-delimited v2 signing (`build_canonical_v2_signed_bytes`), `verify_and_decrypt_v2_packet`, and graceful optional `PyNaCl` import |
| `android/.../crypto/SecurityManager.kt` | Mock Base64 + SHA-256 digest used as fake signature; `verifyDispatchPlan` only checked non-blank | Replaced with fail-closed `AUTHENTICATED_E2E` (`CryptoBackend` interface) + explicit `TRUSTED_COOPERATIVE_DEV` opt-in + byte-exact `buildCanonicalV2SignedBytes` |
| `hq/api/server.py` | Plaintext/Base64 decode, `mark_packet_seen` called before validation/verification, `HQSecurityManager` not wired | Wired `HQSecurityManager`, validated body before dedupe (prevents seen-table poisoning), separated authenticated `POST /v2/report` from isolated synthetic `POST /fixture/v2/report` |
| `android/.../spike/llm/MediaPipeLlmRunner.kt` | **Compiler blocker (baseline):** `setMaxTopK(40)` unresolved in `tasks-genai:0.10.14` | Changed to `setTopK(40)` |
| `android/.../spike/nearby/NearbySpikeManager.kt` | **Compiler blocker (baseline):** `peer` referenced outside loop in log message | Changed to log `${peers.size} peer(s): ${peers.joinToString(", ")}` |
| `android/.../slice/VerticalSliceManager.kt` | **Compiler blocker (Kotlin JVM clash):** `var routingMode` setter collided with `fun setRoutingMode(...)` | Changed to `initialRoutingMode` constructor param + `var routingMode ... private set` |
| `android/app/build.gradle.kts` | **Unit test blocker:** Android stub `org.json.JSONObject` throws `not mocked` on JVM | Added `testImplementation("org.json:json:20231013")` |
| `android/gradlew`, `gradlew.bat`, `gradle-wrapper.jar` | **Missing wrapper:** only `gradle-wrapper.properties` existed in snapshot | Generated official Gradle 8.5 wrapper; installed SDK 34 (`platform-tools`, `platforms;android-34`, `build-tools;34.0.0`) at `/Users/kriii/Library/Android/sdk` and wrote `android/local.properties` |
| `android/.../mesh/Router.kt` | Incremented `relayed_peers_count` during selection before transfer confirmation | Separated `selectPacketsToSend` from `markPacketSent`; preserved `EpidemicRouter` as `LEGACY` v1 diagnostic baseline |
| `android/.../slice/VerticalSliceManager.kt` | Hardcoded `PHONE_A/B/C` adjacency, bypass send path, empty `onPayloadTransferUpdate`, unqueued gateway failures, non-hex `plan_...` wire ID | Added configurable `TopologyConfig`, unified `RoutingPolicy` send pipeline, stable persisted `localNodeId`, `onPayloadTransferUpdate` status handling, app-level ACK handling, gateway retry queue, and valid hex wire IDs |

---

## 3. Protocol v2 Contracts (S1)

All v1 schemas (`packet.schema.json`, `report.schema.json`, `plan.schema.json`) remain untouched for baseline regression.

New v2 artifacts:
- `shared/schemas/packet_v2.schema.json` — `protocol_ver: 2` (distinct from semantic `revision`), 128-bit random hex `msg_id` and `request_id`, collision-resistant hex `origin_id` (16–64 chars), `kind` (`UPSERT` | `CANCEL`), `origin_ts`, `expires_at`, operator-confirmed `urgency` (1–5), `body`, `sig`. **Mutable transport fields (`hop_count`, spray tokens) are excluded from the signed envelope.**
- `shared/schemas/report_v2.schema.json` — Draft-07 `if/then/else` enforcing `qty == 0` iff `kind == CANCEL` and `qty >= 1` for `UPSERT`; canonical resource units (`UNIT`, `KIT`, `PACK`, `LITRE`, `BLANKET`, `PERSON`); `as_of_ts`.
- `shared/schemas/transfer_record.schema.json` — separate mutable peer-to-peer handoff metadata (`transfer_id`, `msg_id`, `from_node_id`, `to_node_id`, `hop_count`, `tokens_allocated`, `ack_status`, `ts`).
- `shared/schemas/plan_v2.schema.json` — 128-bit hex `plan_id`, quantity-aware allocations (`request_id`, `origin_id`, `revision`, `unit`, `qty`, `unit_id`, `stock_batch`, `to`, `eta_min`) and per-request deferrals (`deferred_qty`, `reason`).
- `shared/fixtures/v2_golden.json` — shared golden test vectors including `canonical_v2_header_expected_hex`, verified byte-for-byte in **both** Python and Kotlin.

Canonical v2 signature encoding (`<utf8_byte_len>:<utf8_value>;`):
```
magic, protocol_ver, msg_id, request_id, origin_id, pkt_type,
revision, kind, origin_ts, expires_at, urgency, body
```

---

## 4. PAAR Routing Architecture (P1–P3)

Implemented in both Kotlin (`android/.../mesh/PaarRouter.kt`) and the Python discrete-event simulator (`eval/routing/policies.py`, `eval/routing/simulator.py`):

- **Policies evaluated under identical TTL, hop limit, buffer cap, contact byte budget, and ACK cost:**
  - `DIRECT` (no multi-hop relay)
  - `EPIDEMIC` (controlled v2 baseline)
  - `BINARY_SPRAY_WAIT` (token-bounded FIFO)
  - `PRIORITY_ONLY` (priority utility + token budget, no relay revision suppression)
  - `REVISION_ONLY` (ablation: revision suppression + token budget, FIFO ranking)
  - `PAAR` (priority utility + authenticated revision suppression + conserved binary spray tokens)
- **Utility function** (exact match across Kotlin & Python):
  $$U = 0.5\,P + 0.3\,C + 0.2\,A$$
  where $P = (\text{urgency} - 1)/4$, $C = 1$ for revision $> 1$ or `CANCEL` else $0$, and $A = \mathrm{clamp}((\text{now} - \text{origin\_ts})/(\text{expires\_at} - \text{origin\_ts}), 0, 1)$. Expired messages are excluded. Stable tie-break: `U` desc, `origin_ts` asc, `msg_id` asc.
- **Conserved binary spray tokens:** Direct destination (`HQ_GATEWAY`) sends regardless of token count and consumes zero relay tokens. Relays forward only when $n > 1$, atomically reserving $\lfloor n/2 \rfloor$ for the peer and retaining $\lceil n/2 \rceil$ locally before transmission. Unconfirmed transfers retry **only to the same peer with the same `transfer_id`** — never minting extra tokens on disconnect/timeout.
- **Security gate before suppression:** Malformed/unverified newer headers cannot suppress valid older reports or poison `seen`. Peer summary vectors alone never authorize local deletion.

---

## 5. Controlled Simulation Evaluation (P4 — Synthetic Only)

### Setup
- **Dev tuning (5 separate dev seeds `9001–9005`):**
  - `L=2`: critical deadline `0.2092`, current-version availability `0.4550`, bytes/current report `4,123.4`
  - `L=4`: critical deadline `0.2544`, current-version availability `0.6150`, bytes/current report `5,744.6`
  - **`L=8` (selected):** critical deadline **`0.2814`**, current-version availability **`0.6900`**, bytes/current report `8,248.1`
- **Held-out paired benchmark:** 20 independent seeds (`2000–2019`) × 11 scenarios × 6 policies = **1,320 runs**.
- **Token conservation:** `tokens_conserved_ok == True` across all 1,320 runs.
- **Intervals:** 95% trace-level bootstrap CIs (2,000 resamples) over paired per-seed differences (`eval/processed/paired_comparisons.csv`).

### Key Held-Out Results (Means across 20 paired seeds)

| Scenario | Policy | Critical Deadline | Current-Version Avail. | Routine Deadline | Dup/Stale Fwd Rate | Bytes / Current Report |
| --- | --- | :---: | :---: | :---: | :---: | :---: |
| `reference` (n=25, 20% rev) | `DIRECT` | 0.029 | 0.100 | 0.089 | 0.000 | 1,219 *(2 zero-curr)* |
| `reference` (n=25, 20% rev) | `EPIDEMIC` | 0.177 | 0.668 | 0.613 | 0.267 | 10,205 |
| `reference` (n=25, 20% rev) | `BINARY_SPRAY_WAIT` | 0.194 | 0.700 | 0.639 | 0.112 | 7,920 |
| `reference` (n=25, 20% rev) | `PRIORITY_ONLY` | 0.279 | 0.715 | 0.523 | 0.189 | 7,851 |
| `reference` (n=25, 20% rev) | `REVISION_ONLY` | 0.217 | 0.750 | 0.588 | 0.112 | 6,670 |
| `reference` (n=25, 20% rev) | **`PAAR`** | **0.279** | **0.751** | 0.548 | 0.117 | **6,613** |
| `rev_40` (n=25, 40% rev) | `EPIDEMIC` | 0.154 | 0.626 | 0.581 | 0.259 | 12,002 |
| `rev_40` (n=25, 40% rev) | `BINARY_SPRAY_WAIT` | 0.173 | 0.659 | 0.607 | 0.114 | 9,902 |
| `rev_40` (n=25, 40% rev) | `PRIORITY_ONLY` | 0.252 | 0.693 | 0.454 | 0.220 | 9,441 |
| `rev_40` (n=25, 40% rev) | `REVISION_ONLY` | 0.216 | 0.776 | 0.538 | 0.113 | 6,922 |
| `rev_40` (n=25, 40% rev) | **`PAAR`** | **0.263** | **0.778** | 0.495 | 0.111 | **6,902** |
| `stress_combined` (n=50, sparse, buf=10, 40% rev) | `EPIDEMIC` | 0.032 | 0.183 | 0.136 | 0.158 | 25,465 |
| `stress_combined` | `BINARY_SPRAY_WAIT` | 0.032 | 0.191 | 0.148 | 0.060 | 21,225 |
| `stress_combined` | `PRIORITY_ONLY` | 0.047 | 0.207 | 0.114 | 0.184 | 20,046 |
| `stress_combined` | **`PAAR`** | **0.052** | **0.244** | 0.123 | 0.055 | **14,279** |

### Selected Paired Differences (`PAAR - Baseline`, 95% Trace-Level Bootstrap CI)

- **`reference`:**
  - vs `EPIDEMIC`: critical `+0.102 [+0.066, +0.136]`, availability `+0.084 [+0.053, +0.119]`, total bytes `−70,718 [−78,395, −63,412]`
  - vs `PRIORITY_ONLY`: availability `+0.036 [+0.023, +0.051]`, total bytes `−22,970 [−27,509, −18,700]`
  - vs `REVISION_ONLY`: critical `+0.061 [+0.034, +0.091]`
- **`rev_40`:**
  - vs `EPIDEMIC`: critical `+0.108 [+0.071, +0.149]`, availability **`+0.151 [+0.124, +0.176]`**, total bytes `−78,375 [−86,541, −70,335]`
  - vs `PRIORITY_ONLY`: availability `+0.085 [+0.066, +0.103]`, total bytes `−43,120 [−48,659, −37,832]`
- **Honest trade-offs & sanity checks:**
  - On `rev_00` (0% revisions), `PAAR == PRIORITY_ONLY` identically (`diff = 0.0`).
  - Priority scheduling trades routine deadline delivery on `reference` (`0.548` vs `0.613` `EPIDEMIC`) for critical updates and freshness.
  - On `density_dense`, `BINARY_SPRAY_WAIT` slightly leads `PAAR` on critical deadline delivery (`0.679` vs `0.647`, diff CI `[−0.053, −0.009]`).
  - `DIRECT` shows low bytes/current report solely because it fails to deliver 90–99% of requests (`zero_current_count = 16` in `density_sparse`).

### Generated Outputs & Figures
- `eval/manifests/paar_eval_manifest.json`
- `eval/processed/dev_tuning_L.csv`
- `eval/raw/routing_runs.csv` & `eval/raw/routing_events.jsonl`
- `eval/processed/routing_summary.csv`
- `eval/processed/paired_comparisons.csv`
- `eval/raw/physical_trials_template.csv` (empty recording sheet for real 3-phone trials)
- `eval/processed/paar_figures/fig1_freshness_vs_revisions.png`
- `eval/processed/paar_figures/fig2_critical_deadline_vs_disruption.png`
- `eval/processed/paar_figures/fig3_bytes_vs_load.png`

---

## 6. Verification Results

### Python Test Suite (`.venv`, Python 3.11.10, `pynacl`, `langgraph`, `pytest`)
**44 passed, 0 failed (`1.87s`)**
- `tests/test_api.py` (4)
- `tests/test_db.py` (4)
- `tests/test_models.py` (6)
- `tests/test_routing_sim.py` (3)
- `tests/test_schemas.py` (7)
- `tests/test_schemas_v2.py` (7)
- `tests/test_security_v2_canonical.py` (3)
- `tests/test_solver.py` (4)
- `tests/test_workflow.py` (2)
- `eval/security/test_security.py` (4 — incl. v2 Ed25519/X25519 header-mismatch & tamper checks)

### Pure-JVM Kotlin Tests (`kotlinc` + JBR)
**17 passed, 0 failed**
- `PacketModelTest` (2)
- `EpidemicRouterTest` (6)
- `ExtractionValidatorTest` (3)
- `PaarRouterTest` (5 — v2-before-v1, duplicate v2, CANCEL tombstone, origin isolation, unverified-header non-suppression, 4-node token conservation + disconnect/same-peer retry, utility ranking, expiry, topology)
- `KotlinPythonCanonicalInterop#matchesGoldenHex` (1 — exact byte-for-byte cross-language canonical encoding match)

### Android Compose APK Build & Official Gradle 8.5 Unit Tests — **PASSED**
- **Android SDK installed:** `/Users/kriii/Library/Android/sdk` (`platform-tools/adb`, `platforms;android-34`, `build-tools;34.0.0`)
- **Gradle wrapper generated:** `android/gradlew`, `android/gradlew.bat`, `android/gradle/wrapper/gradle-wrapper.jar` (Gradle 8.5)
- **Local SDK config:** `android/local.properties` (`sdk.dir=/Users/kriii/Library/Android/sdk`, gitignored)
- **`:app:assembleDebug`:** **BUILD SUCCESSFUL** → `android/app/build/outputs/apk/debug/app-debug.apk` (**26 MB**)
- **`:app:testDebugUnitTest`:** **BUILD SUCCESSFUL — 16 passed, 0 failed** (`EpidemicRouterTest`, `ExtractionValidatorTest`, `PaarRouterTest`, `PacketModelTest`)
- Note: Non-blocking deprecation warnings only (`Icons.Default.SendAndArchive`, `ArrowForward`, `Send` → `AutoMirrored` variants; unused `peerCount` / `lastRawOutput` params).

---

## 7. Android UI Polish Summary

- **`MainActivity.kt`:** Refined Material 3 palette (`#005B4F` deep teal primary, `#F3F6F5` neutral surface, crisp outline borders), top bar live status pill (`IDLE` / `N LIVE`), bottom `NavigationBar` (**Mesh Hub**, **Radio Lab**, **Edge AI**).
- **`VerticalSliceScreen.kt`:** Role & routing policy card showing stable `localNodeId`, honest security badge (`E2E AUTH` vs `TRUSTED DEV`), policy chips (`PAAR`, `Epidemic`, `Spray`, `Priority`, `Rev-Only`, `Direct`), upgraded Hop Pipeline HUD with live radio highlight, clean intake card (`MANUAL` review confirmation), empty outbox state, single clean `OutboxItemCard` with color-coded status pills, and monospace terminal log panel with event count header.
- **`NearbySpikeScreen.kt` & `LlmBenchmarkScreen.kt`:** Matching dark terminal log panel on Radio Lab, and a clean 2×2 KPI metric card grid on Edge AI.

---

## 8. Reproduction Commands

```bash
# Python full test suite (using project venv)
.venv/bin/python -m pytest tests eval/security/test_security.py -v

# Re-run PAAR simulator dev tuning + held-out benchmark (1,320 runs)
.venv/bin/python -m eval.routing.run_routing_eval

# Regenerate the 3 ICTIS figures
.venv/bin/python -m eval.routing.generate_figures

# Android build & unit tests (from android/)
cd android && ./gradlew :app:testDebugUnitTest :app:assembleDebug
```

---

## 9. Paper 1 (ICTIS) Go / No-Go Checklist

- [x] Versioned v2 wire/report/transfer/plan schemas + golden fixtures frozen
- [x] Byte-exact canonical v2 signing verified across Kotlin & Python
- [x] Pure-JVM unit tests for revision high-water, CANCEL tombstones, origin isolation, token conservation & retry
- [x] Controlled DTN simulator with 5 baselines/ablations, separate dev tuning (`L=8`), 20 paired held-out seeds, trace-level bootstrap CIs, and 3 figures
- [x] Full Python suite (including `langgraph` workflow, FastAPI, `PyNaCl` v1/v2 security) verified
- [x] Android APK build (`app-debug.apk`, 26 MB) & Gradle 8.5 unit tests (**16/16 passed**) verified
- [ ] Physical 3-phone + laptop trials (`eval/raw/physical_trials_template.csv`)
- [ ] On-device libsodium (Ed25519 + X25519 sealed-box) integration & physical interop test (otherwise explicitly scope paper security claims to **cooperative trusted nodes**)
- [ ] Prior-art comparison section & dual-manuscript disclosure to ICTIS & ICNVIP organizers
