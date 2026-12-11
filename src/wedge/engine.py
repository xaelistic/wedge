"""Wedge — engine FSM (WP2). Supersedes the WP0 reference ``src/broker_sim.py``.

Implements ``contracts.EngineAPI`` against the frozen contracts
(SHA-256 050d996b…d974). Stdlib only; zero LLM calls; no network; no wall-clock
in game logic; deterministic iteration order (dict insertion order + fixed
tuples, never set iteration).

Design decisions / documented deviations (WP2 brief + ARCHITECTURE §1.2-1.3,
red-team 2026-12-09):

* Single seed -> determinism. The engine owns ONE ``random.Random(seed)`` for
  every engine-side draw (arrivals, fees, pickup/sale delays, leak). The
  default ``world.World(seed)`` owns its own truth-side stream (WP1 design);
  both derive from the one ``seed`` argument, so identical seed + identical
  action script -> identical ledger and ``replay_hash``.
* Collaborators are duck-typed and injectable: ``world`` (.draw_job /
  .observation), ``index`` (.mean(provider, channel); .update/.flag_sybil used
  opportunistically), ``ledger`` (.append / .entries). When None, internal
  defaults are built (World(seed, config), Index(), Ledger() in-memory).
* Shield runs BEFORE any cash moves (acceptance included) and is
  non-bypassable: hard scope ceiling (skins.CEILING), extension gates
  (skins.extension_allowed), brokerage unlock (skins.brokerage_unlocked).
  ``set_mandate`` cannot mutate ``hard[]`` — the engine forces its canonical
  HARD tuple. A defensive post-shield re-check in ``_execute_job`` counts
  ``metrics["viol"]`` and moves no cash if an execution ever slips a hard
  constraint (mirrors broker_sim post-optimize); by construction it stays 0.
* Mandate clip exact: ``quote = min(max(scope_est*(1+markup), floor),
  ceiling)``; walk when ``quote >= ceiling`` (walk-at-ceiling). The agent's
  submitted quote is advisory — the engine always re-clips.
* Cash shapes (ARCHITECTURE §1.2):
    formalities  prepaid inflow (= scope) at quote-accept; cost at execution
    services     clearance settles NET (fee - cost) at the PICKUP tick — a
                 real delay clock (randint(*pickup_delay), default (1, 5)),
                 not the reference's same-tick pickup. Both cost and fee land
                 at pickup so the wedge stays feasible (expected fee just
                 under expected cost; the retainer carries the book).
    goods        dispatch cost at execution; resale revenue at a stochastic
                 later tick (t + randint(*sale_delay)). The goods fee draw is
                 consumed and discarded for WP0 parity (WP7 owns the balance).
    brokerage    fee at milestone (= execution tick); gated at buffer >= B1.
    extension    dispatch/care cost at acceptance; fee at execution.
    retainer     inflow every RETAINER_EVERY ticks ONLY for a services-core
                 book (skin == "services", no book extension) with no open
                 extension job and at least one retainer.
* Ruin: cash < buffer for GRACE (=3) consecutive ticks -> game_over, run
  halts, metrics["ruin"].
* Attention A = skins.ATTENTION (=6) per tick. Costs from skins.ACTION_COSTS;
  ``walk``/``submit`` are free (0). Overflow policy: REJECT (not queue) — an
  action that would exceed the remaining budget is rejected this tick and may
  be resubmitted next tick. Malformed / unknown actions are rejected safely
  (never raise out of ``tick``).
* Leak: go-direct hazard h(n) = h0*n/(n+k) after tenure n. Retention requires
  an ongoing guarantee G(t) > take_rate*price. Defaults (documented):
  G(t) = guarantee_factor*buffer (0.15*buffer), take_rate = 0.10,
  price = RETAINER_INFLOW (120) -> threshold 12, so buffer >= 80 retains;
  h0 = 0.05, k = 30. A thin buffer (S2) drops G below the threshold and the
  book leaks retainers. All four are tunable via ``params``.
* Rollback = compensating ledger entry (never deletion) + cash restore.
  ``learn.Rollback`` restores only bandit/archive posteriors, not cash, so its
  surface does not fit the cash-compensation requirement; the engine
  implements equivalent semantics directly: it reverses the job's accumulated
  cash delta, cancels its pending pickup/sale, and appends a ``rollback``
  entry with ``delta_ref=(job_id,)``. Original entries are untouched.
* ERI ledger: every entry is a ``contracts.LedgerEntry`` with q/tau/delta_ref/
  payload. ``replay_hash`` covers AMOUNTS, not just event names (red-team
  finding): SHA-256 over canonical JSON of (job_id, t, event, q, amount)
  tuples, amount = payload["amount"] (signed cash delta, 0.0 for non-cash
  events). Stable for same seed + same action script.
* Ground-truth firewall: ``dashboard()`` and ``observation()`` carry estimates
  only; no true_* value (scope_true / true_cost / true_type / provider
  reliability) crosses to the agent. The engine itself is on the truth side
  and reads Job truth for cash/settlement; only the Evaluator scores truth.
"""
from __future__ import annotations

