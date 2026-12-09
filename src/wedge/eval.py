"""Wedge — Evaluator: the ONLY truth-reader (WP4).

Ground-truth firewall (ARCHITECTURE §1 principle 2): agents see ``Observation``
(estimates only); this module is the sole consumer of truth, and it reads
truth EXCLUSIVELY from the ``truth`` argument of ``score`` — never from ledger
payloads, never from world/engine state. It imports nothing but contracts and
the stdlib.

Truth-dict schema expected by ``Evaluator.score`` (all keys optional; a
missing section yields ``None`` for the corresponding metric):

    truth = {
        "providers": {provider_id: {"reliability": float}},   # true reliability in [0,1]
        "jobs": {job_id: {
            "outcome": float,          # true per-job outcome in [0,1] (Brier target)
            "true_type": "scam" | "honest",   # ROC label (scam = positive)
            "provider": provider_id,   # optional; for contribution-derived split
            "contribution": float,     # optional; objective contribution
        }},
        "split": {party: share},       # objective contribution split (optional;
                                       # else derived from jobs' contributions)
        "retainers": {retainer_id: {"survived": bool}
                                 | {"churn_t": int | None}},
        "horizon": int,                # retention horizon; defaults to max ledger t
        "ensemble": [metrics_dict, ...],  # per-seed results for ruin_prob
    }

Provider/job ids may be int or str; matching is normalised via ``str()``.

Ledger payload conventions (estimates only — written by index/engine/dashboard):
    * ``payload["p"]``: a probability estimate in [0,1]. If the payload also
      carries ``"provider"``, it is an index estimate scored against that
      provider's true reliability; otherwise it is a per-job estimate scored
      against ``truth["jobs"][job_id]["outcome"]`` (matched by entry.job_id).
    * ``payload["risk"]``: predicted scam-risk score for entry.job_id (ROC).
      The latest such entry per job wins.
    * ``payload["split"]``: dashboard's perceived split {party: share}. The
      latest such entry wins.

Metrics returned by ``score``:
    brier     — mean (estimate - truth)^2 over all matched estimate pairs.
    split     — {"perceived", "objective", "gap"}; gap = total-variation
                distance 0.5 * sum |perceived - objective| (perceived fairness
                vs objective contribution split).
    roc_auc   — scam-detection AUC via the Mann-Whitney rank statistic with
                average ranks for ties (perfect=1.0, inverted=0.0, all-ties=0.5).
    retention — fraction of retainers surviving to the horizon.
    ruin_prob — fraction of ruined seeds in truth["ensemble"] (see
                ``ruin_probability`` for the ensemble input contract).

Any metric with insufficient data is ``None`` (never a fabricated number).
All helpers are pure functions; no global mutable state, no wall-clock.
"""
from __future__ import annotations

from typing import Iterable, Sequence

from . import contracts as C


# ---------------------------------------------------------------------------
# Pure metric helpers
# ---------------------------------------------------------------------------

def brier_score(pairs: Sequence[tuple[float, float]]) -> float | None:
    """Mean squared error of (prediction, outcome) pairs; None if empty."""
    if not pairs:
        return None
    return sum((p - o) ** 2 for p, o in pairs) / len(pairs)


def roc_auc(scores: Sequence[float], labels: Sequence[int]) -> float | None:
    """AUC by rank statistic (Mann-Whitney U), average ranks for ties.

    labels are 0/1 (1 = positive/scam). Returns None when either class is
    absent. Deterministic: ties receive identical average ranks, so input
    ordering within a tie group cannot change the result.
    """
    n = len(scores)
    if n != len(labels):
        raise ValueError("scores and labels must have equal length")
    pos = sum(1 for x in labels if x == 1)
    neg = n - pos
    if pos == 0 or neg == 0:
        return None
    order = sorted(range(n), key=lambda i: scores[i])
    ranks = [0.0] * n
    i = 0
    while i < n:
        j = i
        while j + 1 < n and scores[order[j + 1]] == scores[order[i]]:
            j += 1
        avg_rank = (i + 1 + j + 1) / 2.0  # 1-based ranks i+1 .. j+1
        for k in range(i, j + 1):
            ranks[order[k]] = avg_rank
        i = j + 1
    rank_sum_pos = sum(ranks[i] for i in range(n) if labels[i] == 1)
    return (rank_sum_pos - pos * (pos + 1) / 2.0) / (pos * neg)


def split_gap(perceived: dict, objective: dict) -> float:
    """Total-variation distance between two share dicts (keys normalised str)."""
    keys = sorted(set(perceived) | set(objective))
    return 0.5 * sum(
        abs(float(perceived.get(k, 0.0)) - float(objective.get(k, 0.0)))
        for k in keys
    )


