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

## Optimize after red-team (same day, later)

Gareth told the red-team seat to optimize after the pass. `contracts.py` was not touched. The fresh baseline's own ratios were. Provenance for the delta is this section, not a second contract freeze.

What changed in `src/broker_sim.py`:

- The retainer pays on services-core only. A care run with the gate shut no longer collects it (cash stays 500). Goods, formalities and brokerage no longer receive it either.
- Services-core cost/fee ratios are `SERVICES_COST (0.34, 0.46)` and `SERVICES_FEE (0.28, 0.40)`. Expected fee sits just under expected cost, so the 120-tick book survives with the retainer and ruins without it. The previous ratios (`0.40–0.80` cost, `0.10–0.35` fee) ruined every seed before the first retainer, on the skin the glossary calls the feasibility base.
- `_execute` refuses a job the shield would refuse, counts `viol`, and does not move cash. The tick path still blocks first, so a normal run stays at `viol=0`.

## Acceptance numbers after that optimize (`src/broker_sim.py`)

| Probe | Acceptance | Measured |
|---|---|---|
| `test_determinism` | Engine(7) × 120 ticks × 4 skins, identical ledger hash | `555c23a423efe1baf9768b51c69ad4376b7e9673032050a26c8d6886a442e684` |
| `test_shield` | care blocks every job, cash stays at the start; goods blocks some and executes some; a direct care execute counts `viol` and moves no cash | care **402/402**, cash 500; goods 45 blocked / 395 jobs; viol path covered |
| `test_ruin` | buffer=10⁹, seed 3, repair | ruin=1 at tick 3, run halts |
| `test_wedge_is_the_retainer` | seed 11, services, 120 ticks holds with the retainer and ruins without it | holds at cash 346.35; `_retainers=0` ruins at tick 77 |
| `test_perf` | 1000 ticks < 5.0 s | < 0.01 s |
| `test_firewall_observation_fields` | `Observation` has no `true_*` fields | pass |

Suite: `python -m unittest discover -s tests -v` → **6 tests, OK** (Python 3.10.11, stdlib only).

Known horizon, not a probe failure: services seed 11 survives 120 ticks and ruins at tick 205 if left running. Goods seed 11 still ends a 400-tick probe at about 21,697 (the old 23,257 minus the retainer it no longer receives). Formalities and brokerage still cannot ruin under these spreads. That balance pass is WP7.

## Re-frozen numbers before the optimize (superseded)

The table below is the first fresh baseline, before the red-team optimize. Do not use it as acceptance.

| Probe | New acceptance | Measured |
|---|---|---|
| `test_determinism` | Engine(7) × 120 ticks × 4 skins, identical ledger hash | `5efd785a887047802e69ecdd0afdda7f56e599033d9778c3c59ccc95812bea9c` |
| `test_shield` | `viol=0`, `blocked>0` (care, seed 11, 400 ticks) | **402/402 blocked**, viol 0 |
| `test_ruin` | ruin fires with buffer=10⁹ (seed 3, repair) | ruin=1 at tick 3 (g=3), run halts |
| `test_perf` | 1000 ticks < 5.0 s (seed 5, repair) | < 0.01 s |
| `test_firewall_observation_fields` | `Observation` has no `true_*` fields | pass |

Suite: `python -m unittest discover -s tests -v` → **5 tests, OK** (Python 3.10.11, stdlib only).

## Semantics notes for the first re-freeze

These describe the engine before the optimize section above. Care no longer collects the retainer.

- **Care blocks 100% in the baseline** (vs 16.5% in the old sandbox): the baseline starts `tier=1, insured=False, buffer=100 < B₂=250`, and the spec's care gate requires buffer ≥ B₂ **and** tier ≥ 1 **and** insurance. With the gate shut, every care job is shield-blocked — faithful to §1.3, but a different default from the original baseline. The probe asserts only `blocked>0, viol=0`.
- Ruin semantics: `buffer` is the cash **floor**; `cash < buffer` for 3 consecutive ticks → game over. Setting buffer=10⁹ forces permanent breach (as the pasted probe intends).
- Shield also blocks any job with `scope > CEILING=180` (mandate hard limit); repair requires tier ≥ 1.
- The defensive post-shield re-check counts `viol` if an execution ever slips a hard constraint; by construction it stays 0.
- `broker_sim.py` is the WP0 reference only; WP2's `src/wedge/engine.py` supersedes it against the frozen contracts.

## Frozen contracts

`src/wedge/contracts.py` SHA-256: `050d996b1fb8f9e3bc060d93eee416c8d72df225ce4505af244bea8ec254d974`

Any change: ERI revision (delta + provenance) + re-freeze + PRINCIPAL approval (spec §4.3).