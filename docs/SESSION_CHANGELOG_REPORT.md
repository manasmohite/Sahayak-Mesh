# Sahayak Mesh — Complete Session Summary & Status Report

> **Superseded Numbers Notice:** This snapshot documents `paar-sim-v2`. Full ACK-sync ID + 10-byte/entry high-water table accounting, Android `HighWaterCodec` send/receive wiring, independent per-method `L ∈ {2,4,8,16,32}` dev tuning, and updated Holm counts are in **[`docs/METADATA_ACCOUNTING_REPORT.md`](METADATA_ACCOUNTING_REPORT.md)** on branch `metadata-accounting`.

- **Repository:** `https://github.com/manasmohite/Sahayak-Mesh`
- **Local Workspace:** `/Users/kriii/.gemini/antigravity/scratch/Sahayak-Mesh`
- **Frozen Baseline Tag (local):** `research-base` → `ccec366beb211b468cb255412e8e4f0d038aaa74`
- **Current Pushed Branch:** `research/paar` → `f90cf9c`
- **Current Pushed Release Tag:** `paar-sim-v2` → `https://github.com/manasmohite/Sahayak-Mesh/releases/tag/paar-sim-v2`
- **Date:** 29 December 2026

> **Scope Reminder:** Everything in this report covers the **shared foundation (S0–S2)** and **Paper 1 — PAAR (ICTIS Track 01)**. Simulation outputs are **synthetic discrete-event results assuming cooperating trusted nodes** (not physical phone trials and not end-to-end malicious-relay security). Paper 2 (**CASE + CGMO — ICNVIP**) remains to be implemented next.

---

## 1. Timeline of Everything Completed

| Stage | What Happened | Key Output / Commit |
| --- | --- | --- |
| **1. Locate & Clone** | Located collaborator repo `manasmohite/Sahayak-Mesh` on GitHub and cloned it locally | `/Users/kriii/.gemini/antigravity/scratch/Sahayak-Mesh` |
| **2. S0 — Freeze & Audit** | Tagged `research-base`, branched `research/paar`, recorded environment manifest & baseline audit, reproduced runnable tests (`21/21` passed; 3 modules blocked by missing `langgraph`/`PyNaCl`) | `eval/manifests/baseline_manifest.json`, `docs/baseline_audit.md` |
| **3. S1 — Protocol v2 Contracts** | Kept v1 untouched; added Draft-07 v2 schemas (`packet_v2`, `report_v2`, `transfer_record`, `plan_v2`), Pydantic v2 models, Kotlin `PacketV2Model.kt`, and golden fixtures | `shared/schemas/*_v2.schema.json`, `shared/fixtures/v2_golden.json`, `tests/test_schemas_v2.py` |
| **4. S2 — Canonical Crypto & Ingress** | Fixed `return false` bug in `hq/crypto/security.py`; added byte-exact length-delimited canonical v2 signing; added DB v2 atomic high-water & `CANCEL` tombstones; separated authenticated `/v2/report` from synthetic `/fixture/v2/report`; replaced SHA-256 mock signature in `SecurityManager.kt` with fail-closed `AUTHENTICATED_E2E` + explicit `TRUSTED_COOPERATIVE_DEV` | `hq/crypto/security.py`, `hq/api/server.py`, `hq/db/database.py`, `SecurityManager.kt`, `tests/test_security_v2_canonical.py` |
| **5. P1–P3 — PAAR Android Routing** | Added `RoutingPolicy.kt`, `TopologyConfig`, `PaarRouter.kt` (`U = 0.5P + 0.3C + 0.2A`, conserved `floor(n/2)`/`ceil(n/2)` binary spray tokens, same-peer retry lock), non-destructive `OutboxStore.kt` DB v2 + pure-JVM `OutboxStoreCore.kt`, refactored `VerticalSliceManager.kt`, and unit tests | `PaarRouter.kt`, `OutboxStoreCore.kt`, `OutboxStore.kt`, `PaarRouterTest.kt` |
| **6. P4 — Initial Simulator** | Built deterministic DTN simulator (`eval/routing/`), ran dev tuning (`L=8`) and 1,320 paired runs (6 policies × 11 scenarios × 20 seeds), generated 3 figures | Commit `e8f9ea9` (pushed to `origin/research/paar`) |
| **7. Full Python + Android Toolchain & UI Polish** | Created `.venv` with `pynacl` & `langgraph` (`44/44` Python tests passed); installed Android SDK 34 + generated official Gradle 8.5 wrapper; fixed 7 baseline/compiler/test blockers; polished Material 3 Compose UI (`MainActivity.kt`, `VerticalSliceScreen.kt`, `NearbySpikeScreen.kt`, `LlmBenchmarkScreen.kt`); built `app-debug.apk` (26 MB) & passed `16/16` Gradle JUnit tests | Included in `e8f9ea9`; detailed in `docs/PAAR_IMPLEMENTATION_REPORT.md` |
| **8. Hostile Review & Root-Cause Fix** | Diagnosed and fixed the conflated `dup_or_stale_forward_rate` metric bug; added `PROPHET` and `MAXPROP` baselines; expanded dev tuning (`L={2,4,8,16}` + 4 utility-weight sets → still selected `L=8, 0.5/0.3/0.2`); re-ran **1,760 paired held-out runs**; added Holm-Bonferroni correction across all 11 scenarios; added `--aggregate-only` regeneration; added cross-language Kotlin↔Python forwarding parity test (`RoutingParityTest.kt` + `test_routing_parity.py`); regenerated 2-panel figures; documented exact denominators, related work, honest losses, threat model, and Springer AI-disclosure checklist | Commit `f90cf9c`, tag `paar-sim-v2`, `docs/PAAR_HOSTILE_REVIEW_RESPONSE.md` |
| **9. Push, Tag & Clean-Clone Verification** | Pushed `research/paar` and tag `paar-sim-v2` to GitHub; cloned `paar-sim-v2` freshly into `/tmp/sahayak_repro`, re-ran all **1,760 runs**, confirmed **5/5 CSVs byte-identical**, deleted temp clone | Verified clean-clone reproducible |

