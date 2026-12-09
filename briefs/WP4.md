# WP4 — ledger + eval

- **WP id:** 4 · **Role:** IMPLEMENTER (Qwen subagent, parallel P1)
- **Inputs:** frozen contracts `050d996b…d974`; ARCHITECTURE.md §1 (ERI ledger, firewall); test_invariants.py hash convention
- **Outputs:** `src/wedge/ledger.py`, `src/wedge/eval.py`, `tests/test_ledger_eval.py`
- **Acceptance:** firewall (Observation no true_*; eval reads truth only via argument); replay hash stable across sqlite save/load; append-only (revise/rollback never delete); ROC AUC + Brier correct on worked examples; hash determinism
- **Budget:** flat-rate Qwen only; stdlib (sqlite3); zero LLM calls in artifact
- **Repo/branch:** DEV\WEDGE · `p1/integration`
- **Integration surface:** `Ledger(path=None).append/.entries/.replay_hash/.revise`; `Evaluator().score(ledger, truth) -> {brier, split, roc_auc, retention, ...}` + `.ruin_probability(...)`; truth-dict schema documented in module
- **Status:** DONE 2026-12-09 — 16 tests green (`tests/test_ledger_eval.py`); integrated on `p1/integration`