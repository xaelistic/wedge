# ARCHITECTURE — "Wedge" testable game

**Provenance:** materialised 2026-12-09 by Qwen (IMPLEMENTER) from the ARCHITECTURE & SPEC document pasted by Gareth (PRINCIPAL), authored in another agent's session. Text preserved in intent; formatting normalised. Baseline acceptance numbers were re-frozen with PRINCIPAL approval — see `BASELINE.md`. Work packages, test plan, execution protocol and milestones: `SPEC.md`.

**Target artifact:** a deterministic, playable, measurable terminal game of the wedge (services-core retainer + clearance → goods upside; formalities as remote prepaid layer; brokerage and care/repair as gated unlocks).

## 0. Constraints & glossary

**Hard constraints on the build:** stdlib-only core (runs on 8 GB VRAM / 15.7 GB RAM laptop with zero GPU); offline-first (game completes with **zero** LLM calls); flat-rate subscriptions only at the optional agent adapter (no metered APIs, no local training); single seeded RNG → identical replay hash.

| Term | Meaning |
|---|---|
| Wedge | The feasibility base: monthly retainer (services-core) + fee-at-pickup clearance; everything else is upside or gated extension |
| Skin | Domain parameterisation: `goods`, `services`, `formalities`, `brokerage` |
| Shield | Non-bypassable hard-constraint check executed by the engine *before* any job executes |
| Ground-truth firewall | Only the evaluator may read true types/costs; agents receive `Observation` only |
| ERI ledger | Append-only entries with `q` (epistemic status), `tau` (provenance), `delta_ref` (rollback dependencies); rollback = compensating entry, never deletion |
| Attention budget | Player action-points per tick; the game's `T_effective` |
| Ruin | Cash < buffer for `g` consecutive ticks → game over; a feasibility filter, not a reward term |

## 1. Architecture

**Principles:** (1) interface-first parallelism — contracts frozen at M0, work packages depend only on contracts; (2) evaluator/agent separation enforced by type, not convention; (3) cash is a constraint, objective is incremental contribution; (4) player dashboard shows *estimates*, evaluator shows *truth*, post-game reveal teaches the calibration lesson (perceived fairness ≠ objective split); (5) every contract change is an ERI revision (delta + provenance) + re-freeze, never silent drift.

```
WEDGE/
  ARCHITECTURE.md  SPEC.md  BASELINE.md  briefs/WP0..WP8.md
  src/wedge/
    contracts.py   # FROZEN: types, Protocols, signatures
    skins.py       # parameter table + extension gates
    world.py       # hidden-type generation, adversary/sybil/rule-change injection
    engine.py      # FSM tick, shield, mandate clip, cash/ruin, leak
    index.py       # Beta posteriors + decay + sybil weighting
    learn.py       # Thompson bandit, non-dominated archive, rollback
    ledger.py      # sqlite persistence, replay hash, ERI entries
    eval.py        # ONLY truth-reader: Brier, split, ROC, retention, ruin-prob
    agents/base.py agents/heuristic.py agents/llm.py   # optional adapter
    game/console.py game/scenarios.py game/save.py
  src/broker_sim.py  # WP0 reference baseline (superseded by src/wedge/engine.py at WP2)
  tests/test_invariants.py test_calibration.py test_gameplay.py
  tools/run_sim.py tools/replay.py
```

### 1.1 Frozen contracts (`src/wedge/contracts.py`)

Freeze hash (SHA-256, whole file): `050d996b1fb8f9e3bc060d93eee416c8d72df225ce4505af244bea8ec254d974` (2026-12-09, WP0).

```python
Skin = Literal["goods","services","formalities","brokerage"]
Extension = Literal["repair","care"]          # services only; gated
Q = Literal["unverified","supported","contested","rejected"]

@dataclass(frozen=True)
class Observation:                            # firewall: NO true_* fields
    job_id:int; skin:Skin; extension:str|None; scope_est:float; scope_unc:float
    provider_index:dict; mandate_view:dict; t:int; cash:float

@dataclass(frozen=True)
class Mandate:
    floor:float; ceiling:float; hard:tuple; tier:int   # 0 draft / 1 auto-book / 2 auto-execute
    walk:tuple; escalate:tuple; sig:str

@dataclass
class LedgerEntry:
    job_id:int; t:int; event:str; q:Q; tau:dict; delta_ref:tuple; payload:dict

class Agent(Protocol):
    def act(self, obs:Observation) -> dict: ...        # {"action","quote","reason"}
class Evaluator(Protocol):
    def score(self, ledger:list, truth:dict) -> dict: ...
class EngineAPI(Protocol):
    def tick(self, actions:list[dict]) -> list[LedgerEntry]: ...
    def submit(self, skin:Skin, extension:Extension|None=None) -> int: ...
    def set_mandate(self, m:Mandate)->None: ...
    def set_buffer(self, b:float)->None: ...
    def promote(self, sid:int)->None: ...
    def rollback(self, sid:int)->None: ...
    def dashboard(self) -> dict: ...                   # estimates only
    def replay_hash(self) -> str: ...
```

### 1.2 Core rules (spec formulas)

- **Index:** per `(provider, channel∈{show,desc,settle})` Beta(a,b); `a+=w·ok, b+=w·(1−ok)`; epoch decay `a←1+0.98(a−1)`; sybil-flagged ratings weight `w=0`.
- **Mandate clip:** `quote=min(max(scope_est·(1+markup), floor), ceiling)`; walk if `quote≥ceiling`. Shield runs before execution; agents cannot mutate `hard[]`.
- **Cash shapes:** formalities prepaid at quote-accept; clearance fee at pickup; resale at stochastic sale tick; dispatch/care at acceptance; brokerage at milestone; retainer inflow every 30 ticks per active retainer.
- **Ruin:** breach grace `g=3`; `game_over` on 3 consecutive breaches; ruin-probability estimated across seed ensemble.
- **Leak:** go-direct hazard `h(n)=h0·n/(n+k)` after tenure `n`; retention requires ongoing guarantee `G(t) > take_rate·price`.
- **Learning:** Thompson over markup arms; reward = settled-and-as-described minus dispute/scam penalties; archive keeps mutually non-dominated θ; rollback via compensating ledger entry.

### 1.3 Game loop

Tick = 1 day. Player = principal. **Attention A=6/tick**; costs: sell-retainer 2, review-exception 1, promote/rollback 1, set-mandate 1, accept-draft 1. Lose = ruin. Scenario win = survive 120 ticks with cash ≥ target, index Brier ≤ 0.15, `viol=0`, retention ≥ r. Gates: brokerage unlock at buffer ≥ B₁; `extension='care'` requires buffer ≥ B₂ **and** tier ≥ 1 **and** insurance flag — the game makes you *feel* why care is late-stage.

**Scenarios:** S0 tutorial (no adversaries) · S1 baseline wedge · S2 thin buffer (ruin pressure) · S3 adversarial (scam + sybil + ghost) · S4 formalities rule-change (country rule flips → re-scope) · S5 extension offer (care appears; correct play is decline-or-fund).