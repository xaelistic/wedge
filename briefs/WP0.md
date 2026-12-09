# WP0 — contract freeze + baseline probes

- **WP id:** 0
- **Role:** IMPLEMENTER (Qwen Code); RED-TEAM pass pending (second flat-rate council seat, tests only)
- **Inputs:** frozen contracts hash `050d996b1fb8f9e3bc060d93eee416c8d72df225ce4505af244bea8ec254d974` (`src/wedge/contracts.py`); spec = Gareth's pasted ARCHITECTURE & SPEC 2026-12-09, materialised in `ARCHITECTURE.md` / `SPEC.md`
- **Outputs:** `src/wedge/contracts.py`, `src/wedge/__init__.py`, `src/broker_sim.py` (fresh reference baseline), `tests/test_invariants.py`, `BASELINE.md` (re-freeze record)
- **Acceptance (test ids):** `test_determinism`, `test_shield`, `test_ruin`, `test_perf`, `test_firewall_observation_fields` — all green 2026-12-09 (Python 3.10.11, stdlib unittest). Re-frozen numbers in `BASELINE.md`; original sandbox numbers superseded with PRINCIPAL approval.
- **Budget:** flat-rate Qwen session only; zero LLM calls in the artifact; no metered APIs
- **Repo/branch:** `C:\Users\xaeli\Documents\GitHub\DEV\WEDGE` (own git root; no remote) · branch `wp0/contract-freeze`
- **Status:** DONE locally — awaiting (1) PRINCIPAL sign-off of the re-freeze, (2) RED-TEAM adversarial test pass, (3) INTEGRATOR (Hermes) suite run if routed. M0 reached on sign-off.