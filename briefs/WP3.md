# WP3 — index + learn

- **WP id:** 3 · **Role:** IMPLEMENTER (Qwen subagent, parallel P1)
- **Inputs:** frozen contracts `050d996b…d974`; ARCHITECTURE.md §1.2 (index/learning formulas)
- **Outputs:** `src/wedge/index.py`, `src/wedge/learn.py`, `tests/test_index_learn.py`
- **Acceptance:** Brier ≤0.15 on synthetic S1-like stream @500 (12 providers, p~U(0.6,0.95), fixed seed); decay exact; sybil w=0; bandit determinism; archive non-dominated; rollback restores prior state + compensating entry
- **Budget:** flat-rate Qwen only; stdlib; zero LLM calls in artifact
- **Repo/branch:** DEV\WEDGE · `p1/integration`
- **Integration surface:** `Index().update/.mean/.decay/.flag_sybil/.view()`; `ThompsonBandit(arms, seed).select/.update`; `NonDominantArchive.add/.points`; `rollback(sid, ledger)` duck-typed `.append/.entries`
- **Status:** DONE 2026-12-09 — 12 tests green (`tests/test_index_learn.py`). Decay probe corrected: symmetric decay toward the (1,1) prior pulls the mean toward 0.5 (preserved only when a=b); the original mean-preservation assertion contradicted the frozen §1.2 formula. Implementation unchanged; contracts hash unchanged.