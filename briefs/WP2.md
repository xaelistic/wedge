# WP2 — engine FSM

- **WP id:** 2 · **Role:** IMPLEMENTER (Qwen subagent, parallel P1)
- **Inputs:** frozen contracts `050d996b…d974`; ARCHITECTURE.md §1.2–1.3; broker_sim.py semantics (superseded by this module)
- **Outputs:** `src/wedge/engine.py`, `tests/test_engine.py`
- **Acceptance:** viol=0 across 10k ticks all skins; ruin fires thin-buffer, not healthy; shield non-bypassable under arbitrary/malicious actions; mandate clip exact incl. walk-at-ceiling; determinism (same seed+script → same replay_hash); rollback = compensating entry + cash restore
- **Budget:** flat-rate Qwen only; stdlib; zero LLM calls in artifact
- **Repo/branch:** DEV\WEDGE · `p1/integration`
- **Integration surface:** implements `contracts.EngineAPI`; collaborators duck-typed and injectable — world: `.draw_job/.observation`; index: `.mean(provider, channel)`; ledger: `.append/.entries`; internal defaults when None
- **Status:** dispatched 2026-12-09