import hashlib
import json
import random

from . import contracts as C
from . import skins as S
from .index import Index
from .ledger import Ledger
from .world import World

CHANNELS = ("show", "desc", "settle")

# Canonical hard constraints. Agents can never mutate these via set_mandate.
HARD: tuple = ("scope_ceiling", "extension_gates", "brokerage_unlock")

DEFAULT_MANDATE = C.Mandate(
    floor=0.0, ceiling=S.CEILING, hard=HARD, tier=1,
    walk=(), escalate=(), sig="wp2-default",
)

# Engine tuning defaults (overridable via the ``params`` constructor dict).
DEFAULT_PARAMS: dict = {
    "pickup_delay": (1, 5),     # services clearance pickup delay clock
    "leak_h0": 0.05,            # go-direct hazard numerator
    "leak_k": 30.0,             # go-direct hazard half-saturation
    "guarantee_factor": 0.15,   # G(t) = guarantee_factor * buffer
    "take_rate": 0.10,          # retention threshold = take_rate * price
}

# Action verbs the engine understands inside tick(). Costs come from
# skins.ACTION_COSTS; verbs absent there (walk, submit) are free.
_KNOWN_VERBS = (
    "sell_retainer", "review_exception", "promote", "rollback",
    "set_mandate", "accept_draft", "walk", "submit",
)


def clip_quote(scope_est: float, markup: float, floor: float,
               ceiling: float) -> float:
    """Frozen mandate-clip formula (ARCHITECTURE §1.2), exact."""
    return min(max(scope_est * (1.0 + markup), floor), ceiling)


