# PAAR — Final Metadata-Accounted Evaluation & Hostile-Review Report

- **Branch:** `metadata-accounting` (branched from tag `paar-sim-v2` / `f90cf9c`)
- **Run ID:** `paar-sim-v3-metadata-accounted-2026-12-29`
- **Provenance:** Synthetic discrete-event simulation only, assuming **cooperating trusted nodes** (not physical phone trials; not malicious-relay security).

---

## 1. What Was Fixed on `metadata-accounting`

1. **Full Metadata Byte Accounting (Simulator):**
   - Previously, `sv_cost` only charged `summary_base_bytes (64B) + held_msg_ids (16B each)`.
   - Now every contact exchange explicitly charges for:
     - Base framing (`64 B`)
     - Active held `msg_id` entries (`16 B` each)
     - **Synced HQ-delivered ACK IDs (`16 B` each, logged as `ack_sync_bytes`)**
     - **Compact 10-byte/entry high-water table (`10 B` each, logged as `hw_table_bytes`, revision-aware policies only)**
2. **Android Wire Encoding Bug Fixed (`VerticalSliceManager.kt` + `HighWaterCodec.kt`):**
   - Previously, `SUMMARY_VECTOR_V2` omitted the high-water table completely.
   - Added canonical 10-byte/entry `HighWaterCodec` (`SHA-256("<origin_id_lower>:<request_id_lower>")[:8] + uint16_be(revision)`, sorted canonically) matching Python `eval/routing/hw_codec.py` **byte-for-byte**.
   - Wired `hw_table_b64` into both send and receive paths in `VerticalSliceManager.kt`, **strictly gated to `SecurityMode.TRUSTED_COOPERATIVE_DEV`** so unverified peer claims are never trusted in `AUTHENTICATED_E2E` mode and never authorize local state deletion.
3. **Closed Both Tuning Fairness Issues:**
   - Expanded spray budget grid to **`L ∈ {2, 4, 8, 16, 32}`** (eliminating any upper-boundary ceiling).
   - Tuned **`L` independently for every spray method** on separate dev seeds `9001–9005` (`eval/processed/dev_tuning_per_method.csv`). Every method peaked cleanly at **`L = 8`** (interior peak!):
     - `BINARY_SPRAY_WAIT`: `L=8` (`dev_score = 0.3497` vs `L=4: 0.3376`, `L=16: 0.3469`, `L=32: 0.3419`)
     - `PRIORITY_ONLY`: `L=8`, `w=(0.5, 0.3, 0.2)` (`0.4395`)
     - `REVISION_ONLY`: `L=8` (`0.4097`)
     - `PAAR`: `L=8`, `w=(0.5, 0.3, 0.2)` (`0.4545` vs `L=16: 0.4507`, `L=32: 0.4482`)
   - Added a **matched-`L` sensitivity table** (`eval/processed/matched_L_sensitivity.csv`) at fixed `L ∈ {8, 16, 32}` on `reference` and `rev_40`.

---

## 2. Metadata-Accounted Results (All Numbers Directly from `eval/processed/`)

### Key Scenarios (20 Paired Held-Out Seeds, Per-Method Dev-Tuned `L=8`)

| Scenario | Policy | Critical Deadline | Current-Version Avail. | Routine Deadline | True Stale vs. Origin | Total Bytes | ACK Sync Bytes | HW Table Bytes |
| --- | --- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `reference` (20% rev) | `BINARY_SPRAY_WAIT` | 0.169 | 0.649 | 0.608 | 18.3% | 243,596 | 34,704 | 0 |
| `reference` (20% rev) | `EPIDEMIC` | 0.164 | 0.624 | 0.575 | 19.8% | 284,267 | 34,749 | 0 |
| `reference` (20% rev) | `MAXPROP` | 0.207 | 0.664 | 0.623 | 19.1% | 290,822 | 36,192 | 0 |
| `reference` (20% rev) | `PROPHET` | 0.111 | 0.591 | 0.526 | 18.0% | **168,432** | 27,397 | 0 |
| `reference` (20% rev) | `PRIORITY_ONLY` | 0.270 | 0.670 | 0.478 | 17.1% | 242,991 | 32,147 | 0 |
| `reference` (20% rev) | `REVISION_ONLY` | 0.183 | 0.681 | 0.534 | 3.8% | 235,187 | 31,958 | 14,305 |
| `reference` (20% rev) | **`PAAR`** | **0.274** | **0.685** | 0.475 | **3.8%** | 235,502 | 32,109 | 14,363 |
| `rev_00` (0% rev) | `BINARY_SPRAY_WAIT` | 0.248 | 0.758 | 0.707 | 0.0% | **218,797** | 33,730 | 0 |
| `rev_00` (0% rev) | **`PAAR`** | **0.297** | 0.748 | 0.636 | 0.0% | **230,110** | 33,396 | **14,531** |
| `rev_40` (40% rev) | `BINARY_SPRAY_WAIT` | 0.144 | 0.585 | 0.537 | 32.3% | 276,877 | 39,939 | 0 |
| `rev_40` (40% rev) | `PRIORITY_ONLY` | 0.249 | 0.640 | 0.405 | 29.4% | 278,368 | 34,624 | 0 |
| `rev_40` (40% rev) | `REVISION_ONLY` | 0.181 | 0.693 | 0.481 | 7.5% | **254,416** | 35,064 | 15,546 |
| `rev_40` (40% rev) | **`PAAR`** | **0.250** | **0.694** | 0.423 | **7.2%** | 254,629 | 35,055 | 15,559 |
| `density_dense` | `BINARY_SPRAY_WAIT` | 0.625 | 0.934 | 0.938 | 17.0% | 395,248 | 136,163 | 0 |
| `density_dense` | **`PAAR`** | **0.645** | **0.955** | 0.828 | **4.1%** | 394,620 | 125,921 | 33,116 |
| `nodes_100` | `BINARY_SPRAY_WAIT` | 0.186 | 0.613 | 0.549 | 18.6% | 903,702 | 327,376 | 0 |
| `nodes_100` | **`PAAR`** | **0.261** | **0.625** | 0.430 | **4.0%** | 858,880 | 288,708 | 48,421 |
| `stress_combined` | `BINARY_SPRAY_WAIT` | 0.031 | 0.178 | 0.137 | 33.3% | 258,378 | 9,860 | 0 |
| `stress_combined` | **`PAAR`** | **0.050** | **0.227** | 0.116 | **6.5%** | 234,878 | 8,552 | 9,347 |

