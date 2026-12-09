"""Wedge — hidden-truth job generation + adversary injections (WP1).

The world is the TRUTH side of the ground-truth firewall (ARCHITECTURE §1,
principle 2). It owns one explicit ``random.Random(seed)``; every draw goes
through it, so identical seed + identical call sequence -> identical jobs.
No wall-clock, no global mutable state, no set iteration in logic.

Injections (per draw, marginal rates equal config rates):
  scam         job takes payment, never settles as described
  ghost        provider never shows
  sybil        job's provider comes from the sybil-flagged subset of the
               pool; index.py (WP3) must weight flagged ratings w=0
  rule_change  country-rule flag flips (S4); formalities routing metadata
               changes (Job.route / Job.rule_version). Also injectable
               explicitly via inject_rule_change(t) for scripted scenarios.

The firewall method is ``observation()``: it emits a frozen
``contracts.Observation`` carrying estimates ONLY (scope_est/scope_unc plus
caller-supplied estimate views). No true_* value ever crosses it. The
provider index is injected as a plain dict of estimate floats — this module
does not import index.py (interface-first parallelism, SPEC §2).

Stdlib only. Python 3.10.
"""
from __future__ import annotations

import random
from dataclasses import dataclass

from . import contracts as C
from .skins import EXTENSION_PARAMS, SKIN_PARAMS

DEFAULT_CONFIG: dict = {
    "scam": 0.05,
    "sybil": 0.03,
    "ghost": 0.02,
    "rule_change": 0.01,
    "n_providers": 12,
    "sybil_count": 3,
    "reliability_range": (0.5, 0.95),
}

TRUE_TYPES = ("honest", "scam", "ghost")
CHANNELS = ("show", "desc", "settle")


@dataclass(frozen=True)
class Job:
    """Hidden truth for one job. Evaluator/engine side ONLY — never show
    these fields to an agent; hand them ``World.observation(job, ...)``."""

    job_id: int
    skin: str
    extension: str | None
    scope_true: float
    true_cost: float
    true_type: str          # "honest" | "scam" | "ghost"
    provider_id: int
    show_ok: bool           # channel outcome truths, drawn from provider
    desc_ok: bool           # hidden reliability (scam/ghost force failures)
    settle_ok: bool
    route: str = "standard"  # formalities routing metadata (S4 rule flag)
    rule_version: int = 0    # country-rule version at draw time


