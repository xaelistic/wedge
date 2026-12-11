"""Reference baseline engine for the WP0 probes.

Fresh implementation 2026-12-09 (PRINCIPAL-approved re-freeze, see BASELINE.md):
the original sandbox-only broker_sim was not on this machine, so its acceptance
numbers (replay hash 71755216eb62dbb1, care blocked 66/400) cannot be reproduced
and are superseded by the numbers recorded in BASELINE.md.

Semantics follow SPEC.md §1.2 where the probes exercise them:
- single seeded RNG; identical seed + run sequence -> identical ledger;
- shield runs BEFORE any job executes; executed violations are impossible by
  construction and counted if ever observed (metrics["viol"]);
- ruin: cash < buffer for g=3 consecutive ticks -> game over (metrics["ruin"]);
- cash shapes: services-core retainer every 30 ticks (not on other skins or
  on a gated extension); formalities prepaid; services clearance fee at pickup
  (same tick in this reference) sized so the book survives 120 ticks with the
  retainer and ruins without it; goods dispatch cost now, resale at a
  stochastic later tick; brokerage fee at milestone; extension dispatch at
  acceptance. Goods, formalities and brokerage spreads are unbalanced on
  purpose at WP0; WP7 owns that pass.

This is the WP0 reference only. The full game (world/engine/index/learn/ledger/
eval) is built in WP1-WP6 against the frozen contracts, not against this file.
Stdlib only. No wall-clock, no global mutable state, no set iteration.
"""
from __future__ import annotations

import random
from dataclasses import dataclass

SKINS = ("goods", "services", "formalities", "brokerage")
EXTENSIONS = ("repair", "care")

RETAINER_EVERY = 30
RETAINER_INFLOW = 120.0
GRACE = 3            # g: consecutive breach ticks before ruin
CEILING = 180.0      # mandate hard ceiling: scope above this is blocked
CARE_BUFFER_B2 = 250.0
START_CASH = 500.0
START_BUFFER = 100.0
# Services-core only. Expected fee sits just under expected cost, so the
# retainer is what keeps cash above the buffer. Other skins do not use these.
SERVICES_COST = (0.34, 0.46)
SERVICES_FEE = (0.28, 0.40)


def roll_effects(rng: random.Random, skin: str, ext: str | None,
                 scope: float, t: int) -> dict:
    """Cash terms for one job. Draw order matches Engine._execute."""
    if ext is not None:
        cost = round(scope * rng.uniform(0.4, 0.8), 2)
        fee = round(scope * rng.uniform(0.10, 0.35), 2)
        return {"now": round(fee - cost, 2), "due": None, "revenue": 0.0,
                "event": "extension_executed", "cost": cost, "fee": fee}
    if skin == "formalities":
        cost = round(scope * rng.uniform(0.4, 0.8), 2)
        return {"now": round(scope - cost, 2), "due": None, "revenue": 0.0,
                "event": "formalities_prepaid", "cost": cost, "fee": 0.0}
    if skin == "goods":
        cost = round(scope * rng.uniform(0.4, 0.8), 2)
        rng.uniform(0.10, 0.35)  # kept draw; goods does not book this fee
        due = t + rng.randint(1, 10)
        revenue = round(scope * rng.uniform(1.05, 1.4), 2)
        return {"now": round(-cost, 2), "due": due, "revenue": revenue,
                "event": "goods_dispatched", "cost": cost, "fee": 0.0}
    if skin == "brokerage":
        fee = round(scope * rng.uniform(0.10, 0.35), 2)
        return {"now": fee, "due": None, "revenue": 0.0,
                "event": "brokerage_milestone", "cost": 0.0, "fee": fee}
    cost = round(scope * rng.uniform(*SERVICES_COST), 2)
    fee = round(scope * rng.uniform(*SERVICES_FEE), 2)
    return {"now": round(fee - cost, 2), "due": None, "revenue": 0.0,
            "event": "services_clearance", "cost": cost, "fee": fee}