---

## 2. All Bugs Found & Fixed Along the Way

### Android / Kotlin / Build
1. `OutboxStore.kt` — missing `override` keywords on `IOutboxStore` methods; DB v1 dropped tables on upgrade and used `CONFLICT_REPLACE`.
2. `VerticalSliceScreen.kt` — missing `package com.sp19.sahayakmesh.slice` declaration; **duplicate `OutboxItemCard` definition**; hardcoded `LLM_JSON` label on demo button.
3. `MainActivity.kt` — missing `sp` and `Color` imports.
4. `MediaPipeLlmRunner.kt` — `setMaxTopK(40)` unresolved in `tasks-genai:0.10.14` (fixed to `setTopK(40)`).
5. `NearbySpikeManager.kt` — `peer` referenced outside loop in log message.
6. `VerticalSliceManager.kt` — JVM setter clash between `var routingMode` and `fun setRoutingMode(...)` (fixed with `initialRoutingMode` + `private set`).
7. `android/app/build.gradle.kts` — missing `testImplementation("org.json:json:20231013")` caused Android stub `not mocked` errors on JVM tests.
8. `android/gradlew`, `gradlew.bat`, `gradle-wrapper.jar` — missing from repo snapshot; generated with Gradle 8.5 against Android SDK 34.

### Python / Security / Simulator
9. `hq/crypto/security.py` — lowercase `return false` (`NameError`) in `verify_dispatch_plan`.
10. `hq/api/server.py` — called `mark_packet_seen` before validating packet body (seen-table poisoning risk) and did not wire `HQSecurityManager`.
11. **`eval/routing/simulator.py` (Hostile Review P0)** — `dup_or_stale_forward_rate` summed `duplicate_msg_forwards` (always `0`), `stale_recv_hw_forwards`, and **`post_hq_ack_forwards`**, masking PAAR's actual stale-revision reduction because earlier critical deliveries created more in-flight post-ACK copies. Fixed by separating all 5 metrics cleanly.

---

## 3. Headline Results (Tag `paar-sim-v2` — Simulation Only, 20 Paired Seeds, `L=8`)

| Scenario | Policy | Critical Deadline | Current-Version Avail. | Routine Deadline | True Stale vs. Origin | Stale vs. Recv HW (`count`) | Total Bytes | Bytes / Current Report |
| --- | --- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `reference` (20% rev) | `EPIDEMIC` | 0.177 | 0.668 | 0.613 | 19.3% | 0.00 | 263,798 | 10,205 |
| `reference` (20% rev) | `MAXPROP` | 0.226 | 0.719 | 0.678 | 19.1% | 0.10 | 271,013 | 9,663 |
| `reference` (20% rev) | `PROPHET` | 0.119 | 0.621 | 0.564 | 18.2% | 0.00 | **143,341** | **6,055** |
| `reference` (20% rev) | `BINARY_SPRAY_WAIT` | 0.194 | 0.700 | 0.639 | 18.3% | 1.35 | 214,555 | 7,920 |
| `reference` (20% rev) | `PRIORITY_ONLY` | **0.279** | 0.715 | 0.523 | 17.6% | 23.60 | 216,051 | 7,851 |
| `reference` (20% rev) | **`PAAR`** | **0.279** | **0.751** | 0.548 | **3.8%** | **0.00** | 193,080 | 6,613 |
| `rev_40` (40% rev) | `BINARY_SPRAY_WAIT` | 0.173 | 0.659 | 0.607 | 32.4% | 1.25 | 248,397 | 9,902 |
| `rev_40` (40% rev) | `PRIORITY_ONLY` | 0.252 | 0.693 | 0.454 | 29.7% | 42.35 | 254,103 | 9,441 |
| `rev_40` (40% rev) | **`PAAR`** | **0.263** | **0.778** | 0.495 | **7.4%** | **0.00** | 210,983 | 6,902 |
| `stress_combined` | `BINARY_SPRAY_WAIT` | 0.032 | 0.191 | 0.148 | 33.0% | 0.25 | 252,017 | 21,225 |
| `stress_combined` | `PRIORITY_ONLY` | 0.047 | 0.207 | 0.114 | 28.4% | 45.95 | 254,491 | 20,046 |
| `stress_combined` | **`PAAR`** | **0.052** | **0.244** | 0.123 | **6.7%** | **0.00** | 221,517 | **14,279** |