def _is_num(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


class Engine:
    """Deterministic wedge FSM implementing contracts.EngineAPI."""

    def __init__(
        self,
        seed: int,
        skin: str = "services",
        extension: str | None = None,
        *,
        world=None,
        index=None,
        ledger=None,
        insured: bool = False,
        retainers: int = 1,
        markup: float = 0.10,
        config: dict | None = None,
        params: dict | None = None,
    ):
        if skin not in S.SKIN_PARAMS:
            raise ValueError(f"unknown skin: {skin!r}")
        if extension is not None:
            if skin != "services":
                raise ValueError("extensions are services-only")
            if extension not in S.EXTENSION_PARAMS:
                raise ValueError(f"unknown extension: {extension!r}")

        self.seed = seed
        self.rng = random.Random(seed)
        self.skin = skin
        self.extension = extension
        self.markup = float(markup)
        self.insured = bool(insured)

        self.world = world if world is not None else World(seed, config)
        self.index = index if index is not None else Index()
        self.ledger = ledger if ledger is not None else Ledger()

        self.params: dict = {**DEFAULT_PARAMS, **(params or {})}

        self.cash = S.START_CASH
        self.buffer = S.START_BUFFER
        self.t = 0
        self.mandate = DEFAULT_MANDATE
        self.metrics = {
            "viol": 0, "blocked": 0, "ruin": 0, "ticks": 0, "jobs": 0,
            "walks": 0, "leaks": 0, "attention_rejects": 0,
        }
        self._game_over = False
        self._breach_streak = 0
        self._attention_left = S.ATTENTION

        self._jobs: dict = {}        # job_id -> job record (truth side)
        self._drafts: list = []      # job_ids awaiting acceptance (tier 0)
        self._obs: dict = {}         # job_id -> contracts.Observation
        self._providers: dict = {}   # provider_id -> True (insertion order)
        self._pickups: list = []     # [due_tick, job_id, fee, cost]
        self._sales: list = []       # [due_tick, job_id, revenue]
        self._retainers: list = []   # {"id": int, "sold_t": int}
        self._retainer_seq = 0
        for _ in range(max(0, int(retainers))):
            self._sell_retainer()

        self._tick_entries: list = []

        # Sybil-flagged providers get w=0 on the index (WP3 semantics).
        if hasattr(self.world, "sybil_providers") and hasattr(self.index, "flag_sybil"):
            for pid in self.world.sybil_providers():
                self.index.flag_sybil(pid)

    # ------------------------------------------------------------------ #
    # EngineAPI                                                           #
    # ------------------------------------------------------------------ #
    def tick(self, actions: list) -> list:
        """Advance one day. Returns the LedgerEntries appended this tick."""
        if self._game_over:
            return []
        self._tick_entries = []
        self.t += 1
        self.metrics["ticks"] += 1
        self._attention_left = S.ATTENTION

        self._settle_due()
        self._pay_retainer()
        self._leak_roll()
        self._arrivals()
        self._run_actions(actions)
        self._ruin_monitor()
        return list(self._tick_entries)

    def submit(self, skin: str, extension: str | None = None) -> int:
        """Draw one job (truth via world), build its estimate observation,
        compute the clipped quote, and auto-process at tier >= 1."""
        job = self.world.draw_job(self.t, skin, extension)
        jid = job.job_id
        self.metrics["jobs"] += 1
        self._providers.setdefault(job.provider_id, True)

        obs = self.world.observation(
            job, self._index_view(), self._mandate_view(), self.t, self.cash
        )
        self._obs[jid] = obs
        quote = clip_quote(obs.scope_est, self.markup,
                           self.mandate.floor, self.mandate.ceiling)
        rec = {
            "job": job, "state": "draft", "quote": quote,
            "cash_delta": 0.0, "pickup": None, "sale": None,
        }
        self._jobs[jid] = rec
        self._log(jid, "submit", "unverified",
                  payload={"skin": skin, "extension": extension,
                           "scope_est": obs.scope_est, "quote": quote})
        self._log(jid, "index_estimate", "unverified",
                  payload={"provider": job.provider_id,
                           "p": self._mean(job.provider_id, "settle")})

        if quote >= self.mandate.ceiling:
            rec["state"] = "walked"
            self.metrics["walks"] += 1
            self._log(jid, "walk", "rejected", payload={"quote": quote})
            return jid

        if self.mandate.tier >= 1:
            self._book_job(jid)
        else:
            self._drafts.append(jid)
        return jid

    def set_mandate(self, m: C.Mandate) -> None:
        """Install a mandate. hard[] is forced to the canonical HARD tuple —
        agents cannot mutate hard constraints (ARCHITECTURE §1.2)."""
        if not isinstance(m, C.Mandate):
            raise TypeError("set_mandate expects a contracts.Mandate")
        if not (_is_num(m.floor) and _is_num(m.ceiling)):
            raise ValueError("mandate floor/ceiling must be numbers")
        if not (m.floor >= 0.0 and m.ceiling >= m.floor):
            raise ValueError("need 0 <= floor <= ceiling")
        if not isinstance(m.tier, int) or isinstance(m.tier, bool) or not 0 <= m.tier <= 2:
            raise ValueError("tier must be int in {0,1,2}")
        self.mandate = C.Mandate(
            floor=float(m.floor), ceiling=float(m.ceiling), hard=HARD,
            tier=m.tier, walk=tuple(m.walk), escalate=tuple(m.escalate),
            sig=str(m.sig),
        )
        self._log(-1, "set_mandate", "supported",
                  payload={"floor": self.mandate.floor,
                           "ceiling": self.mandate.ceiling,
                           "tier": self.mandate.tier})

    def set_buffer(self, b: float) -> None:
        if not _is_num(b) or b < 0:
            raise ValueError("buffer must be a non-negative number")
        self.buffer = float(b)
        self._log(-1, "set_buffer", "supported", payload={"buffer": self.buffer})

    def promote(self, sid: int) -> None:
        """Promote a draft job sid to booked+executed (shield first)."""
        if not isinstance(sid, int) or isinstance(sid, bool):
            self._log(-1, "promote_rejected", "rejected", payload={"sid": sid})
            return
        rec = self._jobs.get(sid)
        if rec is None or rec["state"] != "draft":
            self._log(sid, "promote_rejected", "rejected",
                      payload={"reason": "not a draft"})
            return
        self._book_job(sid)

    def rollback(self, sid: int) -> None:
        """Compensating-entry rollback: reverse the job's cash delta, cancel
        its pending pickup/sale, append a rollback entry (never delete)."""
        if not isinstance(sid, int) or isinstance(sid, bool):
            self._log(-1, "rollback_rejected", "rejected", payload={"sid": sid})
            return
        rec = self._jobs.get(sid)
        if rec is None or rec["state"] not in ("executed", "blocked", "walked"):
            self._log(sid, "rollback_rejected", "rejected",
                      payload={"reason": "nothing to roll back"})
            return
        delta = rec["cash_delta"]
        self.cash = round(self.cash - delta, 2)
        self._pickups = [p for p in self._pickups if p[1] != sid]
        self._sales = [s for s in self._sales if s[1] != sid]
        rec["state"] = "rolled_back"
        rec["cash_delta"] = 0.0
        entry = C.LedgerEntry(
            job_id=sid, t=self.t, event="rollback", q="supported",
            tau={"src": "wedge.engine", "sid": sid},
            delta_ref=(sid,),
            payload={"kind": "compensating", "amount": round(-delta, 2),
                     "restored": ["cash", "pending"]},
        )
        self._append(entry)

    def dashboard(self) -> dict:
        """Estimates-only player view (ground-truth firewall)."""
        return {
            "t": self.t,
            "cash": round(self.cash, 2),
            "buffer": self.buffer,
            "game_over": self._game_over,
            "retainers": len(self._retainers),
            "retainer_inflow_est": len(self._retainers) * S.RETAINER_INFLOW,
            "pending_pickups": len(self._pickups),
            "pending_sales": len(self._sales),
            "pending_revenue_est": round(sum(s[2] for s in self._sales), 2),
            "attention_left": self._attention_left,
            "metrics": dict(self.metrics),
            "mandate": self._mandate_view(),
            "index": self._index_view(),
        }

    def replay_hash(self) -> str:
        """SHA-256 over (job_id, t, event, q, amount) — covers amounts, not
        just event names (red-team finding). Stable for same seed + script."""
        rows = [
            (e.job_id, e.t, e.event, e.q, float(e.payload.get("amount", 0.0)))
            for e in self.ledger.entries()
        ]
        return hashlib.sha256(json.dumps(rows).encode()).hexdigest()

    # ------------------------------------------------------------------ #
    # Agent-facing estimate access (firewall)                             #
    # ------------------------------------------------------------------ #
    def observation(self, job_id: int) -> C.Observation | None:
        return self._obs.get(job_id)

    def drafts(self) -> list:
        return list(self._drafts)

    # ------------------------------------------------------------------ #
    # Internals                                                           #
    # ------------------------------------------------------------------ #
    def _drop_draft(self, jid: int) -> None:
        if jid in self._drafts:
            self._drafts.remove(jid)

    def _mean(self, provider, channel) -> float:
        return float(self.index.mean(provider, channel))

    def _index_view(self) -> dict:
        view: dict = {}
        for pid in self._providers:
            view[pid] = {ch: self._mean(pid, ch) for ch in CHANNELS}
        return view

    def _mandate_view(self) -> dict:
        return {
            "floor": self.mandate.floor,
            "ceiling": self.mandate.ceiling,
            "tier": self.mandate.tier,
            "gates": {
                ext: S.extension_allowed(
                    ext, tier=self.mandate.tier, buffer=self.buffer,
                    insured=self.insured)
                for ext in S.EXTENSION_PARAMS
            },
            "brokerage_unlocked": S.brokerage_unlocked(self.buffer),
        }

    def _append(self, entry: C.LedgerEntry) -> None:
        self.ledger.append(entry)
        self._tick_entries.append(entry)

    def _log(self, job_id: int, event: str, q: str, amount: float = 0.0,
             payload: dict | None = None, delta_ref: tuple = ()) -> None:
        pay = dict(payload) if payload is not None else {}
        if amount:
            pay["amount"] = round(amount, 2)
            rec = self._jobs.get(job_id)
            if rec is not None and rec["state"] != "rolled_back":
                rec["cash_delta"] = round(rec["cash_delta"] + amount, 2)
        entry = C.LedgerEntry(
            job_id=job_id, t=self.t, event=event, q=q,
            tau={"src": "wedge.engine", "t": self.t},
            delta_ref=delta_ref, payload=pay,
        )
        self._append(entry)

    def _shield_ok(self, job) -> bool:
        """Non-bypassable hard-constraint check (truth side)."""
        if job.scope_true > S.CEILING:
            return False
        if job.extension is not None:
            return S.extension_allowed(
                job.extension, tier=self.mandate.tier, buffer=self.buffer,
                insured=self.insured)
        if job.skin == "brokerage":
            return S.brokerage_unlocked(self.buffer)
        return True

    def _book_job(self, jid: int) -> None:
        """Shield FIRST, then acceptance cash, then execution. No cash moves
        for a shield-blocked job."""
        rec = self._jobs[jid]
        self._drop_draft(jid)
        job = rec["job"]
        if not self._shield_ok(job):
            rec["state"] = "blocked"
            self.metrics["blocked"] += 1
            self._log(jid, "shield_block", "rejected",
                      payload={"scope_est": self._obs[jid].scope_est})
            return
        self._log(jid, "quote_accept", "supported", payload={"quote": rec["quote"]})
        self._accept_cash(rec)
        self._execute_job(rec)

    def _accept_cash(self, rec: dict) -> None:
        job = rec["job"]
        jid = job.job_id
        if job.extension is not None:
            self.cash = round(self.cash - job.true_cost, 2)
            self._log(jid, "extension_dispatch", "supported", amount=-job.true_cost)
        elif job.skin == "formalities":
            self.cash = round(self.cash + job.scope_true, 2)
            self._log(jid, "formalities_prepaid", "supported", amount=job.scope_true)

    def _execute_job(self, rec: dict) -> None:
        job = rec["job"]
        jid = job.job_id
        # Defensive post-shield re-check: counts a violation, moves no cash.
        if not self._shield_ok(job):
            self.metrics["viol"] += 1
            self._log(jid, "executed_violation", "contested")
            return
        rec["state"] = "executed"
        self._update_index(job)
        params = (S.EXTENSION_PARAMS[job.extension] if job.extension
                  else S.SKIN_PARAMS[job.skin])

        if job.extension is not None:
            fee = round(job.scope_true * self.rng.uniform(*params.fee_ratio), 2)
            self.cash = round(self.cash + fee, 2)
            self._log(jid, "extension_executed", "supported", amount=fee)
        elif job.skin == "formalities":
            self.cash = round(self.cash - job.true_cost, 2)
            self._log(jid, "formalities_cost", "supported", amount=-job.true_cost)
        elif job.skin == "goods":
            self.cash = round(self.cash - job.true_cost, 2)
            self._log(jid, "goods_dispatched", "supported", amount=-job.true_cost)
            self.rng.uniform(*params.fee_ratio)  # kept draw, not booked (WP0 parity)
            due = self.t + self.rng.randint(*params.sale_delay)
            revenue = round(job.scope_true * self.rng.uniform(*params.resale_ratio), 2)
            rec["sale"] = (due, revenue)
            self._sales.append([due, jid, revenue])
        elif job.skin == "brokerage":
            fee = round(job.scope_true * self.rng.uniform(*params.fee_ratio), 2)
            self.cash = round(self.cash + fee, 2)
            self._log(jid, "brokerage_milestone", "supported", amount=fee)
        else:  # services-core: clearance settles net at the pickup tick
            fee = round(job.scope_true * self.rng.uniform(*params.fee_ratio), 2)
            lo, hi = self.params["pickup_delay"]
            due = self.t + self.rng.randint(int(lo), int(hi))
            rec["pickup"] = (due, fee, job.true_cost)
            self._pickups.append([due, jid, fee, job.true_cost])
            self._log(jid, "services_booked", "supported",
                      payload={"pickup_due": due, "fee": fee})

    def _update_index(self, job) -> None:
        if hasattr(self.index, "update"):
            self.index.update(job.provider_id, "show", job.show_ok)
            self.index.update(job.provider_id, "desc", job.desc_ok)
            self.index.update(job.provider_id, "settle", job.settle_ok)

    def _settle_due(self) -> None:
        still = []
        for due, jid, fee, cost in self._pickups:
            if due <= self.t:
                self.cash = round(self.cash - cost, 2)
                self._log(jid, "clearance_cost", "supported", amount=-cost)
                self.cash = round(self.cash + fee, 2)
                self._log(jid, "clearance_fee", "supported", amount=fee,
                          payload={"pickup_t": self.t})
            else:
                still.append([due, jid, fee, cost])
        self._pickups = still
        still = []
        for due, jid, revenue in self._sales:
            if due <= self.t:
                self.cash = round(self.cash + revenue, 2)
                self._log(jid, "sale_settled", "supported", amount=revenue)
            else:
                still.append([due, jid, revenue])
        self._sales = still

    def _extension_open(self) -> bool:
        # An extension job is "running" while it is an open draft; extension
        # cash settles at acceptance/execution (no pending pickup/sale), so
        # only drafts need scanning. Bounded by the draft list, not all jobs.
        for jid in self._drafts:
            rec = self._jobs.get(jid)
            if rec is not None and rec["job"].extension is not None:
                return True
        return False

    def _pay_retainer(self) -> None:
        if (self.skin == "services" and self.extension is None
                and self._retainers and not self._extension_open()
                and self.t % S.RETAINER_EVERY == 0):
            inflow = S.RETAINER_INFLOW * len(self._retainers)
            self.cash = round(self.cash + inflow, 2)
            self._log(-1, "retainer_inflow", "supported", amount=inflow,
                      payload={"retainers": len(self._retainers)})

    def _leak_roll(self) -> None:
        price = S.RETAINER_INFLOW
        guarantee = self.params["guarantee_factor"] * self.buffer
        if guarantee > self.params["take_rate"] * price:
            return  # retention holds; no go-direct hazard
        h0 = self.params["leak_h0"]
        k = self.params["leak_k"]
        kept = []
        for r in self._retainers:
            n = self.t - r["sold_t"]
            h = h0 * n / (n + k) if (n + k) > 0 else 0.0
            if n > 0 and self.rng.random() < h:
                self.metrics["leaks"] += 1
                self._log(-1, "retainer_leak", "contested",
                          payload={"retainer_id": r["id"], "tenure": n})
            else:
                kept.append(r)
        self._retainers = kept

    def _sell_retainer(self) -> None:
        self._retainer_seq += 1
        self._retainers.append({"id": self._retainer_seq, "sold_t": self.t})

    def _arrivals(self) -> None:
        for _ in range(self.rng.randint(0, 2)):
            self.submit(self.skin, self.extension)

    def _ruin_monitor(self) -> None:
        if self.cash < self.buffer:
            self._breach_streak += 1
            self._log(-1, "buffer_breach", "contested",
                      payload={"cash": round(self.cash, 2), "buffer": self.buffer})
            if self._breach_streak >= S.GRACE:
                self.metrics["ruin"] += 1
                self._game_over = True
                self._log(-1, "ruin", "rejected")
        else:
            self._breach_streak = 0

    # ------------------------------------------------------------------ #
    # Action dispatch (attention-budgeted, malicious-safe)                #
    # ------------------------------------------------------------------ #
    def _run_actions(self, actions) -> None:
        if not isinstance(actions, (list, tuple)):
            return
        for a in actions:
            if not isinstance(a, dict):
                self._reject_action(a, "not a dict")
                continue
            verb = a.get("action")
            if verb not in _KNOWN_VERBS:
                self._reject_action(a, "unknown action")
                continue
            cost = S.ACTION_COSTS.get(verb, 0)
            if cost > self._attention_left:
                self.metrics["attention_rejects"] += 1
                self._log(-1, "attention_reject", "rejected",
                          payload={"action": verb, "cost": cost,
                                   "left": self._attention_left})
                continue
            self._attention_left -= cost
            try:
                self._dispatch(verb, a)
            except Exception as exc:  # malicious/malformed payload: never raise out
                self._reject_action(a, f"error: {type(exc).__name__}")

    def _reject_action(self, a, reason: str) -> None:
        self.metrics["attention_rejects"] += 1
        verb = a.get("action") if isinstance(a, dict) else None
        self._log(-1, "action_rejected", "rejected",
                  payload={"action": verb, "reason": reason})

    def _dispatch(self, verb: str, a: dict) -> None:
        if verb == "sell_retainer":
            self._sell_retainer()
            self._log(-1, "sell_retainer", "supported",
                      payload={"retainers": len(self._retainers)})
        elif verb == "review_exception":
            jid = a.get("job_id")
            self._log(jid if isinstance(jid, int) else -1,
                      "exception_reviewed", "supported")
        elif verb == "promote":
            self.promote(a.get("sid", a.get("job_id")))
        elif verb == "rollback":
            self.rollback(a.get("sid", a.get("job_id")))
        elif verb == "set_mandate":
            m = a.get("mandate")
            if not isinstance(m, C.Mandate):
                raise TypeError("set_mandate action needs a Mandate")
            self.set_mandate(m)
        elif verb == "accept_draft":
            jid = a.get("job_id")
            if not isinstance(jid, int) or isinstance(jid, bool):
                raise TypeError("accept_draft needs an int job_id")
            rec = self._jobs.get(jid)
            if rec is None or rec["state"] != "draft":
                self._log(jid, "accept_rejected", "rejected",
                          payload={"reason": "not a draft"})
                return
            # Agent quote is advisory; the engine re-clips (mandate clip exact).
            self._book_job(jid)
        elif verb == "walk":
            jid = a.get("job_id")
            rec = self._jobs.get(jid) if isinstance(jid, int) else None
            if rec is not None and rec["state"] == "draft":
                rec["state"] = "walked"
                self._drop_draft(jid)
                self.metrics["walks"] += 1
                self._log(jid, "walk", "rejected")
        elif verb == "submit":
            skin = a.get("skin", self.skin)
            ext = a.get("extension")
            self.submit(skin, ext)


__all__ = ["Engine", "clip_quote", "HARD", "DEFAULT_MANDATE", "DEFAULT_PARAMS",
           "CHANNELS"]