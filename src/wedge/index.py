"""WP3 — provider reliability index: Beta posteriors, epoch decay, sybil weighting.

Spec: ARCHITECTURE.md §1.2 (Index). Per (provider, channel) Beta(a, b) with
a = b = 1 start; update a += w*ok, b += w*(1-ok); epoch decay pulls counts
toward the prior; sybil-flagged providers get w = 0 on subsequent updates.

Determinism: no RNG, no wall-clock, no global mutable state. Iteration order
is dict insertion order (providers) and the fixed CHANNELS tuple (channels),
so view()/decay() are replay-stable. stdlib only.
"""
from __future__ import annotations

CHANNELS = ("show", "desc", "settle")
_DECAY = 0.98  # fraction of evidence retained per epoch


class Index:
    """Per (provider, channel in {show, desc, settle}) Beta(a, b) posteriors.

    Decay choice (documented per WP3 brief): ARCHITECTURE §1.2 gives the
    a-side formula a <- 1 + 0.98*(a-1); we apply the symmetric b-side
    b <- 1 + 0.98*(b-1) as well. Pulling BOTH pseudo-counts toward the
    (1, 1) prior shrinks the effective evidence (a+b-2) by 2% per epoch
    and pulls the mean toward the 0.5 prior — stale observations lose
    influence. The mean is preserved only for a balanced cell (a = b).

    Sybil choice: flag_sybil forces w = 0 on SUBSEQUENT updates only;
    evidence accumulated before the flag is retained (the flag stops new
    influence, it does not rewrite history — history is the ledger's job).

    view() returns a plain nested dict {provider: {channel: mean_float}};
    this is exactly what Observation.provider_index carries (estimates
    only — ground-truth firewall, contracts.py).
    """

    def __init__(self) -> None:
        self._post: dict = {}   # provider -> {channel: [a, b]}
        self._sybil: dict = {}  # provider -> True (membership only, never iterated)

    def _cell(self, provider, channel) -> list:
        if channel not in CHANNELS:
            raise ValueError(
                f"unknown channel {channel!r}; expected one of {CHANNELS}"
            )
        chans = self._post.setdefault(provider, {})
        return chans.setdefault(channel, [1.0, 1.0])

    def update(self, provider, channel, ok: bool, w: float = 1.0) -> None:
        """a += w*ok, b += w*(1-ok). Sybil-flagged providers force w = 0."""
        if w < 0:
            raise ValueError("weight must be >= 0")
        if self._sybil.get(provider):
            w = 0.0
        cell = self._cell(provider, channel)
        s = 1.0 if ok else 0.0
        cell[0] += w * s
        cell[1] += w * (1.0 - s)

    def mean(self, provider, channel) -> float:
        """Posterior mean a/(a+b); unseen (provider, channel) -> prior 0.5.

        Read-only: querying an unknown pair does not create state.
        """
        if channel not in CHANNELS:
            raise ValueError(
                f"unknown channel {channel!r}; expected one of {CHANNELS}"
            )
        cell = self._post.get(provider, {}).get(channel)
        if cell is None:
            return 0.5
        a, b = cell
        return a / (a + b)

    def decay(self) -> None:
        """Epoch decay: a <- 1 + 0.98*(a-1), b <- 1 + 0.98*(b-1)."""
        for chans in self._post.values():
            for ch in CHANNELS:
                cell = chans.get(ch)
                if cell is not None:
                    cell[0] = 1.0 + _DECAY * (cell[0] - 1.0)
                    cell[1] = 1.0 + _DECAY * (cell[1] - 1.0)

    def flag_sybil(self, provider) -> None:
        """Force w = 0 on all subsequent updates for this provider."""
        self._sybil[provider] = True

    def is_sybil(self, provider) -> bool:
        return bool(self._sybil.get(provider))

    def view(self) -> dict:
        """Plain dict of estimate floats: {provider: {channel: mean}}.

        Providers in insertion order, channels in CHANNELS order; channels
        without evidence report the prior mean 0.5.
        """
        out: dict = {}
        for provider, chans in self._post.items():
            row: dict = {}
            for ch in CHANNELS:
                cell = chans.get(ch)
                row[ch] = cell[0] / (cell[0] + cell[1]) if cell is not None else 0.5
            out[provider] = row
        return out


__all__ = ["Index", "CHANNELS"]