**Holm-Bonferroni corrected primary comparisons (`PAAR` vs `BINARY_SPRAY_WAIT`, all 11 scenarios):**
- **True stale-revision rate:** Holm-significant (`p_holm = 0.0011`) in **10/10** scenarios with revisions (`rev_00`: `0.0`, `p_holm = 1.0`).
- **Current-version availability:** Holm-significant (`p_holm < 0.05`) in **8/11** scenarios (not `density_sparse`, `density_dense`, `rev_00`).
- **Critical deadline delivery:** Holm-significant in **7/11** scenarios (not `nodes_50`, `density_sparse`, `density_dense`, `rev_00`). On `density_dense`, `BINARY_SPRAY_WAIT` leads `PAAR` (`0.679` vs `0.647`, CI `[−0.053, −0.009]`, `p_holm = 0.055`).
- **Honest trade-off:** `PROPHET` transmits fewer raw bytes than `PAAR` (`143.3 KiB` vs `193.1 KiB` on `reference`) at the cost of substantially lower freshness (`0.621` vs `0.751`). Priority scheduling lowers routine deadline delivery relative to FIFO baselines.

---

## 4. Verification Matrix

| Check | Result |
| --- | --- |
| Python `.venv` suite (`tests/` + `eval/security/test_security.py`) | **45 passed, 0 failed** (`0.74s`) |
| Android Gradle `:app:testDebugUnitTest` (incl. `RoutingParityTest.kt`) | **17 passed, 0 failed** (16 core + 1 parity) |
| Android Gradle `:app:assembleDebug` | **BUILD SUCCESSFUL** → `app-debug.apk` (**26 MB**) |
| Kotlin ↔ Python canonical v2 encoding interop | **Byte-for-byte match** (`v2_golden.json`) |
| Kotlin ↔ Python forwarding-decision parity | **Identical** ordered sends, token splits, suppressions, HQ-ACK stop-sending (`routing_parity_trace.json`) |
| Fresh GitHub clone rerun (`git clone --branch paar-sim-v2`) | **5/5 CSVs byte-identical** (`routing_runs.csv`, `dev_tuning_L.csv`, `routing_summary.csv`, `paired_comparisons.csv`, `primary_holm_comparisons.csv`) |

---

## 5. Remaining Work Before Submissions

### Paper 1 — PAAR (ICTIS Track 01, freeze 4 Jan / upload 7 Jan / due 8 Jan)
- [ ] Run **physical 3-phone + laptop trials** (fill `eval/raw/physical_trials_template.csv`) — if not logged by **4 January**, submit explicitly as **simulation-only**.
- [ ] On-device **libsodium/Ed25519+X25519** integration & interop test — otherwise state **cooperating trusted nodes** explicitly (do not claim "authenticated/secure").
- [ ] Finalize exact BibTeX citations for the two priority-DTN prior-art papers alongside Epidemic, Binary Spray-and-Wait, PRoPHET, and MaxProp.
- [ ] Disclose companion ICNVIP manuscript and any AI-assisted drafting/code per Springer policy.

### Paper 2 — CASE + CGMO (ICNVIP Special Session 16, due 15 Jan)
- [ ] Fix `hq/solver/solver.py` quantity-aware allocation (currently pops 1 unit per report regardless of `qty`).
- [ ] Fix `hq/db/database.py` atomic idempotent stock reservation, per-request statuses, and rollback (prevent double-save creating duplicate ledger rows).
- [ ] Replace `ExtractionValidator.kt` silent defaults (`qty=1, urg=3`) with evidence-based checks + abstention + real manual confirmation.
- [ ] Make `MediaPipeLlmRunner.kt` fail closed when weights are absent and measure real device latency/PSS memory (no simulated output or estimated tokens).
- [ ] Build adversarial explanation tests & independent evaluation suite (no routing metrics in Paper 2).
