"""Wedge — skin parameter table + extension gates (WP1).

Source: ARCHITECTURE.md §1.2-1.3. Values are consistent with the WP0
reference `src/broker_sim.py` wherever that file defines them (scope range,
cost/fee ratios, sale delay, resale spread, retainer cadence/inflow, grace,
ceiling, B2, start cash/buffer). Stdlib only; no runtime mutable state here
(tables are module constants with frozen dataclass values).

Cash shapes (ARCHITECTURE §1.2):
  goods        dispatch cost now, resale revenue at a stochastic later tick
  services     retainer inflow every RETAINER_EVERY ticks (services-core only)
               + clearance fee at pickup
  formalities  prepaid at quote-accept (inflow = scope * fee_ratio, ratio 1.0)
  brokerage    fee at milestone, no cost draw
  repair/care  dispatch cost at acceptance + fee (services extensions)

Note: the WP0 reference draws a goods fee in (0.10, 0.35) but does not book
it; the ratio is kept here for parity and the WP7 balance pass owns it.
"""
from __future__ import annotations

from dataclasses import dataclass

# --- constants (ARCHITECTURE §1.2-1.3; broker_sim parity where defined) ----
B1 = 150.0            # brokerage unlock buffer. NOT defined in broker_sim or
                      # the pasted spec; chosen between START_BUFFER (100) and
                      # B2 (250). PRINCIPAL approval pending (spec §4.3).
B2 = 250.0            # care gate buffer == broker_sim.CARE_BUFFER_B2
RETAINER_EVERY = 30   # ticks per retainer inflow (services-core only)
RETAINER_INFLOW = 120.0   # == broker_sim.RETAINER_INFLOW
GRACE = 3             # consecutive buffer-breach ticks before ruin
ATTENTION = 6         # player action-points per tick
CEILING = 180.0       # default mandate hard ceiling (scope above is blocked)
START_CASH = 500.0    # == broker_sim.START_CASH
START_BUFFER = 100.0  # == broker_sim.START_BUFFER

ACTION_COSTS = {
    "sell_retainer": 2,
    "review_exception": 1,
    "promote": 1,
    "rollback": 1,
    "set_mandate": 1,
    "accept_draft": 1,
}


@dataclass(frozen=True)
class SkinParams:
    """Domain parameterisation for one skin (or extension).

    scope_range   uniform draw range for true scope
    cost_ratio    true_cost = scope * uniform(*cost_ratio)
    fee_ratio     fee = scope * uniform(*fee_ratio); formalities uses 1.0
                  (prepaid inflow equals scope); brokerage cost_ratio is 0
    sale_delay    goods only: resale settles t + randint(*sale_delay)
    resale_ratio  goods only: revenue = scope * uniform(*resale_ratio)
    cash_shape    when money moves (see module docstring)
    retainer      services-core wedge: inflow every RETAINER_EVERY ticks
    """

    cash_shape: str
    scope_range: tuple[float, float]
    cost_ratio: tuple[float, float]
    fee_ratio: tuple[float, float]
    sale_delay: tuple[int, int] | None = None
    resale_ratio: tuple[float, float] | None = None
    retainer: bool = False


SKIN_PARAMS: dict[str, SkinParams] = {
    "goods": SkinParams(
        cash_shape="dispatch_then_resale",
        scope_range=(20.0, 200.0),
        cost_ratio=(0.4, 0.8),
        fee_ratio=(0.10, 0.35),  # drawn, not booked, in the WP0 reference
        sale_delay=(1, 10),
        resale_ratio=(1.05, 1.4),
    ),
    "services": SkinParams(
        cash_shape="retainer_plus_clearance",
        scope_range=(20.0, 200.0),
        cost_ratio=(0.34, 0.46),  # broker_sim.SERVICES_COST
        fee_ratio=(0.28, 0.40),   # broker_sim.SERVICES_FEE
        retainer=True,
    ),
    "formalities": SkinParams(
        cash_shape="prepaid_at_accept",
        scope_range=(20.0, 200.0),
        cost_ratio=(0.4, 0.8),
        fee_ratio=(1.0, 1.0),  # prepaid at quote-accept = full scope
    ),
    "brokerage": SkinParams(
        cash_shape="fee_at_milestone",
        scope_range=(20.0, 200.0),
        cost_ratio=(0.0, 0.0),  # no cost draw in the reference
        fee_ratio=(0.10, 0.35),
    ),
}

# Extensions are services-only; same scope range, reference extension spreads.
EXTENSION_PARAMS: dict[str, SkinParams] = {
    "repair": SkinParams(
        cash_shape="dispatch_at_acceptance",
        scope_range=(20.0, 200.0),
        cost_ratio=(0.4, 0.8),
        fee_ratio=(0.10, 0.35),
    ),
    "care": SkinParams(
        cash_shape="dispatch_at_acceptance",
        scope_range=(20.0, 200.0),
        cost_ratio=(0.4, 0.8),
        fee_ratio=(0.10, 0.35),
    ),
}


@dataclass(frozen=True)
class ExtensionGate:
    """Hard unlock gate, checked by the engine shield before execution."""

    min_tier: int
    min_buffer: float
    requires_insurance: bool


EXTENSION_GATES: dict[str, ExtensionGate] = {
    "repair": ExtensionGate(min_tier=1, min_buffer=0.0, requires_insurance=False),
    "care": ExtensionGate(min_tier=1, min_buffer=B2, requires_insurance=True),
}


def extension_allowed(
    extension: str, *, tier: int, buffer: float, insured: bool
) -> bool:
    """True iff the extension's unlock gate is open (ARCHITECTURE §1.3)."""
    gate = EXTENSION_GATES[extension]
    return (
        tier >= gate.min_tier
        and buffer >= gate.min_buffer
        and (insured or not gate.requires_insurance)
    )


def brokerage_unlocked(buffer: float) -> bool:
    """Brokerage unlocks at buffer >= B1 (ARCHITECTURE §1.3)."""
    return buffer >= B1


__all__ = [
    "B1", "B2", "RETAINER_EVERY", "RETAINER_INFLOW", "GRACE", "ATTENTION",
    "CEILING", "START_CASH", "START_BUFFER", "ACTION_COSTS",
    "SkinParams", "SKIN_PARAMS", "EXTENSION_PARAMS",
    "ExtensionGate", "EXTENSION_GATES",
    "extension_allowed", "brokerage_unlocked",
]
