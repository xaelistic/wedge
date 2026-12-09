"""Wedge — append-only ERI ledger with sqlite persistence (WP4).

Rules (ARCHITECTURE §0 glossary, §1.2; SPEC WP4):
  * Insert-only storage. Revisions and rollbacks are compensating appends;
    rows are never modified or removed once written.
  * ``replay_hash`` is SHA-256 over the canonical JSON of the
    ``(job_id, t, event, q)`` tuples in insertion order — the same convention
    as ``tests/test_invariants.py::h`` (plain ``json.dumps``, default
    separators). Payload content never enters the hash.
  * Deterministic: no wall-clock anywhere; event times are supplied by the
    caller or derived from the last entry's ``t``.

Persistence: ``Ledger(path)`` stores entries in a sqlite file; reopening the
same path yields identical ``entries()`` and ``replay_hash()``.
``Ledger()`` (path=None) keeps an in-memory database.

JSON round-trip note: ``tau`` / ``payload`` must be JSON-serialisable; tuples
nested inside them reload as lists (dict equality is unaffected). The
top-level ``delta_ref`` tuple is restored as a tuple.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from typing import Iterable

from . import contracts as C

_SCHEMA = """
CREATE TABLE IF NOT EXISTS entries (
    seq       INTEGER PRIMARY KEY,
    job_id    INTEGER NOT NULL,
    t         INTEGER NOT NULL,
    event     TEXT    NOT NULL,
    q         TEXT    NOT NULL,
    tau       TEXT    NOT NULL,
    delta_ref TEXT    NOT NULL,
    payload   TEXT    NOT NULL
)
"""

_INSERT = (
    "INSERT INTO entries (job_id, t, event, q, tau, delta_ref, payload) "
    "VALUES (?, ?, ?, ?, ?, ?, ?)"
)

_SELECT = (
    "SELECT job_id, t, event, q, tau, delta_ref, payload "
    "FROM entries ORDER BY seq"
)


def replay_hash(entries: Iterable[C.LedgerEntry]) -> str:
    """Pure: SHA-256 hex over canonical JSON of (job_id, t, event, q) tuples."""
    return hashlib.sha256(
        json.dumps([(e.job_id, e.t, e.event, e.q) for e in entries]).encode()
    ).hexdigest()


class Ledger:
    """Append-only ERI ledger. sqlite-backed when ``path`` is given."""

    def __init__(self, path: str | None = None):
        self._path = str(path) if path is not None else None
        self._conn = sqlite3.connect(self._path if self._path is not None else ":memory:")
        self._conn.execute(_SCHEMA)
        self._conn.commit()

    # -- core append-only API ------------------------------------------------

    def append(self, entry: C.LedgerEntry) -> None:
        """Store one entry. The only write path; strictly additive."""
        self._conn.execute(
            _INSERT,
            (
                entry.job_id,
                entry.t,
                entry.event,
                entry.q,
                json.dumps(entry.tau, sort_keys=True),
                json.dumps(list(entry.delta_ref), sort_keys=True),
                json.dumps(entry.payload, sort_keys=True),
            ),
        )
        self._conn.commit()

    def entries(self) -> list[C.LedgerEntry]:
        """All entries in insertion order (fresh objects each call)."""
        rows = self._conn.execute(_SELECT).fetchall()
        return [
            C.LedgerEntry(
                job_id=r[0],
                t=r[1],
                event=r[2],
                q=r[3],
                tau=json.loads(r[4]),
                delta_ref=tuple(json.loads(r[5])),
                payload=json.loads(r[6]),
            )
            for r in rows
        ]

    def replay_hash(self) -> str:
        """Deterministic hash of the (job_id, t, event, q) projection."""
        return replay_hash(self.entries())

    # -- ERI revisions & rollback (compensating appends only) ----------------

    def revise(self, delta: dict, tau: dict) -> C.LedgerEntry:
        """Append an ``eri_revision`` entry carrying delta + provenance.

        Ledger-level event: ``job_id=-1``, ``t`` = last entry's t (0 if
        empty), ``q="supported"``, ``payload={"delta": delta}``.
        Never touches existing rows.
        """
        existing = self.entries()
        t = existing[-1].t if existing else 0
        entry = C.LedgerEntry(
            job_id=-1,
            t=t,
            event="eri_revision",
            q="supported",
            tau=dict(tau),
            delta_ref=(),
            payload={"delta": dict(delta)},
        )
        self.append(entry)
        return entry

    def rollback(
        self,
        job_id: int,
        tau: dict | None = None,
        payload: dict | None = None,
    ) -> C.LedgerEntry:
        """Append a compensating ``rollback`` entry for ``job_id``.

        ``delta_ref=(job_id,)`` records the rollback dependency; the target
        entry itself stays in the ledger untouched.
        """
        existing = self.entries()
        t = existing[-1].t if existing else 0
        entry = C.LedgerEntry(
            job_id=job_id,
            t=t,
            event="rollback",
            q="supported",
            tau=dict(tau) if tau is not None else {},
            delta_ref=(job_id,),
            payload=dict(payload) if payload is not None else {},
        )
        self.append(entry)
        return entry

    # -- lifecycle -------------------------------------------------------------

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> "Ledger":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()


__all__ = ["Ledger", "replay_hash"]
