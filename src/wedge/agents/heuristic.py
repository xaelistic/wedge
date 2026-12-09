"""WP5 — fully offline heuristic agent (zero LLM calls).

Implements ``contracts.Agent``: ``act(obs: Observation) -> dict``. The policy is
estimate-driven and deterministic:

* Trust is aggregated from the float estimates in ``obs.provider_index``.
  Higher trust selects a higher markup (within a fixed band).
* The quote follows the frozen mandate-clip formula exactly
  (ARCHITECTURE.md §1.2): ``quote = min(max(scope_est*(1+markup), floor),
  ceiling)`` and the agent **walks** when the clipped quote reaches the
  ceiling (``quote >= ceiling``).
* Extension jobs (``repair`` / ``care``) are declined when the
  ``mandate_view`` gates say they are locked.
* The agent only ever emits ``accept_draft`` or ``walk`` — it never attempts
  to mutate hard constraints (no ``set_mandate``/``promote``/``rollback``).

Assumed view schemas (NOT frozen by ``contracts.py`` — see report note):

``provider_index``
    Mapping of channel/provider keys to trust estimates. A value may be a
    float in [0, 1], a Beta posterior ``{"a": a, "b": b}`` (or ``{"mean": x}``
    / ``{"estimate": x}`` / ``{"p": x}``), or a 2-sequence ``(a, b)``. Empty or
    unreadable -> neutral trust ``DEFAULT_TRUST``.

``mandate_view``
    ``{"floor": float, "ceiling": float, "tier": int,
       "gates": {extension: bool}}`` where ``gates[ext] is True`` means
    unlocked. ``gates`` may also be a collection of *locked* extension names,
    or a flat ``"locked"`` collection. Missing keys fall back to safe defaults
    (floor 0, no ceiling). Only an *explicit* lock declines an extension.

Malformed observations (negative ``scope_est``, empty index, missing/non-numeric
fields) never raise; they degrade to a safe ``walk`` or neutral estimates.
"""
from __future__ import annotations

import math

from .. import contracts as C
from .base import ACCEPT_DRAFT, WALK, BaseAgent, make_action

# Markup band: trust 0 -> MIN_MARKUP, trust 1 -> MAX_MARKUP.
MIN_MARKUP = 0.05
MAX_MARKUP = 0.35
DEFAULT_TRUST = 0.5  # neutral prior when the index is empty/unreadable


def _num(value, default=None):
    """Coerce to a finite float, else ``default``. Bools are not numbers."""
    if isinstance(value, bool):
        return default
    if isinstance(value, (int, float)):
        x = float(value)
        if math.isfinite(x):
            return x
    return default


def _clamp01(x: float) -> float:
    return min(1.0, max(0.0, x))


def _trust_from_value(value):
    """Read one index entry as a trust estimate in [0, 1], or ``None``."""
    direct = _num(value)
    if direct is not None:
        return _clamp01(direct)
    if isinstance(value, dict):
        for key in ("mean", "estimate", "p", "trust"):
            got = _num(value.get(key))
            if got is not None:
                return _clamp01(got)
        a = _num(value.get("a"))
        b = _num(value.get("b"))
        if a is not None and b is not None and a >= 0 and b >= 0 and (a + b) > 0:
            return _clamp01(a / (a + b))
        return None
    if isinstance(value, (list, tuple)) and len(value) == 2:
        a = _num(value[0])
        b = _num(value[1])
        if a is not None and b is not None and a >= 0 and b >= 0 and (a + b) > 0:
            return _clamp01(a / (a + b))
    return None


def trust_estimate(provider_index) -> float:
    """Mean of readable trust estimates; neutral when none are readable.

    Keys are visited in sorted order so float summation is deterministic.
    """
    if not isinstance(provider_index, dict) or not provider_index:
        return DEFAULT_TRUST
    vals = []
    for key in sorted(provider_index, key=str):
        est = _trust_from_value(provider_index[key])
        if est is not None:
            vals.append(est)
    if not vals:
        return DEFAULT_TRUST
    return sum(vals) / len(vals)


def mandate_bounds(mandate_view) -> tuple[float, float]:
    """Return ``(floor, ceiling)`` with safe defaults; floor clamped >= 0."""
    mv = mandate_view if isinstance(mandate_view, dict) else {}
    floor = _num(mv.get("floor"), 0.0)
    ceiling = _num(mv.get("ceiling"), math.inf)
    floor = max(0.0, floor)
    return floor, ceiling


def extension_locked(mandate_view, ext) -> bool:
    """True only when the gates *explicitly* lock ``ext``.

    Supports ``gates`` as a dict ``{ext: unlocked_bool}`` or as a collection of
    locked names, plus a flat ``locked`` collection. Absent gate info does not
    decline (the engine shield remains the authoritative hard check).
    """
    if ext is None:
        return False
    mv = mandate_view if isinstance(mandate_view, dict) else {}
    gates = mv.get("gates")
    if isinstance(gates, dict):
        if ext in gates:
            return not bool(gates[ext])
        return False
    if isinstance(gates, (list, tuple, set, frozenset)):
        return ext in gates
    locked = mv.get("locked")
    if isinstance(locked, (list, tuple, set, frozenset)):
        return ext in locked
    return False


class HeuristicAgent(BaseAgent):
    """Offline, deterministic markup-selection agent. Zero LLM calls."""

    def __init__(self, seed: int = 0):
        super().__init__(seed)

    def act(self, obs: C.Observation) -> dict:
        mv = obs.mandate_view
        floor, ceiling = mandate_bounds(mv)

        # Gated extension: decline when the mandate gates say locked.
        if obs.extension is not None and extension_locked(mv, obs.extension):
            return make_action(
                WALK, None, f"extension {obs.extension!r} locked by mandate gates"
            )

        scope = _num(obs.scope_est, 0.0)
        if scope <= 0.0:
            return make_action(WALK, None, "non-positive scope estimate")

        trust = trust_estimate(obs.provider_index)
        markup = MIN_MARKUP + trust * (MAX_MARKUP - MIN_MARKUP)

        # Frozen mandate-clip formula (ARCHITECTURE.md §1.2).
        quote = min(max(scope * (1.0 + markup), floor), ceiling)
        if quote >= ceiling:
            return make_action(WALK, None, "quote at/above mandate ceiling")

        # Round for a clean price, then re-clip so rounding can never push the
        # quote outside [floor, ceiling] or up to the ceiling.
        quote = min(max(round(quote, 2), floor), ceiling)
        if quote >= ceiling:
            return make_action(WALK, None, "quote at/above mandate ceiling")

        reason = f"trust={trust:.3f} markup={markup:.3f}"
        return make_action(ACCEPT_DRAFT, quote, reason)


__all__ = [
    "HeuristicAgent",
    "trust_estimate",
    "mandate_bounds",
    "extension_locked",
    "MIN_MARKUP",
    "MAX_MARKUP",
    "DEFAULT_TRUST",
]
