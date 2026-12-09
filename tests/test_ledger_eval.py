# WP4 probes: append-only ledger + evaluator (stdlib unittest).
# Acceptance per SPEC.md WP4: firewall (Observation has no true_*; eval reads
# truth only via its truth argument) and replay-hash stability across
# save/load. Run ONLY: python -m unittest discover -s tests -p test_ledger_eval.py -v
import hashlib
import inspect
import json
import pathlib
import re
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from wedge import contracts as C  # noqa: E402
from wedge import eval as E  # noqa: E402
from wedge import ledger as L  # noqa: E402


def entry(job_id, t, event, q="unverified", tau=None, delta_ref=(), payload=None):
    return C.LedgerEntry(
        job_id=job_id, t=t, event=event, q=q,
        tau=tau if tau is not None else {},
        delta_ref=delta_ref,
        payload=payload if payload is not None else {},
    )


def h(entries):
    # Independent re-statement of the test_invariants.py convention.
    return hashlib.sha256(
        json.dumps([(x.job_id, x.t, x.event, x.q) for x in entries]).encode()
    ).hexdigest()


def sample_entries():
    return [
        entry(1, 0, "submit", tau={"src": "player"}, payload={"skin": "services"}),
        entry(1, 1, "index_estimate", q="supported",
              payload={"provider": "A", "p": 0.8}),
        entry(2, 2, "execute", q="supported", delta_ref=(1,),
              payload={"quote": 55.0, "risk": 0.2}),
        entry(2, 3, "settle", q="contested", payload={"ok": 0.0}),
    ]


class TestFirewall(unittest.TestCase):
    def test_observation_has_no_true_fields(self):
        self.assertFalse(
            any(f.startswith("true_") for f in C.Observation.__dataclass_fields__)
        )

    def test_eval_imports_no_sibling_modules(self):
        src = inspect.getsource(E)
        self.assertIsNone(
            re.search(r"(?m)^\s*(from|import)\s+.*\b(world|engine|index|learn|agents)\b", src),
            "eval must not import world/engine/index/learn/agents",
        )

    def test_truth_only_via_argument(self):
        # Ledger payloads carry truth-looking keys; with an empty truth dict
        # the evaluator must NOT use them — every metric stays None.
        led = L.Ledger()
        led.append(entry(1, 0, "estimate", payload={
            "p": 0.9, "risk": 0.9, "provider": "A",
            "true_type": "scam", "outcome": 1.0, "reliability": 1.0,
            "split": {"player": 1.0},
        }))
        result = E.Evaluator().score(led.entries(), {})
        self.assertEqual(result, {
            "brier": None, "split": None, "roc_auc": None,
            "retention": None, "ruin_prob": None,
        })
        led.close()


