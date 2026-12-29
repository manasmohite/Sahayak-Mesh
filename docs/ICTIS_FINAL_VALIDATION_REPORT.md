# PAAR — Final Causal Validation Report (ICTIS 2027)

- **Branch:** `ictis-final-validation` (branched from tag `paar-sim-v3` / `60a7ee4`; `paar-sim-v2` and `paar-sim-v3` preserved unmodified as historical artifacts)
- **Run ID:** `paar-ictis-final-causal-2026-12-29`
- **Target Venue:** ICTIS 2027, Track 01 — Communications (`https://ictisthailand.com/call-for-papers`)
- **Confirmed Conference Deadlines:** **Paper due 8 January 2027** | Notification 8 Feb 2027 | Camera-ready 15 Feb 2027 | Conference 7–9 April 2027 (Bangkok)
- **Internal Freeze / Upload:** 4 January 2027 / 7 January 2027
- **Provenance:** **Simulation-only** (synthetic discrete-event traces, cooperating trusted relays; NO physical phone RF/battery claims).

---

## 1. Key Literature & Venue Findings

- **Demmer & Fall (2009):** *"The design and implementation of a session layer for delay-tolerant networks"*, *Computer Communications* (Elsevier), Feb 2009. Covers DTN session-layer/bundle-protocol extensions for receiver-driven apps, multicast, and **purging obsolete/expired bundles** so limited storage is not wasted on stale data.
  - **Novelty implication:** Discarding obsolete bundles alone is **not** novel and must be cited directly to Demmer & Fall (2009). Frame PAAR's contribution as the *application-specific integration and empirical evaluation* of source-scoped `(origin_id, request_id, revision)` + `CANCEL` tombstones with bounded priority/deadline-aware binary spray replication.
- **Baselines framing:**
  - `PROPHET (simplified)`: RFC 6693 predictability parameters, single-HQ destination, exchanged table charged **8 B/entry**.
  - `MAXPROP (simplified)`: Local-only low-hop head-start + direct HQ meeting frequency (no global graph oracle!), exchanged table charged **8 B/entry**.
  - `LATEST_EDF_SPRAY`: Revision-aware Earliest-Deadline-First binary spray sharing PAAR's exact revision suppression, `CANCEL` tombstones, 10 B/entry high-water table, ACK sync, and token ledger.

---

## 2. All "Do Now" Fixes Completed

1. **P0-B — Causal contact-timing fix (`eval/routing/simulator.py`):**
   - Implemented **Option 1 (completion-based atomic exchange)**:
     - Event tie-break: `0 = DEMAND_GENERATED` → `1 = TRANSFER_COMPLETE` (at `end_ts`, before any start at same `t`) → `2 = CONTACT_START` (at `start_ts`).
     - Spray tokens reserved atomically in `in_flight_grants` at `CONTACT_START`; committed to receiver or returned on rejection at `TRANSFER_COMPLETE`.
     - HQ uses a distinct sink state (`hq_seen`, `hq_highwater`, `hq_delivered_at`, `hq_acked_global`) immune to relay eviction.
     - Overlapping probe `[50,100] / [70,80]` **cannot** deliver at `80`; verified across all relay policies.
     - `causality_violations == 0` and `tokens_conserved_ok == True` verified on **all 1,980 runs**.
2. **P0-C — Single codec & full metadata accounting:**
   - Single canonical 10-byte/entry codec (`SHA-256(origin_id:request_id)[:8] + uint16_be(revision)`) in Python (`eval/routing/hw_codec.py`) and Kotlin (`HighWaterCodec.kt`), verified byte-for-byte on 2-entry fixture.
   - `VerticalSliceManager.kt` sends/parses `hw_table_b64` strictly in `TRUSTED_COOPERATIVE_DEV` mode only.
   - Simulator charges framing (64 B) + held IDs (16 B/ID) + ACK sync IDs (16 B/ID) + HW table (10 B/entry, revision-aware policies only) + routing table (8 B/entry, simplified PRoPHET/MaxProp only).
