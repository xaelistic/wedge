# WP1 — world + skins

- **WP id:** 1 · **Role:** IMPLEMENTER (Qwen subagent, parallel P1)
- **Inputs:** frozen contracts `050d996b1fb8f9e3bc060d93eee416c8d72df225ce4505af244bea8ec254d974`; ARCHITECTURE.md §1.2–1.3; broker_sim.py reference constants
- **Outputs:** `src/wedge/skins.py`, `src/wedge/world.py`, `tests/test_world.py`
- **Acceptance:** injection rates match config ±2% over 10k draws; determinism; firewall (Observation carries estimates only, no true_*); rule-change flip affects formalities routing
- **Budget:** flat-rate Qwen only; stdlib; zero LLM calls in artifact
- **Repo/branch:** DEV\WEDGE · integrated on `p1/integration` (per-WP commits)
- **Integration surface:** `World(seed, config).draw_job(t, skin, extension=None) -> Job`; `.observation(job, provider_index_view, mandate_view, t, cash) -> Observation`; `.inject_rule_change(t)`; `.sybil_providers()`; `SKIN_PARAMS`, `EXTENSION_GATES`, constants (B1, B2=250, RETAINER_EVERY=30, GRACE=3, ATTENTION=6, action costs, CEILING=180)
- **Status:** DONE 2026-12-09 — 13 tests green (`tests/test_world.py`); integrated on `p1/integration`