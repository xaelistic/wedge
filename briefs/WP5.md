# WP5 — agents + optional LLM adapter

- **WP id:** 5 · **Role:** IMPLEMENTER (Qwen subagent, parallel P1)
- **Inputs:** frozen contracts `050d996b…d974`; ARCHITECTURE.md §0 (offline-first, flat-rate only), §1.2 mandate clip
- **Outputs:** `src/wedge/agents/{__init__,base,heuristic,llm}.py`, `tests/test_agents.py`
- **Acceptance:** heuristic completes scripted 120-tick stream with 0 LLM calls, never exceeds ceiling; determinism; adapter disabled by default (0 calls); calls/epoch cap enforced via fake transport; prompt firewall (no true_*); malformed obs safe
- **Budget:** flat-rate Qwen only; stdlib; NO network/subprocess in llm.py — transport injection only; real CLI wiring later under flat-rate subscriptions only
- **Repo/branch:** DEV\WEDGE · `p1/integration`
- **Integration surface:** `HeuristicAgent(seed).act(obs) -> {"action","quote","reason"}`; `LLMAdapter(transport=None, calls_per_epoch_cap=5).act/.new_epoch`; base action helpers/constants
- **Status:** DONE 2026-12-09 — modules delivered earlier; acceptance tests written this pass, 15 green (`tests/test_agents.py`): 120-tick offline stream, clip/walk-at-ceiling, cap via fake transport, prompt firewall, malformed-obs safety, no-network AST scan. Integrated on `p1/integration`.