def retention_fraction(records: Sequence[dict], horizon: int) -> float | None:
    """Fraction of retainer records surviving to ``horizon``; None if empty.

    A record survives when ``survived`` is truthy, or (absent that key) when
    ``churn_t`` is None or strictly greater than the horizon.
    """
    if not records:
        return None
    survived = 0
    for r in records:
        if "survived" in r:
            ok = bool(r["survived"])
        else:
            churn = r.get("churn_t")
            ok = churn is None or churn > horizon
        if ok:
            survived += 1
    return survived / len(records)


def _is_number(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


# ---------------------------------------------------------------------------
# Evaluator (implements contracts.Evaluator)
# ---------------------------------------------------------------------------

class Evaluator:
    """Stateless scorer. Truth enters only through the ``truth`` argument."""

    def score(self, ledger: list[C.LedgerEntry], truth: dict) -> dict:
        providers = {str(k): v for k, v in truth.get("providers", {}).items()}
        jobs = {str(k): v for k, v in truth.get("jobs", {}).items()}

        # -- Brier: index estimates vs provider reliability / job outcomes ---
        pairs: list[tuple[float, float]] = []
        for e in ledger:
            p = e.payload.get("p")
            if not _is_number(p):
                continue
            prov = e.payload.get("provider")
            if prov is not None and str(prov) in providers:
                rel = providers[str(prov)].get("reliability")
                if _is_number(rel):
                    pairs.append((float(p), float(rel)))
            elif str(e.job_id) in jobs:
                out = jobs[str(e.job_id)].get("outcome")
                if _is_number(out):
                    pairs.append((float(p), float(out)))
        brier = brier_score(pairs)

        # -- Split: perceived (dashboard) vs objective (truth) ----------------
        perceived = None
        for e in ledger:
            s = e.payload.get("split")
            if isinstance(s, dict):
                perceived = {str(k): float(v) for k, v in s.items()}
        objective_raw = truth.get("split")
        if objective_raw is None:
            contrib: dict[str, float] = {}
            for jid in sorted(jobs):
                j = jobs[jid]
                c, prov = j.get("contribution"), j.get("provider")
                if _is_number(c) and prov is not None:
                    key = str(prov)
                    contrib[key] = contrib.get(key, 0.0) + float(c)
            total = sum(contrib.values())
            if total > 0:
                objective_raw = {k: v / total for k, v in contrib.items()}
        split = None
        if perceived is not None and objective_raw is not None:
            objective = {str(k): float(v) for k, v in objective_raw.items()}
            split = {
                "perceived": perceived,
                "objective": objective,
                "gap": split_gap(perceived, objective),
            }

        # -- ROC AUC: predicted risk vs true_type (latest risk per job) -------
        risk_by_job: dict[str, float] = {}
        for e in ledger:
            r = e.payload.get("risk")
            jid = str(e.job_id)
            if _is_number(r) and jid in jobs and "true_type" in jobs[jid]:
                risk_by_job[jid] = float(r)
        scores: list[float] = []
        labels: list[int] = []
        for jid in sorted(risk_by_job):
            tt = jobs[jid]["true_type"]
            if tt in ("scam", "honest"):
                scores.append(risk_by_job[jid])
                labels.append(1 if tt == "scam" else 0)
        auc = roc_auc(scores, labels)

        # -- Retention: truth-supplied retainer fates at the horizon ----------
        horizon = truth.get("horizon")
        if horizon is None:
            horizon = max((e.t for e in ledger), default=0)
        retainers = truth.get("retainers")
        if isinstance(retainers, dict):
            records = [retainers[k] for k in sorted(retainers)]
        elif retainers:
            records = list(retainers)
        else:
            records = []
        retention = retention_fraction(records, horizon)

        # -- Ruin probability across the seed ensemble -------------------------
        ensemble = truth.get("ensemble")
        ruin_prob = self.ruin_probability(ensemble) if ensemble is not None else None

        return {
            "brier": brier,
            "split": split,
            "roc_auc": auc,
            "retention": retention,
            "ruin_prob": ruin_prob,
        }

    def ruin_probability(self, runs: Iterable[dict]) -> float | None:
        """Fraction of ruined seeds across an ensemble of per-seed results.

        Input contract: an iterable of metric dicts (one per seed/run). Each
        dict must carry a ruin signal under ``"ruin"`` (count or flag; numeric
        0 = survived), ``"game_over"`` or ``"ruined"`` (checked in that order).
        Extra keys (e.g. ``"replay_hash"``) are ignored — a bare hash string
        carries no ruin information, so non-dict items raise TypeError.
        Returns None for an empty ensemble.
        """
        items = list(runs)
        if not items:
            return None
        ruined = 0
        for m in items:
            if not isinstance(m, dict):
                raise TypeError(
                    "ruin_probability expects per-seed metric dicts; a replay "
                    "hash alone cannot determine ruin"
                )
            signal = m.get("ruin", m.get("game_over", m.get("ruined", False)))
            if signal:
                ruined += 1
        return ruined / len(items)


__all__ = [
    "Evaluator",
    "brier_score",
    "roc_auc",
    "split_gap",
    "retention_fraction",
]
