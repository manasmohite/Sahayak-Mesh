# PAAR — Hostile-Review Response, Related Work & Threat Model

> **Superseded Numbers Notice:** After full ACK-sync ID + 10-byte/entry high-water table byte accounting and independent per-method `L ∈ {2,4,8,16,32}` dev tuning on branch `metadata-accounting`, see **[`docs/METADATA_ACCOUNTING_REPORT.md`](METADATA_ACCOUNTING_REPORT.md)** for the authoritative updated numbers (Holm counts, byte breakdown, and Android `HighWaterCodec` wiring).

This document addresses every point raised in the pre-submission hostile review of Paper 1 (**PAAR**, ICTIS Track 01, internal upload 7 January, freeze target 4 January).

## 1. Root Cause of the Stale-Traffic Bug (Resolved)

The earlier report showed `dup_or_stale_forward_rate` of `11.2%` (`BINARY_SPRAY_WAIT`), `11.2%` (`REVISION_ONLY`), and `11.7%` (`PAAR`). **That metric was buggy/conflated:**
- It summed `duplicate_msg_forwards` (always `0` under summary-vector dedupe) + `stale_recv_hw_forwards` + **`post_hq_ack_forwards`** (packets forwarded in transit *after* HQ already received that same `msg_id`, before the ACK propagated back to the sender).
- Because `PAAR` delivers critical messages earlier, more of its remaining in-flight relay copies fired during that post-HQ-ACK window — masking the massive drop in actual obsolete revisions.

**Fixed disaggregated metrics** (all now recorded in `eval/raw/routing_runs.csv` and `eval/processed/routing_summary.csv`):

| Metric | Exact Numerator | Exact Denominator | Undefined Case |
| --- | --- | --- | --- |
| `current_version_availability` *(Primary 1)* | Keys `(origin_id, request_id)` whose HQ highest received `revision` equals latest generated `revision` at checkpoint (incl. `CANCEL`) | All keys generated as of checkpoint | `0` if no keys |
| `critical_deadline_delivery` *(Primary 2)* | Critical messages (`urg >= 4` or `CANCEL`) delivered to HQ with `delivery_ts <= deadline_ts` | All generated critical messages | `0` if none |
| `stale_revision_vs_gen_rate` | Forwards where `msg.revision < latest_generated_revision_at_send_time(origin_id, request_id)` | `total_forwards` | `None` if `total_forwards == 0` |
| `stale_recv_hw_forwards` *(count)* | Forwards where receiver already held `revision >= msg.revision` for the same key | Raw count | — |
| `post_hq_ack_rate` | Forwards where `msg_id` was already delivered globally to HQ before ACK reached sender | `total_forwards` | `None` if `total_forwards == 0` |
| `suppressed_skips_sender` / `suppressed_skips_recv_hw` *(counts)* | Candidate packets explicitly skipped due to local newer revision / receiver high-water | Raw counts | — |
| `total_bytes` | `data_bytes + control_bytes` (summary vectors + framing headers + ACKs) | Raw bytes | — |
| `bytes_per_current_report` | `total_bytes` | `current_keys_delivered` | `None` if `current_keys_delivered == 0` (tracked by `zero_current_count`) |

*(Note: `bytes_per_current_report` is always shown alongside raw `total_bytes`, because a ratio can improve merely from a larger denominator. `DIRECT` shows low `bytes_per_current_report` solely because it misses 90–99% of requests.)*

---

## 2. Related Work Comparison (Nearest Prior Art)

PAAR **does not claim** binary spray-and-wait, utility-based scheduling, or summary-vector exchange as novel primitives. It combines established DTN building blocks specifically for **mutable, revisioned disaster-resource requests**:

