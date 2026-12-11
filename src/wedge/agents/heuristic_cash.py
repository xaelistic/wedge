"""Proposed iteration of Qwen's heuristic. The shipped policy is unchanged.

HeuristicAgent quotes from trust and walks at the ceiling. It does not look
at cash. This wrapper keeps that quote and adds one walk: estimated cash
this tick would sit under the buffer. Same estimate as CounterfactualAgent.
"""
from __future__ import annotations

from .. import contracts as C
from .base import ACCEPT_DRAFT, WALK, BaseAgent, make_action
from .counterfactual import book_buffer, estimated_now
from .heuristic import HeuristicAgent


class HeuristicCash(BaseAgent):
    """HeuristicAgent, plus the buffer walk. Zero LLM calls."""

    def __init__(self, seed: int = 0):
        super().__init__(seed)
        self.inner = HeuristicAgent(seed)

    def act(self, obs: C.Observation) -> dict:
        action = self.inner.act(obs)
        self.llm_calls = self.inner.llm_calls
        if action["action"] != ACCEPT_DRAFT:
            return action
        if obs.cash + estimated_now(obs) < book_buffer(obs):
            return make_action(
                WALK, None, "estimated cash this tick would sit under the buffer"
            )
        return action


__all__ = ["HeuristicCash"]
