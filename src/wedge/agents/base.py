"""WP5 — action-dict helpers and the BaseAgent template.

Stdlib only. Agents receive ONLY ``contracts.Observation`` (ground-truth
firewall) and return plain action dicts ``{"action", "quote", "reason"}`` for
``EngineAPI.tick``. This module imports nothing from the other in-flight wedge
modules (world/engine/index/learn/ledger); the contract surface is the only
dependency.

Determinism: any randomness an agent needs comes from its own explicit
``random.Random(seed)``; no wall-clock enters a decision.
"""
from __future__ import annotations

import random

from .. import contracts as C

# Valid action verbs (SPEC.md WP5 / ARCHITECTURE.md §1.3 attention costs).
ACCEPT_DRAFT = "accept_draft"
SET_MANDATE = "set_mandate"
PROMOTE = "promote"
ROLLBACK = "rollback"
REVIEW_EXCEPTION = "review_exception"
SELL_RETAINER = "sell_retainer"
WALK = "walk"
SUBMIT = "submit"

ACTIONS = (
    ACCEPT_DRAFT,
    SET_MANDATE,
    PROMOTE,
    ROLLBACK,
    REVIEW_EXCEPTION,
    SELL_RETAINER,
    WALK,
    SUBMIT,
)


def make_action(action: str, quote: float | None = None, reason: str = "") -> dict:
    """Build the canonical action dict.

    Raises ``ValueError`` for an unknown verb so a typo can never silently
    reach the engine. ``quote`` is carried verbatim (``None`` when the action
    has no price, e.g. ``walk``).
    """
    if action not in ACTIONS:
        raise ValueError(f"unknown action: {action!r}")
    return {"action": action, "quote": quote, "reason": reason}


class BaseAgent:
    """Seed/RNG holder + ``.act(obs)`` template.

    Subclasses override :meth:`act`. The base template refuses to guess: it
    raises ``NotImplementedError`` so an unimplemented agent fails loudly
    rather than emitting a bogus action. ``llm_calls`` is a counter the LLM
    adapter increments; the offline heuristic leaves it at zero (WP5
    acceptance: the game completes with zero LLM calls).
    """

    def __init__(self, seed: int = 0):
        self.seed = seed
        self.rng = random.Random(seed)
        self.llm_calls = 0

    def act(self, obs: C.Observation) -> dict:  # pragma: no cover - template
        raise NotImplementedError("BaseAgent subclasses must implement act(obs)")


__all__ = [
    "ACTIONS",
    "ACCEPT_DRAFT",
    "SET_MANDATE",
    "PROMOTE",
    "ROLLBACK",
    "REVIEW_EXCEPTION",
    "SELL_RETAINER",
    "WALK",
    "SUBMIT",
    "make_action",
    "BaseAgent",
]
