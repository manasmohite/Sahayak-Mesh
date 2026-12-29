# S0 Baseline Audit & Environment Report

- **Frozen tag:** `research-base` -> `ccec366beb211b468cb255412e8e4f0d038aaa74`
- **Active branch:** `research/paar` (local only; no upstream pushes)
- **Manifest:** `eval/manifests/baseline_manifest.json`

## Reproduced Baseline Test Status (2026-12-29)

- **Python 3.11.10**
  - Runnable unit tests: **21 passed, 0 failed** (`tests/test_db.py`, `tests/test_models.py`, `tests/test_schemas.py`, `tests/test_solver.py`).
  - Blocked test modules:
    - `tests/test_api.py` (`ModuleNotFoundError: No module named 'langgraph'`)
    - `tests/test_workflow.py` (`ModuleNotFoundError: No module named 'langgraph'`)
    - `eval/security/test_security.py` (`ModuleNotFoundError: No module named 'nacl'`)
- **Android toolchain**
  - Android Studio (`/Applications/Android Studio.app`) and JDK 21 (`/Library/Java/JavaVirtualMachines/jdk-21.jdk`) are installed on host.
  - `gradle` CLI, `gradlew`, `gradlew.bat`, and `gradle-wrapper.jar` are **absent** from the repository snapshot (only `android/gradle/wrapper/gradle-wrapper.properties` targeting Gradle 8.5 is present).
  - Android JVM unit tests and APK build cannot execute in this headless sandbox until the official wrapper or Gradle 8.5 + Android SDK 34 are available.

## Confirmed Source Audit Findings (plus 2 additional blockers found on inspection)

1. `A/store/OutboxStore.kt` — **Additional compiler blocker:** implements `IOutboxStore` without `override` modifiers on interface methods.
2. `A/slice/VerticalSliceScreen.kt` — Confirmed missing `package com.sp19.sahayakmesh.slice` declaration.
3. `hq/crypto/security.py:94` — **Additional runtime bug:** `verify_dispatch_plan` returns lowercase `false` (`NameError`).
4. `A/mesh/Router.kt` — `EpidemicRouter` increments `relayed_peers_count` during selection before transfer confirmation and lacks revision awareness / transfer policy abstraction.
5. `A/store/OutboxStore.kt` — DB v1 marks seen before insert, uses `CONFLICT_REPLACE`, evicts before insert (`count > max`), drops tables on upgrade.
6. `A/slice/VerticalSliceManager.kt` — Hardcoded `PHONE_A/B/C` topology, auto-accepts connections, immediate send bypasses router, empty `onPayloadTransferUpdate`, gateway failures not queued for retry, dispatch plan `msg_id` uses `plan_...` (non-hex).
7. `A/crypto/SecurityManager.kt` — Mock Base64 + SHA-256 instead of Ed25519/X25519; `verifyDispatchPlan` only checks non-blank strings.
8. `hq/api/server.py` — Decodes plaintext/Base64, marks `seen_packets` before body validation/verification, does not wire `HQSecurityManager`.
9. `eval/extraction/results.json` — Existing baseline (`90%` resource, `95%` exact urgency, `100%` schema validity) is a rule-based synthetic benchmark, **not** SLM evidence.
10. `eval/negotiation/results.json` — Existing baseline (`100%` agreement on 20 scenarios, `<=280` chars) checks first winner and template length only.

## Scope & Disclosure Note

- **Paper 1 (PAAR, ICTIS Track 01):** Scripted confirmed demand updates only; independent of SLM extraction and HQ allocation.
- Without verified libsodium/PyNaCl on-device interop runs on physical phones, PAAR cryptographic claims must be scoped to **cooperative trusted nodes** while preserving the canonical v2 signing interface and Python test harness.
- **Never present simulation outputs as physical trial data.**
