"""WP3 — learning: Thompson bandit, non-dominated archive, ERI rollback.

Spec: ARCHITECTURE.md §1.2 (Learning). Thompson sampling over markup arms;
archive keeps mutually non-dominated theta (maximise contribution, minimise
disputes); rollback is a COMPENSATING ledger entry, never a deletion.

Determinism: the bandit owns an explicit random.Random(seed); no wall-clock,
no global mutable state, no set iteration. stdlib only. No imports of other
in-flight wedge modules — the ledger is duck-typed (.append(entry),
.entries()) and injected; Rollback carries an internal list fallback.
"""
from __future__ import annotations

import copy
import random

from wedge import contracts as C


class ThompsonBandit:
    """Thompson sampling over markup arms with per-arm Beta(a, b), a=b=1 start.

    Reward semantics (documented per WP3 brief): the CALLER computes
    reward = settled-and-as-described minus dispute/scam penalties. The
    bandit accepts any float (in [0,1] or signed) and clips it to [0,1],
    then uses it as success mass: a += r, b += 1 - r. Consequences:
      * negative reward (net penalty)  -> full failure count (b += 1)
      * reward > 1                     -> capped at full success (a += 1)
      * fractional reward in (0,1)     -> soft evidence split across a, b
    Clipping keeps Beta parameters valid (a, b >= 1 always).

    select() draws one betavariate sample per arm from its own rng and
    returns the arm with the highest sample (first arm wins exact ties).
    Unknown arms raise ValueError on update().
    """

    def __init__(self, arms: list[float], seed: int):
        if not arms:
            raise ValueError("arms must be non-empty")
        self.arms = [float(a) for a in arms]
        self._rng = random.Random(seed)
        self._ab = [[1.0, 1.0] for _ in self.arms]

    def select(self) -> float:
        best_i = 0
        best_s = -1.0
        for i, (a, b) in enumerate(self._ab):
            s = self._rng.betavariate(a, b)
            if s > best_s:
                best_s = s
                best_i = i
        return self.arms[best_i]

    def update(self, arm: float, reward: float) -> None:
        i = self.arms.index(float(arm))  # ValueError if arm unknown
        r = min(1.0, max(0.0, float(reward)))
        self._ab[i][0] += r
        self._ab[i][1] += 1.0 - r

    def snapshot(self) -> dict:
        """Full prior state (posteriors + rng) for rollback capture."""
        return {"ab": [row[:] for row in self._ab], "rng": self._rng.getstate()}

    def restore(self, snap: dict) -> None:
        self._ab = [row[:] for row in snap["ab"]]
        self._rng.setstate(snap["rng"])


class NonDominantArchive:
    """Pareto archive of theta configurations.

    Objectives read from metrics: maximise 'contribution', minimise
    'disputes' (both required keys).

    Dominance (defined): x dominates y iff
        x.contribution >= y.contribution AND x.disputes <= y.disputes
        AND at least one inequality is strict.
    add() rejects a newcomer dominated by any archived point, and evicts
    archived points the newcomer dominates. Points equal on both objectives
    are mutually non-dominated and both kept. Insertion order is preserved;
    theta/metrics are deep-copied in and out (no shared mutable state).
    """

    def __init__(self) -> None:
        self._points: list[dict] = []

    @staticmethod
    def _objectives(metrics: dict) -> tuple:
        try:
            return float(metrics["contribution"]), float(metrics["disputes"])
        except KeyError as exc:
            raise ValueError(
                "metrics must carry 'contribution' and 'disputes'"
            ) from exc

    @staticmethod
    def _dominates(x: tuple, y: tuple) -> bool:
        (cx, dx), (cy, dy) = x, y
        return cx >= cy and dx <= dy and (cx > cy or dx < dy)

    def add(self, theta: dict, metrics: dict) -> bool:
        """Return True if the point entered the archive, False if dominated."""
        new = self._objectives(metrics)
        kept: list[dict] = []
        for p in self._points:
            old = self._objectives(p["metrics"])
            if self._dominates(old, new):
                return False
            if not self._dominates(new, old):
                kept.append(p)
        kept.append({
            "theta": copy.deepcopy(theta),
            "metrics": copy.deepcopy(metrics),
        })
        self._points = kept
        return True

    def points(self) -> list[dict]:
        """Archived points as [{"theta": dict, "metrics": dict}, ...]."""
        return copy.deepcopy(self._points)

    def snapshot(self) -> list:
        return copy.deepcopy(self._points)

    def restore(self, snap: list) -> None:
        self._points = copy.deepcopy(snap)


class Rollback:
    """Compensating-entry rollback of learning state (ERI: never delete).

    Protocol: call register(sid, job_id, t) BEFORE applying the job's
    learning updates; rollback(sid, ledger) then
      1. restores the captured bandit/archive state (posteriors AND rng,
         so replay hash-state returns to the pre-job point), and
      2. appends a contracts.LedgerEntry with event="rollback" and
         delta_ref=(original job_id,) — the original entry is untouched.

    ledger is duck-typed: .append(entry) and .entries(). If omitted, an
    internal list is used (Rollback itself exposes .append/.entries).
    The compensating entry carries the game tick t captured at register
    (no wall-clock anywhere). One-shot per sid: rollback pops the snapshot;
    unknown sid raises KeyError.
    """

    def __init__(self, bandit: ThompsonBandit | None = None,
                 archive: NonDominantArchive | None = None):
        self._bandit = bandit
        self._archive = archive
        self._snaps: dict = {}
        self._entries: list = []  # internal ledger fallback

    # -- ledger-like fallback interface -----------------------------------
    def append(self, entry: C.LedgerEntry) -> None:
        self._entries.append(entry)

    def entries(self) -> list:
        return list(self._entries)

    # -- rollback protocol -------------------------------------------------
    def register(self, sid: int, job_id: int | None = None, t: int = 0) -> None:
        """Capture pre-job learning state. job_id defaults to sid."""
        self._snaps[sid] = {
            "job_id": sid if job_id is None else job_id,
            "t": t,
            "bandit": self._bandit.snapshot() if self._bandit is not None else None,
            "archive": self._archive.snapshot() if self._archive is not None else None,
        }

    def rollback(self, sid: int, ledger=None) -> C.LedgerEntry:
        if sid not in self._snaps:
            raise KeyError(f"no registered state for sid {sid!r}")
        snap = self._snaps.pop(sid)
        led = self if ledger is None else ledger
        job_id = snap["job_id"]

        # Locate the original entry (last non-rollback entry for this job)
        # to reference it; its contents are never modified.
        original = None
        for e in led.entries():
            if e.job_id == job_id and e.event != "rollback":
                original = e

        restored: list = []
        if snap["bandit"] is not None and self._bandit is not None:
            self._bandit.restore(snap["bandit"])
            restored.append("bandit")
        if snap["archive"] is not None and self._archive is not None:
            self._archive.restore(snap["archive"])
            restored.append("archive")

        entry = C.LedgerEntry(
            job_id=job_id,
            t=snap["t"],
            event="rollback",
            q="supported",
            tau={"src": "wedge.learn.Rollback", "sid": sid},
            delta_ref=(job_id,),
            payload={
                "kind": "compensating",
                "restored": restored,
                "original_event": original.event if original is not None else None,
            },
        )
        led.append(entry)
        return entry


__all__ = ["ThompsonBandit", "NonDominantArchive", "Rollback"]