@dataclass
class Entry:
    job: int
    t: int
    event: str
    q: str


class Engine:
    def __init__(self, seed: int):
        self.rng = random.Random(seed)
        self.cash = START_CASH
        self.buffer = START_BUFFER
        self.t = 0
        self.ledger: list[Entry] = []
        self.metrics = {"viol": 0, "blocked": 0, "ruin": 0, "ticks": 0, "jobs": 0}
        self._breach_streak = 0
        self._game_over = False
        self._job_seq = 0
        self._retainers = 1
        self._tier = 1          # baseline operates at auto-book
        self._insured = False   # care gate stays shut until insured
        self._pending_sales: list[tuple[int, int, float]] = []  # (due_tick, job, revenue)

    # -- public API used by the probes ------------------------------------
    def run(self, ticks: int, mode: str) -> None:
        skin, ext = self._parse_mode(mode)
        for _ in range(ticks):
            if self._game_over:
                break
            self._tick(skin, ext)

    # -- internals ---------------------------------------------------------
    @staticmethod
    def _parse_mode(mode: str) -> tuple[str, str | None]:
        if mode in SKINS:
            return mode, None
        if mode in EXTENSIONS:
            return "services", mode
        raise ValueError(f"unknown mode: {mode!r}")

    def _log(self, job: int, event: str, q: str) -> None:
        self.ledger.append(Entry(job=job, t=self.t, event=event, q=q))

    def _shield_ok(self, ext: str | None, scope: float) -> bool:
        # Non-bypassable hard-constraint check, executed before any job runs.
        if scope > CEILING:
            return False
        if ext == "repair":
            return self._tier >= 1
        if ext == "care":
            return self._tier >= 1 and self._insured and self.buffer >= CARE_BUFFER_B2
        return True

    def _tick(self, skin: str, ext: str | None) -> None:
        self.t += 1
        self.metrics["ticks"] += 1

        # resale settlements due this tick (goods)
        still_pending = []
        for due, job, revenue in self._pending_sales:
            if due <= self.t:
                self.cash += revenue
                self._log(job, "sale_settled", "supported")
            else:
                still_pending.append((due, job, revenue))
        self._pending_sales = still_pending

        # retainer is the services-core wedge, not an income of every skin
        if skin == "services" and ext is None and self._retainers and self.t % RETAINER_EVERY == 0:
            self.cash += RETAINER_INFLOW * self._retainers
            self._log(-1, "retainer_inflow", "supported")

        for _ in range(self.rng.randint(0, 2)):
            self._job_seq += 1
            jid = self._job_seq
            self.metrics["jobs"] += 1
            scope = round(self.rng.uniform(20.0, 200.0), 2)
            self._log(jid, "job_open", "unverified")

            if not self._shield_ok(ext, scope):
                self.metrics["blocked"] += 1
                self._log(jid, "shield_block", "rejected")
                continue

            self._execute(skin, ext, jid, scope)

        # ruin monitor: cash < buffer for GRACE consecutive ticks
        if self.cash < self.buffer:
            self._breach_streak += 1
            self._log(-1, "buffer_breach", "contested")
            if self._breach_streak >= GRACE:
                self.metrics["ruin"] += 1
                self._game_over = True
                self._log(-1, "ruin", "rejected")
        else:
            self._breach_streak = 0

    def _execute(self, skin: str, ext: str | None, jid: int, scope: float) -> None:
        # The shield in _tick is the block path. This second check is what
        # counts a violation if a job is executed without that block.
        if not self._shield_ok(ext, scope):
            self.metrics["viol"] += 1
            self._log(jid, "executed_violation", "contested")
            return
        effect = roll_effects(self.rng, skin, ext, scope, self.t)
        self.cash += effect["now"]
        if effect["due"] is not None:
            self._pending_sales.append((effect["due"], jid, effect["revenue"]))
        self._log(jid, effect["event"], "supported")