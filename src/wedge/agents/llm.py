"""WP5 — OPTIONAL flat-rate LLM adapter (disabled by default).

Budget rules (SPEC.md §4.4): flat-rate subscriptions only, capped calls per
epoch, no metered APIs. This module therefore contains **no network code and
no subprocess calls**. The only way to reach a model is an injected
``transport: callable(prompt) -> str``; the orchestrator may later wire a real
CLI transport under a flat-rate subscription. ``transport=None`` (the default)
means DISABLED: ``.act(obs)`` falls back to :class:`HeuristicAgent` behaviour
and counts zero LLM calls, so the game always completes offline.

Cap policy (documented choice): the per-epoch cap is hard. Once
``calls_this_epoch >= calls_per_epoch_cap``, further ``.act`` calls **fall
back to the heuristic** — they never raise and never exceed the cap.
``new_epoch()`` resets the epoch counter. A transport that raises is also
treated as a fallback, but the attempted call still counts against the cap
(conservative budgeting).

Firewall: :func:`build_prompt` serialises ONLY ``Observation`` fields, and as
defence-in-depth strips any ``true_*`` key from nested view dicts before
serialisation. Truth never enters a prompt.
"""
from __future__ import annotations

import json
import math
from dataclasses import asdict

from .. import contracts as C
from .base import ACCEPT_DRAFT, ACTIONS, WALK, BaseAgent, make_action
from .heuristic import HeuristicAgent, mandate_bounds

_INSTRUCTION = (
    "You are the wedge player-agent. Using ONLY the observation below, reply "
    "with a single JSON object and nothing else: "
    '{"action": <one of ' + json.dumps(list(ACTIONS)) + '>, '
    '"quote": <number or null>, "reason": <short string>}. '
    "Respect the mandate_view floor/ceiling; walk when the quote would reach "
    "the ceiling or an extension gate is locked."
)


def _strip_truth(value):
    """Recursively drop any ``true_*`` key (firewall defence-in-depth)."""
    if isinstance(value, dict):
        return {
            k: _strip_truth(v)
            for k, v in value.items()
            if not str(k).startswith("true_")
        }
    if isinstance(value, (list, tuple)):
        return [_strip_truth(v) for v in value]
    return value


def build_prompt(obs: C.Observation) -> str:
    """Deterministic prompt built ONLY from Observation fields (no truth)."""
    payload = _strip_truth(asdict(obs))
    return (
        _INSTRUCTION
        + "\nObservation (estimates only):\n"
        + json.dumps(payload, sort_keys=True, default=str)
    )


class LLMAdapter(BaseAgent):
    """Optional capped adapter around an injected flat-rate transport.

    Parameters
    ----------
    transport:
        ``callable(prompt: str) -> str`` or ``None``. ``None`` (default)
        disables the adapter entirely: heuristic fallback, zero LLM calls.
    calls_per_epoch_cap:
        Hard maximum transport calls per epoch (default 5, clamped >= 0).
        Exceeding the cap falls back to the heuristic; it never raises.
    seed:
        Seeds the internal RNG and the heuristic fallback (determinism).
    """

    def __init__(self, transport=None, calls_per_epoch_cap: int = 5, seed: int = 0):
        super().__init__(seed)
        if transport is not None and not callable(transport):
            raise TypeError("transport must be callable(prompt) -> str or None")
        self.transport = transport
        self.calls_per_epoch_cap = max(0, int(calls_per_epoch_cap))
        self._calls_this_epoch = 0
        self.llm_calls_total = 0
        self._fallback = HeuristicAgent(seed=seed)

    @property
    def enabled(self) -> bool:
        return self.transport is not None

    @property
    def calls_this_epoch(self) -> int:
        return self._calls_this_epoch

    def new_epoch(self) -> None:
        """Reset the per-epoch call counter (total counter is kept)."""
        self._calls_this_epoch = 0

    def act(self, obs: C.Observation) -> dict:
        if not self.enabled or self._calls_this_epoch >= self.calls_per_epoch_cap:
            return self._fallback.act(obs)

        prompt = build_prompt(obs)
        # Count the attempt BEFORE invoking: even a failing transport spends
        # budget, and the cap can never be exceeded.
        self._calls_this_epoch += 1
        self.llm_calls_total += 1
        self.llm_calls = self.llm_calls_total
        try:
            raw = self.transport(prompt)
        except Exception:
            return self._fallback.act(obs)

        parsed = self._parse(raw, obs)
        if parsed is None:
            return self._fallback.act(obs)
        return parsed

    def _parse(self, raw, obs: C.Observation):
        """Validate a transport reply into an action dict, or ``None``."""
        try:
            data = json.loads(raw) if isinstance(raw, str) else raw
        except (TypeError, ValueError):
            return None
        if not isinstance(data, dict):
            return None
        action = data.get("action")
        if action not in ACTIONS:
            return None
        quote = data.get("quote")
        if quote is not None:
            if isinstance(quote, bool):
                return None
            try:
                quote = float(quote)
            except (TypeError, ValueError):
                return None
            if not math.isfinite(quote):
                return None
        reason = str(data.get("reason", ""))

        if action == ACCEPT_DRAFT:
            if quote is None:
                return None  # an accept must carry a price
            # Never let a model quote escape the mandate bounds.
            floor, ceiling = mandate_bounds(obs.mandate_view)
            quote = min(max(quote, floor), ceiling)
            if quote >= ceiling:
                return make_action(WALK, None, "llm quote at/above mandate ceiling")
        return make_action(action, quote, reason)


__all__ = ["LLMAdapter", "build_prompt"]
