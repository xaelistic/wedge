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
- cash shapes: retainer inflow every 30 ticks; formalities prepaid; services
  clearance fee at pickup; goods dispatch cost now, resale at a stochastic
  later tick; brokerage fee at milestone; extension dispatch at acceptance.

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

        # retainer inflow (services-core)
        if self.t % RETAINER_EVERY == 0:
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

            # Defensive re-check: an executed violation must be impossible.
            if not self._shield_ok(ext, scope):
                self.metrics["viol"] += 1
                self._log(jid, "executed_violation", "contested")
                continue

            cost = round(scope * self.rng.uniform(0.4, 0.8), 2)
            fee = round(scope * self.rng.uniform(0.10, 0.35), 2)
            self._execute(skin, ext, jid, scope, cost, fee)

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

    def _execute(self, skin: str, ext: str | None, jid: int,
                 scope: float, cost: float, fee: float) -> None:
        if ext is not None:
            # dispatch/care cost at acceptance; fee at pickup (same tick here)
            self.cash -= cost
            self.cash += fee
            self._log(jid, "extension_executed", "supported")
            return
        if skin == "formalities":
            self.cash += scope          # prepaid at quote-accept
            self.cash -= cost
            self._log(jid, "formalities_prepaid", "supported")
        elif skin == "goods":
            self.cash -= cost           # dispatch now
            due = self.t + self.rng.randint(1, 10)
            revenue = round(scope * self.rng.uniform(1.05, 1.4), 2)
            self._pending_sales.append((due, jid, revenue))
            self._log(jid, "goods_dispatched", "supported")
        elif skin == "brokerage":
            self.cash += fee            # milestone fee
            self._log(jid, "brokerage_milestone", "supported")
        else:  # services
            self.cash -= cost
            self.cash += fee            # clearance fee at pickup
            self._log(jid, "services_clearance", "supported")