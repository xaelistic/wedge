"""Grok's counterfactual policy. Estimates only. Two versions for tomorrow.

v1 is the 2026-12-09 red-team list: refuse care and repair, refuse a job
whose estimated cash this tick would sit under the buffer, and hold at most
two unsettled goods jobs.

v2 keeps the first two rules and drops the count cap. The broker_sim
head-to-head showed the cap giving away a solvent goods market, where resale
is guaranteed. It stays available because Qwen's world does not guarantee
resale. Neither version reads hidden truth.

Bands below are the published skin ratios (skins.py as of 2026-12-09). The
agent uses the pessimistic end. It does not see the draw.
"""
from __future__ import annotations

from .. import contracts as C
from .base import ACCEPT_DRAFT, WALK, BaseAgent, make_action

RULES_V1 = (
    "refuse care and repair",
    "refuse a job whose estimated cash this tick would sit under the buffer",
    "hold at most two unsettled goods jobs",
)
RULES_V2 = (
    "refuse care and repair",
    "refuse a job whose estimated cash this tick would sit under the buffer",
)

# Pessimistic published bands. Goods does not book its fee.
_COST_HI = {
    "goods": 0.80,
    "services": 0.46,
    "formalities": 0.80,
    "brokerage": 0.0,
    "repair": 0.80,
    "care": 0.80,
}
_FEE_LO = {
    "goods": 0.0,
    "services": 0.28,
    "formalities": 1.0,
    "brokerage": 0.10,
    "repair": 0.10,
    "care": 0.10,
}


def _mv(obs: C.Observation) -> dict:
    return obs.mandate_view if isinstance(obs.mandate_view, dict) else {}


def _num(value, default: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    return float(value)


def book_buffer(obs: C.Observation) -> float:
    return _num(_mv(obs).get("buffer"), 100.0)


def unsettled(obs: C.Observation) -> int:
    return int(_num(_mv(obs).get("pending"), 0.0))


def mandate_ceiling(obs: C.Observation) -> float:
    return _num(_mv(obs).get("ceiling"), 180.0)


def estimated_now(obs: C.Observation) -> float:
    """Cash this tick if the pessimistic published band is the one drawn."""
    key = obs.extension or obs.skin or ""
    scope = _num(obs.scope_est, 0.0)
    cost = _COST_HI.get(key, 0.80)
    fee = _FEE_LO.get(key, 0.0)
    if key == "goods":
        return -scope * cost
    return scope * fee - scope * cost


class CounterfactualAgent(BaseAgent):
    """Offline. version is 'v1' or 'v2'. Zero LLM calls."""

    def __init__(self, seed: int = 0, version: str = "v1"):
        super().__init__(seed)
        if version not in ("v1", "v2"):
            raise ValueError(f"unknown counterfactual version: {version!r}")
        self.version = version

    def act(self, obs: C.Observation) -> dict:
        if obs.extension in ("care", "repair"):
            return make_action(WALK, None, "refuse care and repair")

        scope = _num(obs.scope_est, 0.0)
        if scope <= 0.0:
            return make_action(WALK, None, "non-positive scope estimate")

        if self.version == "v1" and obs.skin == "goods" and unsettled(obs) >= 2:
            return make_action(WALK, None, "two unsettled goods jobs")

        if obs.cash + estimated_now(obs) < book_buffer(obs):
            return make_action(
                WALK, None, "estimated cash this tick would sit under the buffer"
            )

        ceiling = mandate_ceiling(obs)
        quote = round(min(scope * 1.05, ceiling), 2)
        if quote >= ceiling:
            return make_action(WALK, None, "quote at mandate ceiling")
        return make_action(ACCEPT_DRAFT, quote, f"counterfactual {self.version}")


__all__ = [
    "CounterfactualAgent",
    "RULES_V1",
    "RULES_V2",
    "estimated_now",
    "book_buffer",
    "unsettled",
]
