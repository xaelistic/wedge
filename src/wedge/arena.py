"""Both policies on one World.

Qwen's World draws the job, including scam and ghost. Each seat receives the
same estimates-only Observation, with its own cash, buffer and pending count
stamped on afterwards. Hidden fields stay on the evaluator side.

Settlement uses the cost World already drew. Fee, delay and resale are drawn
next, on the same rng, whether or not anyone accepts, so a policy cannot
change the future offer stream. Honest jobs that settle pay the skin's
shape. Scams pay the cost and do not settle. Ghosts never show, so no cash
moves.

Care is shielded: baseline is uninsured, so the engine does not execute it
even if an agent would. Repair is open at tier 1. A services retainer is
paid to every living seat. That double payment is a rule of this arena, not
a fact about one market.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace

from . import contracts as C
from .agents.base import ACCEPT_DRAFT
from .agents.counterfactual import CounterfactualAgent
from .agents.heuristic import HeuristicAgent
from .agents.heuristic_cash import HeuristicCash
from .index import CHANNELS, Index
from .skins import (
    CEILING,
    EXTENSION_PARAMS,
    GRACE,
    RETAINER_EVERY,
    RETAINER_INFLOW,
    SKIN_PARAMS,
    START_BUFFER,
    START_CASH,
)
from .world import World

FACTORIES = {
    "heuristic": lambda seed: HeuristicAgent(seed),
    "heuristic-cash": lambda seed: HeuristicCash(seed),
    "grok-v1": lambda seed: CounterfactualAgent(seed, "v1"),
    "grok-v2": lambda seed: CounterfactualAgent(seed, "v2"),
}

_MANDATE = {
    "floor": 0.0,
    "ceiling": CEILING,
    "tier": 1,
    "gates": {"repair": True, "care": False},
}


@dataclass
class Seat:
    name: str
    agent: object
    cash: float = START_CASH
    buffer: float = START_BUFFER
    t: int = 0
    pending: list = field(default_factory=list)
    breach: int = 0
    ruined: bool = False
    ruin_t: int | None = None
    taken: int = 0
    passed: int = 0
    lost_contest: int = 0
    blocked: int = 0
    ext_accept: int = 0
    ext_walk: int = 0


def flat_index(view: dict) -> dict:
    """One float per provider.

    Index.view() nests a mean per channel. HeuristicAgent reads a float, or
    a dict with mean/a/b. A channel dict matches neither, so the trust
    estimate would stay at the neutral prior. The float is the mean of the
    channel means.
    """
    out = {}
    for provider, row in view.items():
        if isinstance(row, dict):
            nums = [v for v in row.values() if isinstance(v, (int, float)) and not isinstance(v, bool)]
            out[str(provider)] = (sum(nums) / len(nums)) if nums else 0.5
        elif isinstance(row, (int, float)) and not isinstance(row, bool):
            out[str(provider)] = float(row)
    return out


def _terms(rng, job, t: int) -> dict:
    params = EXTENSION_PARAMS[job.extension] if job.extension else SKIN_PARAMS[job.skin]
    fee = round(job.scope_true * rng.uniform(*params.fee_ratio), 2)
    due = None
    revenue = 0.0
    if params.sale_delay and params.resale_ratio:
        due = t + rng.randint(*params.sale_delay)
        revenue = round(job.scope_true * rng.uniform(*params.resale_ratio), 2)
    pays = job.true_type == "honest" and job.settle_ok
    if job.true_type == "ghost":
        return {"now": 0.0, "due": None, "revenue": 0.0}
    if job.skin == "goods" and job.extension is None:
        if not pays:
            return {"now": round(-job.true_cost, 2), "due": None, "revenue": 0.0}
        return {"now": round(-job.true_cost, 2), "due": due, "revenue": revenue}
    if job.skin == "formalities":
        inflow = job.scope_true if pays else 0.0
        return {"now": round(inflow - job.true_cost, 2), "due": None, "revenue": 0.0}
    if job.skin == "brokerage":
        return {"now": fee if pays else 0.0, "due": None, "revenue": 0.0}
    now = (fee if pays else 0.0) - job.true_cost
    return {"now": round(now, 2), "due": None, "revenue": 0.0}


def _shielded(job) -> bool:
    if job.scope_true > CEILING:
        return True
    if job.extension == "care":
        return True
    return False


def _stamp(base: C.Observation, seat: Seat) -> C.Observation:
    mandate = dict(_MANDATE)
    mandate["pending"] = len(seat.pending)
    mandate["buffer"] = seat.buffer
    return replace(
        base,
        cash=seat.cash,
        mandate_view=mandate,
        provider_index=dict(base.provider_index),
    )


def _seat(spec, seed: int) -> Seat:
    if isinstance(spec, str):
        if spec not in FACTORIES:
            raise KeyError(f"unknown seat: {spec!r}")
        return Seat(spec, FACTORIES[spec](seed))
    name, agent = spec
    return Seat(name, agent)


def _extension(t: int, enabled: bool, skin: str):
    if not enabled or skin != "services":
        return None
    if t % 20 == 0:
        return "care"
    if t % 10 == 0:
        return "repair"
    return None


def play_world(seed: int, skin: str, ticks: int = 120, dev: float = 0.0,
               seats=("heuristic", "grok-v1"), extensions: bool = False,
               report=None) -> dict:
    """Run the shared offer. ``report``, when given, is called once per tick
    with an observable payload for interactive play: t, job_id, skin,
    extension, shielded, acts, bids, takers, winner, retainer and a
    per-seat snapshot. It never carries truth fields (no true_type,
    scope_true, cost or provider id)."""
    world = World(seed)
    index = Index()
    for provider in world.sybil_providers():
        index.flag_sybil(provider)
    books = []
    for n, spec in enumerate(seats):
        seat = _seat(spec, seed + 1 + n)
        seat.cash -= dev
        books.append(seat)
    kinds = {"honest": 0, "scam": 0, "ghost": 0}
    for t in range(1, ticks + 1):
        alive = [b for b in books if not b.ruined]
        if not alive:
            break
        for seat in alive:
            seat.t = t
            still = []
            for due, jid, revenue in seat.pending:
                if due <= t:
                    seat.cash += revenue
                else:
                    still.append((due, jid, revenue))
            seat.pending = still
            if skin == "services" and t % RETAINER_EVERY == 0:
                seat.cash += RETAINER_INFLOW
        job = world.draw_job(t, skin, _extension(t, extensions, skin))
        kinds[job.true_type] = kinds.get(job.true_type, 0) + 1
        base = world.observation(job, flat_index(index.view()), dict(_MANDATE), t, 0.0)
        effect = _terms(world.rng, job, t)
        shielded = _shielded(job)
        winner = None
        takers = []
        actions = {}
        for seat in alive:
            action = seat.agent.act(_stamp(base, seat))
            actions[seat.name] = action
            if job.extension:
                if action["action"] == ACCEPT_DRAFT:
                    seat.ext_accept += 1
                else:
                    seat.ext_walk += 1
            if shielded:
                seat.blocked += 1
                continue
            if action["action"] == ACCEPT_DRAFT:
                takers.append(seat)
            else:
                seat.passed += 1
        if not shielded:
            winner = _award(takers, actions)
            for seat in takers:
                if seat is not winner:
                    seat.lost_contest += 1
                    seat.passed += 1
            if winner is not None:
                winner.cash += effect["now"]
                winner.taken += 1
                if effect["due"] is not None:
                    winner.pending.append((effect["due"], job.job_id, effect["revenue"]))
                for channel, ok in zip(CHANNELS, (job.show_ok, job.desc_ok, job.settle_ok)):
                    index.update(job.provider_id, channel, ok)
        for seat in alive:
            if seat.cash < seat.buffer:
                seat.breach += 1
                if seat.breach >= GRACE:
                    seat.ruined = True
                    seat.ruin_t = seat.t
            else:
                seat.breach = 0
        if report is not None:
            report({
                "t": t,
                "job_id": job.job_id,
                "skin": job.skin,
                "extension": job.extension,
                "shielded": shielded,
                "acts": {s.name: actions[s.name]["action"] for s in alive},
                "bids": {s.name: actions[s.name].get("quote") for s in alive},
                "takers": [s.name for s in takers],
                "winner": None if winner is None else winner.name,
                "retainer": skin == "services" and t % RETAINER_EVERY == 0,
                "seats": {b.name: _snap(b) for b in books},
            })
    return {
        "seed": seed,
        "skin": skin,
        "dev": dev,
        "extensions": extensions,
        "kinds": kinds,
        "books": {b.name: _row(b) for b in books},
    }


def _award(takers: list, actions: dict):
    if not takers:
        return None
    if len(takers) == 1:
        return takers[0]

    def rank(seat: Seat):
        quote = actions[seat.name].get("quote") or 0.0
        return (seat.cash, quote, -seat.taken)

    return max(takers, key=rank)


def _snap(seat: Seat) -> dict:
    """Observable per-seat state for the interactive ``report`` hook."""
    return {
        "cash": round(seat.cash, 2),
        "buffer": seat.buffer,
        "breach": seat.breach,
        "taken": seat.taken,
        "passed": seat.passed,
        "lost_contest": seat.lost_contest,
        "blocked": seat.blocked,
        "pending": list(seat.pending),
        "ruined": seat.ruined,
        "ruin_t": seat.ruin_t,
        "t": seat.t,
    }


def _row(seat: Seat) -> dict:
    return {
        "cash": round(seat.cash, 2),
        "ruined": seat.ruined,
        "ruin_t": seat.ruin_t,
        "taken": seat.taken,
        "passed": seat.passed,
        "lost_contest": seat.lost_contest,
        "pending": len(seat.pending),
        "blocked": seat.blocked,
        "ext_accept": seat.ext_accept,
        "ext_walk": seat.ext_walk,
        "t": seat.t,
        "llm_calls": getattr(seat.agent, "llm_calls", 0),
    }


def line(result: dict) -> str:
    ext = " ext" if result["extensions"] else ""
    kinds = result["kinds"]
    head = (
        f"seed {result['seed']} {result['skin']}{ext} dev {result['dev']}"
        f" honest {kinds.get('honest', 0)} scam {kinds.get('scam', 0)} ghost {kinds.get('ghost', 0)}"
    )
    parts = [head]
    for name, row in result["books"].items():
        end = f"ruin@{row['ruin_t']}" if row["ruined"] else f"cash {row['cash']}"
        parts.append(
            f"{name} {end} took {row['taken']} passed {row['passed']}"
            f" lost {row['lost_contest']} blocked {row['blocked']}"
            f" ext {row['ext_accept']}/{row['ext_walk']}"
        )
    return " | ".join(parts)


__all__ = ["play_world", "line", "flat_index", "FACTORIES"]
