# BASELINE — WP0 re-freeze record

**Date:** 2026-12-09 · **Decision owner:** Gareth (PRINCIPAL), approved in-session via explicit choice ("Build fresh reference baseline").

## Why a re-freeze

The pasted spec's acceptance numbers were produced against a `broker_sim` baseline in another agent's clean sandbox. That module was **not on this machine** (searched `Documents\GitHub\DEV` and the DEV vault: no `broker_sim`, no wedge repo). A fresh implementation cannot reproduce an implementation-specific replay hash, so the old numbers are **superseded**, not matched. Per spec §4.3 this record is the provenance entry for the deviation; contracts themselves are unchanged from §1.1.

## Superseded numbers (original sandbox, unreproducible here)

| Probe | Old claim |
|---|---|
| determinism | replay hash `71755216eb62dbb1` |
| shield | care blocked 66/400, `viol=0` |
| ruin | fires under thin buffer |
| perf | 1000 ticks in 0.024 s |

## Re-frozen numbers (fresh reference baseline, `src/broker_sim.py`, measured 2026-12-09)

| Probe | New acceptance | Measured |
|---|---|---|
| `test_determinism` | Engine(7) × 120 ticks × 4 skins, identical ledger hash | `5efd785a887047802e69ecdd0afdda7f56e599033d9778c3c59ccc95812bea9c` |
| `test_shield` | `viol=0`, `blocked>0` (care, seed 11, 400 ticks) | **402/402 blocked**, viol 0 |
| `test_ruin` | ruin fires with buffer=10⁹ (seed 3, repair) | ruin=1 at tick 3 (g=3), run halts |
| `test_perf` | 1000 ticks < 5.0 s (seed 5, repair) | < 0.01 s |
| `test_firewall_observation_fields` | `Observation` has no `true_*` fields | pass |

Suite: `python -m unittest discover -s tests -v` → **5 tests, OK** (Python 3.10.11, stdlib only).

## Semantics notes for RED-TEAM

- **Care blocks 100% in the baseline** (vs 16.5% in the old sandbox): the baseline starts `tier=1, insured=False, buffer=100 < B₂=250`, and the spec's care gate requires buffer ≥ B₂ **and** tier ≥ 1 **and** insurance. With the gate shut, every care job is shield-blocked — faithful to §1.3, but a different default from the original baseline. The probe asserts only `blocked>0, viol=0`.
- Ruin semantics: `buffer` is the cash **floor**; `cash < buffer` for 3 consecutive ticks → game over. Setting buffer=10⁹ forces permanent breach (as the pasted probe intends).
- Shield also blocks any job with `scope > CEILING=180` (mandate hard limit); repair requires tier ≥ 1.
- The defensive post-shield re-check counts `viol` if an execution ever slips a hard constraint; by construction it stays 0.
- `broker_sim.py` is the WP0 reference only; WP2's `src/wedge/engine.py` supersedes it against the frozen contracts.

## Frozen contracts

`src/wedge/contracts.py` SHA-256: `050d996b1fb8f9e3bc060d93eee416c8d72df225ce4505af244bea8ec254d974`

Any change: ERI revision (delta + provenance) + re-freeze + PRINCIPAL approval (spec §4.3).