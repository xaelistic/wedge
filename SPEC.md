# SPEC — "Wedge" work packages, tests, protocol, milestones

**Provenance:** materialised 2026-12-09 by Qwen from Gareth's pasted ARCHITECTURE & SPEC (§2–5). Constraints, glossary, contracts and core formulas: `ARCHITECTURE.md`. Baseline re-freeze: `BASELINE.md`.

**Status:** ready for multi-model / sub-agent execution.

## 2. Work packages (multi-model assignment)

Roles: **IMPLEMENTER** = Qwen Code (src only) · **RED-TEAM** = second flat-rate council seat (tests only, no src edits) · **INTEGRATOR** = Hermes (runs suite, arbitrates, writes briefs) · **PRINCIPAL** = Gareth (approves mandate/tier/buffer/unlocks and milestone demos).

| WP | Owner | Output | Acceptance | Group |
|---|---|---|---|---|
| 0 | RED-TEAM then IMPLEMENTER | `contracts.py` frozen + baseline + invariant tests | probes below pass; freeze signed | freeze |
| 1 | IMPLEMENTER | `world.py`, `skins.py`, injections | injection rates match config ±2% over 10k draws | P1 |
| 2 | IMPLEMENTER | `engine.py` FSM/shield/mandate/cash/ruin/leak | `viol=0` 10k ticks all skins; ruin fires S2, not S1 | P1 |
| 3 | IMPLEMENTER | `index.py`, `learn.py` | Brier ≤0.15 S1 @500; rollback restores prior hash-state | P1 |
| 4 | IMPLEMENTER | `ledger.py`, `eval.py` | firewall test: `Observation` has no true_*; replay hash stable across save/load | P1 |
| 5 | IMPLEMENTER | heuristic + LLM adapter | game completes with 0 LLM calls; adapter capped calls/epoch | P1 |
| 6 | IMPLEMENTER | console/scenarios/save/attention | scripted playthrough survives S1 120 ticks; attention never exceeded | after P1 |
| 7 | RED-TEAM | calibration + adversarial suite, balance | scam ROC AUC ≥0.70; sybil weights zeroed; S4 re-scope triggers | after 6 |
| 8 | INTEGRATOR | docs, briefs, playtest report | principal demo accepted | after 7 |

P1 = {1..5} run in parallel against frozen contracts; integration via ledger replay, not shared mutable state.

## 3. Test plan (WP0 runnable now)

```python
# tests/test_invariants.py  (stdlib unittest; targets frozen baseline)
import unittest, hashlib, json
from wedge import contracts as C
from broker_sim import Engine, SKINS
def h(e): return hashlib.sha256(json.dumps([(x.job,x.t,x.event,x.q) for x in e.ledger]).encode()).hexdigest()
class T(unittest.TestCase):
    def test_determinism(self):
        a,b=Engine(7),Engine(7)
        for s in SKINS: a.run(120,s); b.run(120,s)
        self.assertEqual(h(a),h(b))
    def test_shield(self):
        e=Engine(11); e.run(400,"care")
        self.assertEqual(e.metrics["viol"],0); self.assertGreater(e.metrics["blocked"],0)
    def test_ruin(self):
        e=Engine(3); e.buffer=10**9; e.run(50,"repair")
        self.assertGreater(e.metrics["ruin"],0)
    def test_perf(self):
        import time; t=time.time(); e=Engine(5); e.run(1000,"repair")
        self.assertLess(time.time()-t,5.0)
```

Acceptance numbers re-frozen against the fresh reference baseline — see `BASELINE.md` (the original sandbox numbers are superseded). Later suites add property tests (shield non-bypassable under arbitrary agent output; mandate clip), calibration (Brier/reliability), adversarial (ROC, sybil), gameplay (S0–S5), and ensemble ruin-probability.

## 4. Execution protocol (Hermes → Qwen, multi-model)

1. Hermes writes `briefs/WPn.md` from this spec; **push only from the clean clone whose git root is the repo folder**; never from the C:\ root repo; local-only/unpushed/vault/tool-fork repos never receive briefs.
2. IMPLEMENTER executes one WP per branch, commits per acceptance item, opens PR. RED-TEAM adversarially extends tests against the PR (cannot edit src). INTEGRATOR runs full suite + replay hash; conflicts arbitrated by contract, not by argument.
3. Contract changes require an ERI revision entry (delta + provenance) and re-freeze; PRINCIPAL approves any change to mandate/tier/buffer/unlocks.
4. Budgets: flat-rate only; LLM adapter capped calls/epoch; no metered APIs; no local training.

**Brief template:** `WP id · role · inputs(frozen contracts hash) · outputs(files) · acceptance(test ids) · budget · repo/branch`.

*2026-12-09 kickoff note:* Gareth engaged Qwen directly as IMPLEMENTER ("time for some coding") with this pasted spec; WP0 executed locally in `DEV\WEDGE` (own git root, no remote yet). Hermes brief handoff resumes from WP1 if/when Gareth routes it.

## 5. Milestones to "testable game"

M0 freeze + WP0 probes green → M1 wedge playable (retainer+clearance+resale, cash/ruin) → M2 formalities layer + index/bandit + dashboard → M3 adversarial + calibration + replay/save → M4 balance + docs + principal playtest. Each milestone = a runnable demo, not a document.