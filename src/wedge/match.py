"""Head-to-head on one offer stream.

Qwen's book accepts every legal job. Grok's book uses the counterfactual
rules from the 2026-12-09 red team: do not step under the buffer, and do not
fund more than two unsettled goods jobs. Same roll_effects as broker_sim.
One offer per dispute, so a job taken by one player is gone for the other.

Tomorrow's keep-or-drop list is the GROK_RULES tuple. Nothing here edits the
frozen contracts.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field

from broker_sim import (
    CEILING,
    GRACE,
    RETAINER_EVERY,
    RETAINER_INFLOW,
    START_BUFFER,
    START_CASH,
    roll_effects,
)

GROK_RULES = (
    "refuse care and repair",
    "refuse a job whose cash this tick would sit under the buffer",
    "hold at most two unsettled goods jobs",
)


def qwen_accept(_view: dict) -> bool:
    return True


def grok_select(view: dict) -> bool:
    offer = view["offer"]
    if offer["ext"] in ("care", "repair"):
        return False
    if offer["skin"] == "goods" and view["pending"] >= 2:
        return False
    if view["cash"] + offer["now"] < view["buffer"]:
        return False
    return True


POLICIES = {
    "qwen": qwen_accept,
    "grok": grok_select,
}


@dataclass
class Book:
    name: str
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

    def view(self, offer: dict) -> dict:
        return {
            "name": self.name,
            "t": self.t,
            "cash": self.cash,
            "buffer": self.buffer,
            "pending": len(self.pending),
            "offer": offer,
        }


def _award(takers: list[Book], offer: dict) -> Book | None:
    if not takers:
        return None
    if len(takers) == 1:
        return takers[0]
    def rank(book: Book) -> tuple:
        return (book.cash + offer["now"], -book.taken)
    return max(takers, key=rank)


def play(seed: int, skin: str, ticks: int = 120, dev: float = 0.0,
         known_scopes: tuple[int, ...] = (), seats: tuple[str, ...] = ("qwen", "grok")) -> dict:
    rng = random.Random(seed)
    books = []
    for name in seats:
        book = Book(name)
        book.cash -= dev
        books.append(book)
    known = list(known_scopes)
    jid = 0
    while True:
        alive = [b for b in books if not b.ruined]
        if not alive:
            break
        t = max(b.t for b in books) + 1
        if t > ticks:
            break
        for book in alive:
            book.t = t
            still = []
            for due, job, revenue in book.pending:
                if due <= t:
                    book.cash += revenue
                else:
                    still.append((due, job, revenue))
            book.pending = still
            if skin == "services" and t % RETAINER_EVERY == 0:
                book.cash += RETAINER_INFLOW
        n = min(2, len(known)) if known else rng.randint(0, 2)
        for _ in range(n):
            if known:
                scope = float(known.pop(0))
                ext = None
                offer_skin = "goods"
            else:
                scope = round(rng.uniform(20.0, 200.0), 2)
                ext = None
                offer_skin = skin
            jid += 1
            legal = scope <= CEILING and ext != "care"
            effect = None
            if legal:
                effect = roll_effects(rng, offer_skin, ext, scope, t)
                effect["skin"] = offer_skin
                effect["ext"] = ext
                effect["scope"] = scope
                effect["jid"] = jid
            takers = []
            for book in alive:
                if book.ruined:
                    continue
                if not legal:
                    book.passed += 1
                    continue
                if POLICIES[book.name](book.view(effect)):
                    takers.append(book)
                else:
                    book.passed += 1
            winner = _award(takers, effect or {"now": 0.0})
            for book in takers:
                if book is not winner:
                    book.lost_contest += 1
                    book.passed += 1
            if winner is None or effect is None:
                continue
            winner.cash += effect["now"]
            winner.taken += 1
            if effect["due"] is not None:
                winner.pending.append((effect["due"], jid, effect["revenue"]))
        for book in alive:
            if book.cash < book.buffer:
                book.breach += 1
                if book.breach >= GRACE:
                    book.ruined = True
                    book.ruin_t = book.t
            else:
                book.breach = 0
    return {
        "seed": seed,
        "skin": skin,
        "dev": dev,
        "known": len(known_scopes),
        "books": {
            b.name: {
                "cash": round(b.cash, 2),
                "ruined": b.ruined,
                "ruin_t": b.ruin_t,
                "taken": b.taken,
                "passed": b.passed,
                "lost_contest": b.lost_contest,
                "pending": len(b.pending),
                "t": b.t,
            }
            for b in books
        },
    }


def line(result: dict) -> str:
    parts = [f"seed {result['seed']} {result['skin']} dev {result['dev']} known {result['known']}"]
    for name, row in result["books"].items():
        end = f"ruin@{row['ruin_t']}" if row["ruined"] else f"cash {row['cash']}"
        parts.append(f"{name} {end} took {row['taken']} passed {row['passed']} lost {row['lost_contest']}")
    return " | ".join(parts)
