"""WP5 — interactive human seat (play mode, not a policy).

The human sees exactly what the AI seats see: one estimates-only
``contracts.Observation`` — scope estimate and uncertainty, index trust,
mandate bounds, own cash/buffer/pending count. Truth never crosses.

Commands at the prompt:
  a [price]   accept, quoting price (default: scope +5%, Grok's quick quote)
  <number>     accept, quoting that price
  w            walk away
  h            help
  q            quit the game

A quote does not change what a job pays — settlement is drawn by the world.
It only breaks cash ties in a contest, so quoting high both risks nothing
and gains nothing unless cash is level.

Stdlib only. Determinism: none claimed — this seat is a human at a prompt.
"""
from __future__ import annotations

import math

from .. import contracts as C
from .base import ACCEPT_DRAFT, WALK, BaseAgent, make_action
from .heuristic import mandate_bounds, trust_estimate

QUICK_MARKUP = 0.05  # bare "a" quotes scope_est * 1.05, like Grok's seats

HELP = (
    "a [price] accept (default 5% over scope) | <number> your own price |"
    " w walk | h help | q quit."
    " Your price does not change what the job pays - it only breaks cash"
    " ties when both seats accept."
)


class QuitGame(Exception):
    """The player left the game (typed q, or input closed)."""


class HumanAgent(BaseAgent):
    """Interactive seat: reads commands, returns the canonical action dict."""

    def __init__(self, seed: int = 0, inp=input, out=print):
        super().__init__(seed)
        self._inp = inp
        self._out = out

    def act(self, obs: C.Observation) -> dict:
        self._offer(obs)
        while True:
            try:
                raw = self._inp("> ").strip()
            except (EOFError, KeyboardInterrupt):
                raise QuitGame("input closed") from None
            if not raw:
                continue
            low = raw.lower()
            if low in ("q", "quit", "exit"):
                raise QuitGame("you left the game")
            if low in ("h", "help", "?"):
                self._out(f"  {HELP}")
                continue
            if low in ("w", "walk", "pass", "n", "no"):
                return make_action(WALK, None, "player walked")
            parts = raw.split()
            head = parts[0].lower()
            if head in ("a", "accept", "y", "yes", "take"):
                if len(parts) > 1:
                    quote = self._quote(parts[1])
                    if quote is None:
                        continue
                else:
                    quote = round(max(obs.scope_est, 0.0) * (1.0 + QUICK_MARKUP), 2)
                return make_action(ACCEPT_DRAFT, quote, "player accepted")
            quote = self._quote(parts[0])
            if quote is not None:
                return make_action(ACCEPT_DRAFT, quote, "player accepted")
            self._out(f"  did not understand {raw!r} - h for help")

    def _offer(self, obs: C.Observation) -> None:
        mv = obs.mandate_view or {}
        floor, ceiling = mandate_bounds(mv)
        gates = mv.get("gates") or {}
        ext = f" extension {obs.extension}" if obs.extension else ""
        self._out(
            f"[t{obs.t}] job {obs.job_id} {obs.skin}{ext}"
            f" | scope ~{obs.scope_est:.2f} +/-{obs.scope_unc:.2f}"
            f" | trust {trust_estimate(obs.provider_index):.2f}"
        )
        self._out(
            f"  your cash {obs.cash:.2f} | buffer {mv.get('buffer', 0):.2f}"
            f" | pending {mv.get('pending', 0)}"
            f" | floor {floor:.0f} ceiling {ceiling:.0f}"
            + (f" | gates {', '.join(f'{k}={v}' for k, v in sorted(gates.items()))}"
               if gates else "")
        )

    def _quote(self, text: str):
        try:
            value = float(text)
        except ValueError:
            self._out(f"  {text!r} is not a number")
            return None
        if not math.isfinite(value) or value < 0:
            self._out("  quote must be zero or more")
            return None
        return round(value, 2)


__all__ = ["HumanAgent", "QuitGame", "HELP", "QUICK_MARKUP"]
