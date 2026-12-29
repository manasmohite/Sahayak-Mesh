# PAAR DTN Routing Simulator & Evaluation Harness (Paper 1 — ICTIS Track 01)

> **Provenance note:** Outputs in `eval/raw/routing_runs.csv` and `eval/processed/` are **synthetic discrete-event simulation results only**. Never present simulation outputs as physical Android trial data.

## Policies Compared (identical TTL, buffer, hop limit, contact budget, ACK costs)

| Policy | Multi-hop Relay | Binary Spray Tokens | Priority Ranking | Relay Revision Suppression |
| --- | :---: | :---: | :---: | :---: |
| `DIRECT` | No | No | No | No |
| `EPIDEMIC` | Yes | No | No | No |
| `BINARY_SPRAY_WAIT` | Yes | Yes (`L`) | No | No |
| `PRIORITY_ONLY` | Yes | Yes (`L`) | Yes | No |
| `REVISION_ONLY` (ablation) | Yes | Yes (`L`) | No | Yes |
| `PAAR` | Yes | Yes (`L`) | Yes | Yes |

Utility formula (matching Kotlin `RoutingPolicy.computeUtility`):
\[
U = 0.5\,P + 0.3\,C + 0.2\,A
\]
where $P = (\text{urgency} - 1) / 4$, $C = 1$ for revision $> 1$ or `CANCEL` else $0$, and $A = \text{clamp}((\text{now} - \text{origin\_ts}) / (\text{expires\_at} - \text{origin\_ts}), 0, 1)$.

## Reproduction Commands

```bash
# Run simulator + parity unit tests
python3 -m pytest tests/test_routing_sim.py

# Run dev tuning (L in {2,4,8}, 5 dev seeds) + held-out paired eval (20 seeds x 11 scenarios x 6 policies)
python3 -m eval.routing.run_routing_eval

# Regenerate the 3 ICTIS figures
python3 -m eval.routing.generate_figures
```

## Outputs

- `eval/manifests/paar_eval_manifest.json` — commit, seeds, tuned `L`, provenance, outputs
- `eval/processed/dev_tuning_L.csv` — dev tuning results (separate seeds from held-out)
- `eval/raw/routing_runs.csv` — all paired per-seed policy metrics
- `eval/raw/routing_events.jsonl` — sample delivery event trace (`reference`, seed `2000`)
- `eval/processed/routing_summary.csv` — per-(scenario, policy) means and 95% trace-level bootstrap CIs
- `eval/processed/paired_comparisons.csv` — paired `PAAR - baseline` differences with 95% bootstrap CIs
- `eval/processed/paar_figures/fig1_freshness_vs_revisions.png`
- `eval/processed/paar_figures/fig2_critical_deadline_vs_disruption.png`
- `eval/processed/paar_figures/fig3_bytes_vs_load.png`
- `eval/raw/physical_trials_template.csv` — empty recording template for 3-phone + laptop physical trials (to be populated only from real device runs)

## Physical Trial Protocol (Minimum Required for Physical Claim)

1. Three Android phones (`FIELD`, `RELAY`, `HQ_GATEWAY`) + local HQ laptop (`adb reverse tcp:8000 tcp:8000`).
2. Verify airplane/Wi-Fi-only or no cellular internet / cloud dependency; record device model, OS version, Nearby strategy (`P2P_CLUSTER`), radio settings, and clock alignment offset.
3. Replay 20–30 scripted confirmed reports per trial across:
   - Direct (`FIELD -> HQ_GATEWAY`)
   - Forced two-hop intermittent (`FIELD -> RELAY -> HQ_GATEWAY`)
   - Disconnect/reconnect mid-contact
   - Out-of-order revisions (`v2` before `v1`, `CANCEL` tombstone)
4. Reset app outbox/seen/high-water state between trials; confirm zero unintended direct contacts via logs.
5. Fill `eval/raw/physical_trials_template.csv` with observed logs only.