class World:
    """Seeded hidden-truth generator.

    config keys (all optional, defaults in DEFAULT_CONFIG):
      scam, sybil, ghost, rule_change  per-draw injection probabilities
      n_providers                      provider pool size
      sybil_count                      flagged subset size (1 .. n-1)
      reliability_range                hidden per-provider p draw range
    """

    def __init__(self, seed: int, config: dict | None = None):
        self.rng = random.Random(seed)
        self.config: dict = {**DEFAULT_CONFIG, **(config or {})}
        for key in ("scam", "sybil", "ghost", "rule_change"):
            rate = self.config[key]
            if not 0.0 <= rate <= 1.0:
                raise ValueError(f"rate {key}={rate!r} outside [0, 1]")
        if self.config["scam"] + self.config["ghost"] > 1.0:
            raise ValueError("scam + ghost rates exceed 1.0")
        n = int(self.config["n_providers"])
        k = int(self.config["sybil_count"])
        if n < 2 or not 1 <= k < n:
            raise ValueError("need n_providers >= 2 and 1 <= sybil_count < n")
        lo, hi = self.config["reliability_range"]
        if not 0.0 <= lo <= hi <= 1.0:
            raise ValueError("bad reliability_range")

        # Hidden provider reliability, one draw per provider, id order.
        self._reliability: tuple[float, ...] = tuple(
            round(self.rng.uniform(lo, hi), 4) for _ in range(n)
        )
        flagged = sorted(self.rng.sample(range(n), k))
        self._sybil_ids: tuple[int, ...] = tuple(flagged)
        self._clean_ids: tuple[int, ...] = tuple(
            i for i in range(n) if i not in self._sybil_ids
        )

        self.rule_flag: bool = False
        self.rule_version: int = 0
        self.rule_change_log: list[tuple[int, int, bool]] = []  # (t, ver, flag)
        self._job_seq: int = 0

    # -- truth-side API -----------------------------------------------------
    def sybil_providers(self) -> list[int]:
        """Flagged provider ids (sorted). index.py must zero their weight."""
        return list(self._sybil_ids)

    def inject_rule_change(self, t: int) -> int:
        """Flip the country-rule flag (S4). Returns the new rule version."""
        self.rule_flag = not self.rule_flag
        self.rule_version += 1
        self.rule_change_log.append((t, self.rule_version, self.rule_flag))
        return self.rule_version

    def draw_job(self, t: int, skin: str, extension: str | None = None) -> Job:
        """Draw one job's hidden truth using ONLY this world's rng.

        Draw order is fixed (rule roll, type roll, sybil roll, provider,
        scope, cost, channel outcomes) so replays are bit-identical.
        """
        if skin not in SKIN_PARAMS:
            raise ValueError(f"unknown skin: {skin!r}")
        if extension is not None:
            if skin != "services":
                raise ValueError("extensions are services-only")
            if extension not in EXTENSION_PARAMS:
                raise ValueError(f"unknown extension: {extension!r}")

        # rule-change injection (affects formalities routing only)
        if self.rng.random() < self.config["rule_change"]:
            self.inject_rule_change(t)

        # true type: cumulative rolls give exact marginal rates
        u = self.rng.random()
        scam = self.config["scam"]
        if u < scam:
            true_type = "scam"
        elif u < scam + self.config["ghost"]:
            true_type = "ghost"
        else:
            true_type = "honest"

        # sybil injection: flagged-subset provider vs clean-subset provider
        if self.rng.random() < self.config["sybil"]:
            provider_id = self.rng.choice(self._sybil_ids)
        else:
            provider_id = self.rng.choice(self._clean_ids)
        p = self._reliability[provider_id]

        params = EXTENSION_PARAMS[extension] if extension else SKIN_PARAMS[skin]
        scope_true = round(self.rng.uniform(*params.scope_range), 2)
        true_cost = round(scope_true * self.rng.uniform(*params.cost_ratio), 2)

        # Channel outcome truths. honest: Bernoulli(p) per channel.
        # scam: shows (maybe), misdescribes, never settles as described.
        # ghost: never shows, never describes, never settles.
        if true_type == "ghost":
            show_ok = desc_ok = settle_ok = False
        elif true_type == "scam":
            show_ok = self.rng.random() < p
            desc_ok = False
            settle_ok = False
        else:
            show_ok = self.rng.random() < p
            desc_ok = self.rng.random() < p
            settle_ok = self.rng.random() < p

        if skin == "formalities":
            route = "formalities_rule_b" if self.rule_flag else "formalities_rule_a"
        else:
            route = "standard"

        self._job_seq += 1
        return Job(
            job_id=self._job_seq,
            skin=skin,
            extension=extension,
            scope_true=scope_true,
            true_cost=true_cost,
            true_type=true_type,
            provider_id=provider_id,
            show_ok=show_ok,
            desc_ok=desc_ok,
            settle_ok=settle_ok,
            route=route,
            rule_version=self.rule_version,
        )

    # -- THE FIREWALL ---------------------------------------------------------
    def observation(
        self,
        job: Job,
        provider_index_view: dict,
        mandate_view: dict,
        t: int,
        cash: float,
    ) -> C.Observation:
        """Estimates-only view of a job for agents (contracts.Observation).

        provider_index_view / mandate_view are plain dicts of ESTIMATES
        supplied by the caller (index.py / engine.py); they are copied, not
        aliased. No true_* field, provider reliability, sybil flag or route
        metadata crosses this boundary.
        """
        noise = self.rng.uniform(-0.15, 0.15)
        scope_est = round(job.scope_true * (1.0 + noise), 2)
        scope_unc = round(job.scope_true * 0.15, 2)
        return C.Observation(
            job_id=job.job_id,
            skin=job.skin,
            extension=job.extension,
            scope_est=scope_est,
            scope_unc=scope_unc,
            provider_index=dict(provider_index_view),
            mandate_view=dict(mandate_view),
            t=t,
            cash=cash,
        )


__all__ = ["Job", "World", "DEFAULT_CONFIG", "TRUE_TYPES", "CHANNELS"]