### Holm-Bonferroni Summary (`PAAR − BINARY_SPRAY_WAIT`, all 11 scenarios)
- **Critical deadline delivery:** Holm-significant (`p_holm < 0.05`) in **9/11** scenarios (not `density_sparse`, `density_dense`).
- **Current-version availability:** Holm-significant (`p_holm < 0.05`) in **4/11** scenarios (`nodes_10`, `density_dense`, `rev_40`, `stress_combined`; **not** `reference`, `nodes_50`, `nodes_100`, `density_sparse`, `buffer_small`, `buffer_large`, `rev_00`).
- **True stale-revision forward rate:** Holm-significant (`p_holm = 0.0011`) in **10/10** scenarios with revisions (`rev_00`: `0.0`, `p_holm = 1.0`).
- **Total bytes — no general savings claim:**
  - On `rev_00` (0% revisions), `PAAR` uses **+11,312 B MORE** (`CI [+9,425, +13,208]`) because the 10B/entry high-water table (`14,531 B`) buys zero suppression.
  - On `density_dense`, total bytes are indistinguishable (`−628 B`, `CI [−5,877, +4,853]`).
  - Only under moderate-to-high revision churn (`rev_40`: `−22,248 B`, `stress_combined`: `−23,501 B`) does stale-revision suppression outweigh the high-water table overhead.
  - `PROPHET` uses fewer raw bytes than `PAAR` across all load levels at substantially lower availability (`0.591` vs `0.685` on `reference`).

### Honest Component Attribution (Frame PAAR Properly!)
- **Priority ranking drives critical deadline delivery:** on `reference`, `PRIORITY_ONLY` achieves `0.270` vs `PAAR`'s `0.274` (and `REVISION_ONLY` gets only `0.183`).
- **Revision suppression drives freshness & stale-forward reduction:** on `reference`, `REVISION_ONLY` achieves `0.681` availability and `3.8%` stale rate vs `PAAR`'s `0.685` and `3.8%` (while `PRIORITY_ONLY` stays at `17.1%` stale).
- **PAAR's contribution is combining both mechanisms simultaneously** (retaining priority's critical deadline gain and revision suppression's stale-traffic elimination without losing either), with explicit cooperating-node assumptions.

---

## 3. Verification Status (Local Mac, 29 Dec 2026)

| Check | Result |
| --- | --- |
| Python `.venv` tests (`tests/` + `eval/security/test_security.py`) | **47 passed, 0 failed** (`0.73s`) |
| `HighWaterCodec` Python ↔ Kotlin golden 2-entry fixture | **Byte-for-byte match** (`20 B`, `98f3ed087b5f57c6012ce8fdd3d63324c9d70002`) |
| Android Gradle `:app:testDebugUnitTest` | **BUILD SUCCESSFUL** (incl. `HighWaterCodecTest`, `RoutingParityTest`, `PaarRouterTest`) |
| Android Gradle `:app:assembleDebug` | **BUILD SUCCESSFUL** (`app-debug.apk`) |
| `--aggregate-only` CSV regeneration | **Byte-identical (3/3 CSVs)** |

*(Older pre-metadata-accounting numbers in `docs/PAAR_IMPLEMENTATION_REPORT.md` and `docs/SESSION_CHANGELOG_REPORT.md` are superseded by this report and the current CSVs under `eval/processed/`.)*