class TestLedger(unittest.TestCase):
    def test_roundtrip_save_load(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(pathlib.Path(tmp) / "ledger.sqlite")
            a = L.Ledger(path)
            for e in sample_entries():
                a.append(e)
            a.revise({"param": "markup"}, {"agent": "qwen", "wp": 4})
            a.rollback(2, tau={"reason": "dispute"})
            entries_before = a.entries()
            hash_before = a.replay_hash()
            a.close()

            b = L.Ledger(path)  # reopen the same file
            self.assertEqual(b.entries(), entries_before)
            self.assertEqual(b.replay_hash(), hash_before)
            self.assertEqual(b.replay_hash(), h(entries_before))
            b.close()

    def test_append_only_monotonic(self):
        led = L.Ledger()
        base = sample_entries()
        for e in base:
            led.append(e)
        snapshot = led.entries()
        n = len(snapshot)
        led.revise({"x": 1}, {"src": "test"})
        self.assertEqual(len(led.entries()), n + 1)
        self.assertEqual(led.entries()[:n], snapshot)  # prefix untouched
        led.rollback(1)
        self.assertEqual(len(led.entries()), n + 2)
        self.assertEqual(led.entries()[:n], snapshot)
        self.assertEqual(led.entries()[-2].event, "eri_revision")
        self.assertEqual(led.entries()[-1].event, "rollback")
        self.assertEqual(led.entries()[-1].delta_ref, (1,))
        led.close()

    def test_storage_is_insert_only(self):
        src = inspect.getsource(L)
        self.assertIsNone(
            re.search(r"\b(UPDATE|DELETE)\b", src, re.IGNORECASE),
            "ledger source must contain no UPDATE/DELETE statements",
        )

    def test_determinism_across_insertion_processes(self):
        es = sample_entries()
        expected = h(es)

        a = L.Ledger()  # in-memory, bulk append
        for e in es:
            a.append(e)

        with tempfile.TemporaryDirectory() as tmp:
            path = str(pathlib.Path(tmp) / "det.sqlite")
            b = L.Ledger(path)  # sqlite, close/reopen between every append
            for e in es:
                b.append(e)
                b.close()
                b = L.Ledger(path)

            c = L.Ledger()  # in-memory, reads interleaved with appends
            for e in es:
                c.entries()
                c.append(e)
                c.replay_hash()

            self.assertEqual(a.replay_hash(), expected)
            self.assertEqual(b.replay_hash(), expected)
            self.assertEqual(c.replay_hash(), expected)
            self.assertEqual(a.entries(), b.entries())
            self.assertEqual(a.entries(), c.entries())
            b.close()
            c.close()
        a.close()

    def test_empty_ledger_hash_is_stable(self):
        a, b = L.Ledger(), L.Ledger()
        self.assertEqual(a.replay_hash(), b.replay_hash())
        self.assertEqual(a.replay_hash(), h([]))
        a.close()
        b.close()


class TestEvalMetrics(unittest.TestCase):
    def test_roc_auc_worked_examples(self):
        self.assertEqual(E.roc_auc([0.1, 0.2, 0.8, 0.9], [0, 0, 1, 1]), 1.0)
        self.assertEqual(E.roc_auc([0.1, 0.2, 0.8, 0.9], [1, 1, 0, 0]), 0.0)
        self.assertEqual(E.roc_auc([0.5, 0.5, 0.5, 0.5], [1, 0, 1, 0]), 0.5)
        # tie worked example: pos {0.5, 0.9} vs neg {0.5, 0.1} -> 3.5/4
        self.assertEqual(E.roc_auc([0.5, 0.5, 0.9, 0.1], [1, 0, 1, 0]), 0.875)
        self.assertIsNone(E.roc_auc([0.1, 0.2], [1, 1]))  # single class
        self.assertIsNone(E.roc_auc([], []))

    def test_roc_auc_via_score(self):
        led = L.Ledger()
        truth = {"jobs": {
            1: {"true_type": "honest"}, 2: {"true_type": "honest"},
            3: {"true_type": "scam"}, 4: {"true_type": "scam"},
        }}
        for jid, risk in ((1, 0.1), (2, 0.2), (3, 0.8), (4, 0.9)):
            led.append(entry(jid, jid, "risk_assessment", payload={"risk": risk}))
        result = E.Evaluator().score(led.entries(), truth)
        self.assertEqual(result["roc_auc"], 1.0)
        led.close()

    def test_brier_worked_example(self):
        self.assertAlmostEqual(E.brier_score([(0.8, 1.0), (0.6, 0.0)]), 0.2)
        self.assertEqual(E.brier_score([(1.0, 1.0), (0.0, 0.0)]), 0.0)
        self.assertIsNone(E.brier_score([]))

    def test_brier_via_score_provider_and_job(self):
        led = L.Ledger()
        led.append(entry(1, 0, "index_estimate",
                         payload={"provider": "A", "p": 0.8}))
        led.append(entry(2, 1, "outcome_estimate", payload={"p": 0.6}))
        truth = {
            "providers": {"A": {"reliability": 1.0}},
            "jobs": {2: {"outcome": 0.0}},
        }
        result = E.Evaluator().score(led.entries(), truth)
        self.assertAlmostEqual(result["brier"], 0.2)  # (0.2^2 + 0.6^2)/2
        led.close()

    def test_split_perceived_vs_objective(self):
        led = L.Ledger()
        led.append(entry(0, 5, "dashboard",
                         payload={"split": {"player": 0.7, "provider": 0.3}}))
        truth = {"split": {"player": 0.5, "provider": 0.5}}
        result = E.Evaluator().score(led.entries(), truth)["split"]
        self.assertEqual(result["perceived"], {"player": 0.7, "provider": 0.3})
        self.assertEqual(result["objective"], {"player": 0.5, "provider": 0.5})
        self.assertAlmostEqual(result["gap"], 0.2)
        led.close()

    def test_split_objective_from_contributions(self):
        led = L.Ledger()
        led.append(entry(0, 5, "dashboard",
                         payload={"split": {"player": 1.0, "provider": 0.0}}))
        truth = {"jobs": {
            1: {"provider": "player", "contribution": 30.0},
            2: {"provider": "provider", "contribution": 10.0},
        }}
        result = E.Evaluator().score(led.entries(), truth)["split"]
        self.assertAlmostEqual(result["objective"]["player"], 0.75)
        self.assertAlmostEqual(result["objective"]["provider"], 0.25)
        self.assertAlmostEqual(result["gap"], 0.25)
        led.close()

    def test_retention(self):
        truth = {
            "horizon": 120,
            "retainers": {
                "r1": {"survived": True},
                "r2": {"churn_t": 150},   # churns after horizon -> survives
                "r3": {"churn_t": 80},    # churns before horizon -> lost
            },
        }
        result = E.Evaluator().score([], truth)
        self.assertAlmostEqual(result["retention"], 2.0 / 3.0)
        self.assertIsNone(E.Evaluator().score([], {})["retention"])

    def test_ruin_probability_ensemble(self):
        ev = E.Evaluator()
        runs = [
            {"ruin": 1, "replay_hash": "aa"},
            {"ruin": 0, "replay_hash": "bb"},
            {"game_over": True},
            {"ruined": False},
        ]
        self.assertEqual(ev.ruin_probability(runs), 0.5)
        self.assertIsNone(ev.ruin_probability([]))
        with self.assertRaises(TypeError):
            ev.ruin_probability(["555c23a4"])  # bare hash carries no ruin info
        self.assertEqual(
            E.Evaluator().score([], {"ensemble": runs})["ruin_prob"], 0.5
        )


if __name__ == "__main__":
    unittest.main()