| Protocol / Work | Bounded Replication | Encounter / Path Metric | Urgency / Age Priority | Revision Suppression & `CANCEL` Tombstones | Conserved Per-Revision Token Ledger |
| --- | :---: | :---: | :---: | :---: | :---: |
| Epidemic (Vahdat & Becker, 2000) | No | No | No | No | No |
| Binary Spray-and-Wait (Spyropoulos et al., 2005) | Yes (`L`) | No | No | No | Yes (per msg, no revision awareness) |
| PRoPHET (Lindgren et al., 2003 / RFC 6693) | No | Yes (`P(a,b)`) | No | No | No |
| MaxProp (Burgess et al., 2006) | No | Yes (path cost + hop) | Hop/age eviction only | No (HQ ACK purge only) | No |
| Priority-based DTN routing (e.g., emergency/deadline scheduling literature) | Varies | Varies | Yes | No | Typically no |
| **PAAR (this work)** | **Yes (`L`)** | No *(role-aware destination only)* | **Yes (`0.5P + 0.3C + 0.2A`)** | **Yes (keyed by `(origin_id, request_id)`)** | **Yes (atomic reserve, same-peer retry)** |

**Honest trade-off vs. PRoPHET and MaxProp:**
- PRoPHET forwards fewer total bytes than PAAR by restricting relays to higher HQ-predictability peers, but delivers **lower current-version availability** than PAAR in our shuttle-relay scenarios.
- MaxProp adapts buffer eviction and scheduling to hop count and meeting likelihood, but still forwards obsolete superseded revisions because it has no semantic `(origin_id, request_id, revision)` state or `CANCEL` tombstones.
- Combining PAAR's revision suppression with PRoPHET/MaxProp encounter selection is natural future work — **not claimed as solved here**.

*(Cite exact verified BibTeX entries for the two priority-DTN papers selected by the authors before submission.)*

---

## 3. Explicit Scope, Limitations & Removed Overclaims

The following claims are **explicitly removed or scoped down** unless backed by new evidence before the 4 January freeze:

1. **No "authenticated" or "secure end-to-end" routing claim for simulation results.** All simulation results and the current default Android dev mode assume **cooperating trusted nodes**. Without verified on-device Ed25519 signature checks (`libsodium`/`PyNaCl`), a malicious relay could forge a `CANCEL` tombstone or higher revision header and suppress a valid active request. Canonical v2 signing and Python verification (`eval/security/test_security.py`) demonstrate the wire contract only, not field-deployed mobile security.
2. **No real-world RF / BLE / battery / Android performance claim.** Unless physical 3-phone + laptop trials are logged into `eval/raw/physical_trials.csv` by 4 January, submit Paper 1 explicitly as **simulation-only** with the Android app described strictly as an implemented prototype / build-verified artifact.
3. **No "PAAR beats everything" claim.** Report all 11 scenarios and losses honestly:
   - On `rev_00` (0% revisions), `PAAR == PRIORITY_ONLY` identically (`diff = 0.0`).
   - Priority scheduling reduces **routine deadline delivery** relative to `EPIDEMIC` and `BINARY_SPRAY_WAIT` (e.g., `reference`: `0.548` vs `0.639` Binary Spray).
   - On `density_dense`, `BINARY_SPRAY_WAIT` beats `PAAR` on critical deadline delivery (`0.679` vs `0.647`, paired diff CI `[−0.053, −0.009]`, `p_holm = 0.055`).
   - On `density_sparse` and `nodes_50`, critical deadline and/or availability differences vs `BINARY_SPRAY_WAIT` are not Holm-significant at $\alpha = 0.05$.

---

## 4. Submission & Disclosure Hygiene

- **Cross-paper separation (ICTIS vs. ICNVIP):**
  - **Paper 1 (PAAR — ICTIS Track 01, due 8 Jan):** Scripted demand updates, DTN routing metrics, simulator + optional physical transport trials. Zero SLM extraction or HQ allocation results.
  - **Paper 2 (CASE + CGMO — ICNVIP Special Session 16, due 15 Jan):** Local evidence-aware extraction, quantity-aware deterministic solver, atomic stock commits, local fault tests. Zero routing performance results.
  - Disclose the companion manuscript to **both** program committees and confirm venue policies on shared platform reuse.
- **Springer AI-Assisted Writing Policy:** Disclose any AI assistance used during drafting, editing, or code/test development as required by Springer's current author guidelines (note: AI tools cannot be listed as authors; authors retain full responsibility for verifying every claim, citation, and number).