3. **P1-A — Added `LATEST_EDF_SPRAY`** (toughest test of PAAR's utility formula!).
4. **P1-B — Added `cancel_timely_delivery` & `inapplicable_critical_rate`** secondary correctness metrics.
5. **P1-D — Fixed malformed non-numeric `hop_count` HTTP 500 bug** in `hq/api/server.py` (now returns HTTP 422; regression test `tests/test_api_hop_count.py`).
6. **P0-D — Fresh-seed confirmation run (`3000–3019`, disjoint from historical `2000–2019`):**
   - **Per-method dev tuning** (`L ∈ {2,4,8,16,32}` on dev seeds `9001–9005`): all 5 spray methods peaked cleanly at **`L = 8`** (`PRIORITY_ONLY` tuned to weights `(0.7, 0.2, 0.1)`; `PAAR` tuned to `(0.5, 0.3, 0.2)`).
   - **1,980 confirmation runs** (9 policies × 11 scenarios × 20 fresh seeds `3000–3019`).
   - Holm-Bonferroni correction computed both **per-metric (11 tests)** and **joint primary family (22 tests)**!

---

## 3. Headline Fresh-Seed Causal Results (`3000–3019`, 20 Paired Seeds, `L=8`)

| Scenario | Policy | Critical Deadline | Current Avail. | Cancel Timely | Inappl. Critical | Stale vs. Origin | Total Bytes |
| --- | --- | :---: | :---: | :---: | :---: | :---: | :---: |
| `reference` (20% rev) | `BINARY_SPRAY_WAIT` | 0.198 | 0.703 | 0.213 | 0.155 | 18.6% | 232,795 |
| `reference` | `EPIDEMIC` | 0.165 | 0.634 | 0.196 | 0.169 | 19.7% | 285,257 |
| `reference` | `PROPHET (simp.)` | 0.122 | 0.556 | 0.152 | 0.167 | 19.6% | **180,120** |
| `reference` | `MAXPROP (simp.)` | 0.196 | 0.681 | 0.230 | 0.160 | 19.7% | 296,789 |
| `reference` | `PRIORITY_ONLY` | 0.237 | 0.715 | 0.272 | 0.156 | 16.5% | 232,647 |
| `reference` | `REVISION_ONLY` | 0.209 | **0.753** | 0.252 | **0.041** | **4.3%** | 223,629 |
| `reference` | `LATEST_EDF_SPRAY` | **0.241** | 0.751 | **0.272** | 0.053 | 4.4% | 223,788 |
| `reference` | **`PAAR`** | **0.241** | 0.740 | **0.272** | 0.053 | 4.6% | 223,352 |
| `rev_40` (40% rev) | `BINARY_SPRAY_WAIT` | 0.149 | 0.594 | 0.156 | 0.258 | 31.1% | 254,227 |
| `rev_40` | `LATEST_EDF_SPRAY` | 0.193 | **0.681** | **0.250** | 0.075 | 8.5% | 231,162 |
| `rev_40` | **`PAAR`** | **0.200** | 0.678 | **0.250** | **0.071** | **8.4%** | 231,489 |
| `density_dense` | `BINARY_SPRAY_WAIT` | 0.625 | 0.944 | 0.412 | 0.178 | 16.9% | 391,099 |
| `density_dense` | `PRIORITY_ONLY` | **0.696** | 0.958 | **0.637** | 0.174 | 15.3% | 393,477 |
| `density_dense` | `LATEST_EDF_SPRAY` | 0.647 | 0.964 | 0.608 | 0.074 | 4.5% | 386,215 |
| `density_dense` | **`PAAR`** | 0.652 | **0.966** | **0.637** | **0.071** | 4.8% | 386,800 |
| `stress_combined` | `BINARY_SPRAY_WAIT` | 0.036 | 0.186 | 0.008 | 0.378 | 33.6% | 244,164 |
| `stress_combined` | `LATEST_EDF_SPRAY` | **0.044** | 0.224 | **0.030** | 0.122 | **6.3%** | **217,572** |
| `stress_combined` | **`PAAR`** | **0.044** | **0.228** | **0.030** | **0.122** | 6.3% | 218,261 |

### Holm-Bonferroni Summary (`PAAR − BINARY_SPRAY_WAIT`, all 11 scenarios)
- **Holm-11 per metric:**
  - Critical deadline delivery: **8/11** significant (`p_holm < 0.05`; not `density_sparse`, `density_dense`, `stress_combined`).
  - Current-version availability: **10/11** significant (every scenario except `rev_00`, `p_holm = 0.391`).
  - True stale-revision forward rate: **10/10** scenarios with revisions (`p_holm = 0.0011`; `rev_00` = `0.0`).
- **Joint Holm-22 (both primary metrics together):**
  - Critical deadline delivery: **7/11** significant (`rev_00` becomes `p_holm22 = 0.054`).
  - Current-version availability: **8/11** significant (`nodes_10` and `density_dense` become `p_holm22 = 0.068`).
- **Byte cost:** Do **not** claim general byte savings — on `rev_00`, `PAAR` transmits **+10,345 B more** (`CI [+9,098, +11,693]`) because of the 10 B/entry HW table overhead. `PROPHET (simp.)` sends fewer raw bytes across scenarios at substantially lower freshness (`0.556` vs `0.740` on `reference`).

### Crucial Finding: `PAAR` vs `LATEST_EDF_SPRAY`
`LATEST_EDF_SPRAY` is an **extremely strong competitor** that closely matches PAAR:
- On `reference`, `dCrit = 0.000 [0.0, 0.0]`, and **EDF slightly beats PAAR on availability** (`dAvail = −0.011 [−0.024, −0.001]`).
- On `nodes_10` and `buffer_large`, EDF also edges PAAR on availability (`−0.016 [−0.030, −0.004]`, `−0.010 [−0.020, −0.001]`).
- On larger networks (`nodes_50`, `nodes_100`), PAAR edges EDF on critical deadline delivery (`+0.012 [0.003, 0.022]`, `+0.014 [0.007, 0.023]`).
- **Implication for the manuscript:** Do **not** claim the weighted utility formula `0.5P + 0.3C + 0.2A` is uniquely superior to EDF. The meaningful, defensible gain comes from **combining revision-aware state/CANCEL suppression with deadline- or urgency-aware bounded binary spray** — dramatically cutting obsolete forwarding (`4×–5×`) and inapplicable critical deliveries (`15–38% → 5–12%`) while improving timely cancellations (`+6 to +23 pp` in moderate/dense/high-rev regimes).

---

## 4. Verification & Artifact Checksums

- **Python `.venv` tests:** **49 passed, 0 failed** (`0.81s`), including:
  - Overlapping contact `[50,100]/[70,80]` causality probe
  - `LATEST_EDF_SPRAY` vs `PAAR` ranking + `cancel_timely_delivery`
  - Malformed non-numeric `hop_count` HTTP 422 regression (`tests/test_api_hop_count.py`)
  - Kotlin↔Python `HighWaterCodec` and `RoutingParityTest` parity
- **SHA-256 hashes:** recorded in `eval/verification/final_sha256.txt`.
- **Skipped/deferred per scope:** Interactive simulation lab (skipped); second mobility model & 3-phone physical trials (only if time remains before 4 Jan freeze; otherwise submit explicitly as **simulation-only**).
- **Disclosure reminder:** Disclose companion ICNVIP paper and AI-assisted writing/code per Springer policy.
