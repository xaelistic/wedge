"""WP5 agents — offline heuristic + optional flat-rate LLM adapter.

Agents receive ONLY contracts.Observation (ground-truth firewall) and return
plain action dicts ({"action", "quote", "reason"}) for EngineAPI.tick.
Stdlib only; no imports of other in-flight wedge modules.
"""
from .base import (
    ACCEPT_DRAFT,
    ACTIONS,
    PROMOTE,
    REVIEW_EXCEPTION,
    ROLLBACK,
    SELL_RETAINER,
    SET_MANDATE,
    SUBMIT,
    WALK,
    BaseAgent,
    make_action,
)
from .counterfactual import CounterfactualAgent
from .heuristic import HeuristicAgent
from .heuristic_cash import HeuristicCash
from .llm import LLMAdapter, build_prompt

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
    "HeuristicAgent",
    "HeuristicCash",
    "CounterfactualAgent",
    "LLMAdapter",
    "build_prompt",
]
