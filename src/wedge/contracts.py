"""Wedge game — FROZEN contracts (WP0).

Source: ARCHITECTURE & SPEC pasted by Gareth 2026-12-09 (§1.1), materialised
verbatim in intent; formatting normalised for Python 3.10.

FREEZE RULE (spec §4.3): any change to this file requires an ERI revision
entry (delta + provenance), a re-freeze (new hash recorded in briefs/), and
PRINCIPAL approval. Never silent drift.

Firewall rule: Observation carries estimates only. No true_* field may ever
be added to Observation; only the Evaluator reads truth (spec §1, principle 2).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol

Skin = Literal["goods", "services", "formalities", "brokerage"]
Extension = Literal["repair", "care"]  # services only; gated
Q = Literal["unverified", "supported", "contested", "rejected"]


@dataclass(frozen=True)
class Observation:  # firewall: NO true_* fields
    job_id: int
    skin: Skin
    extension: str | None
    scope_est: float
    scope_unc: float
    provider_index: dict
    mandate_view: dict
    t: int
    cash: float


@dataclass(frozen=True)
class Mandate:
    floor: float
    ceiling: float
    hard: tuple
    tier: int  # 0 draft / 1 auto-book / 2 auto-execute
    walk: tuple
    escalate: tuple
    sig: str


@dataclass
class LedgerEntry:
    job_id: int
    t: int
    event: str
    q: Q
    tau: dict
    delta_ref: tuple
    payload: dict


class Agent(Protocol):
    def act(self, obs: Observation) -> dict: ...  # {"action","quote","reason"}


class Evaluator(Protocol):
    def score(self, ledger: list, truth: dict) -> dict: ...


class EngineAPI(Protocol):
    def tick(self, actions: list[dict]) -> list[LedgerEntry]: ...
    def submit(self, skin: Skin, extension: Extension | None = None) -> int: ...
    def set_mandate(self, m: Mandate) -> None: ...
    def set_buffer(self, b: float) -> None: ...
    def promote(self, sid: int) -> None: ...
    def rollback(self, sid: int) -> None: ...
    def dashboard(self) -> dict: ...  # estimates only
    def replay_hash(self) -> str: ...


__all__ = [
    "Skin", "Extension", "Q",
    "Observation", "Mandate", "LedgerEntry",
    "Agent", "Evaluator", "EngineAPI",
]