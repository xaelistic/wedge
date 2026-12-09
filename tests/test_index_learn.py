# WP3 acceptance probes — index.py + learn.py (stdlib unittest).
# Run ONLY: python -m unittest discover -s tests -p test_index_learn.py -v
import pathlib
import random
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from wedge import contracts as C  # noqa: E402
from wedge.index import CHANNELS, Index  # noqa: E402
from wedge.learn import NonDominantArchive, Rollback, ThompsonBandit  # noqa: E402


class FakeLedger:
    """Duck-typed ledger: .append(entry) / .entries(); records everything."""

    def __init__(self):
        self._e = []

    def append(self, entry):
        self._e.append(entry)

    def entries(self):
        return list(self._e)


class TestIndex(unittest.TestCase):
    def test_calibration_brier_s1_like(self):
        # (a) 12 providers, hidden p ~ Uniform(0.6, 0.95), fixed seed,
        # 500 observations on the settle channel. Brier of index.mean vs
        # truth (per provider) must be <= 0.15 (WP3 acceptance).
        rng = random.Random(20261209)
        truth = [rng.uniform(0.6, 0.95) for _ in range(12)]
        idx = Index()
        for _ in range(500):
            i = rng.randrange(12)
            idx.update(f"p{i}", "settle", rng.random() < truth[i])
        brier = sum(
            (idx.mean(f"p{i}", "settle") - truth[i]) ** 2 for i in range(12)
        ) / 12
        self.assertLessEqual(brier, 0.15)
        # Sanity: estimates actually track truth (not stuck at the prior).
        self.assertLess(brier, 0.05)

    def test_decay_formula_exact(self):
        # (b) a <- 1 + 0.98*(a-1), symmetric b <- 1 + 0.98*(b-1).
        idx = Index()
        idx.update("p", "settle", True, w=3.0)   # a=4, b=1
        idx.update("p", "show", False, w=2.0)    # a=1, b=3
        mean_before = idx.mean("p", "settle")
        idx.decay()
        ea = 1.0 + 0.98 * (4.0 - 1.0)
        eb = 1.0 + 0.98 * (1.0 - 1.0)
        self.assertEqual(idx.mean("p", "settle"), ea / (ea + eb))
        fa = 1.0 + 0.98 * (1.0 - 1.0)
        fb = 1.0 + 0.98 * (3.0 - 1.0)
        self.assertEqual(idx.mean("p", "show"), fa / (fa + fb))
        # Decay toward the (1,1) prior shrinks evidence and pulls the mean
        # toward 0.5; it preserves the mean only for a balanced cell (a=b).
        mean_after = idx.mean("p", "settle")
        self.assertLess(mean_after, mean_before)
        self.assertGreater(mean_after, 0.5)
        balanced = Index()
        balanced.update("q", "settle", True, w=2.0)
        balanced.update("q", "settle", False, w=2.0)  # a=b=3
        balanced.decay()
        self.assertAlmostEqual(balanced.mean("q", "settle"), 0.5, places=12)
        # Compounding: second epoch applies the same formula again.
        idx.decay()
        ea2 = 1.0 + 0.98 * (ea - 1.0)
        eb2 = 1.0 + 0.98 * (eb - 1.0)
        self.assertEqual(idx.mean("p", "settle"), ea2 / (ea2 + eb2))
        # Decay on an empty index is a no-op.
        Index().decay()

    def test_sybil_flag_zeroes_updates(self):
        # (c) flagged provider: subsequent updates move nothing (w=0).
        idx = Index()
        idx.update("bad", "settle", True)
        idx.update("good", "settle", True)
        view_before = idx.view()
        idx.flag_sybil("bad")
        self.assertTrue(idx.is_sybil("bad"))
        for ok in (True, False):
            idx.update("bad", "settle", ok, w=7.0)
            idx.update("bad", "show", ok)
            idx.update("bad", "desc", ok, w=100.0)
        self.assertEqual(idx.view()["bad"], view_before["bad"])
        # Unflagged providers keep learning.
        idx.update("good", "settle", False)
        self.assertNotEqual(idx.view()["good"], view_before["good"])
        # Flag before any evidence: mean stays at the prior.
        idx.flag_sybil("new")
        idx.update("new", "desc", True, w=100.0)
        self.assertEqual(idx.mean("new", "desc"), 0.5)

    def test_view_estimates_only_and_prior(self):
        idx = Index()
        self.assertEqual(idx.mean("nobody", "settle"), 0.5)  # read-only prior
        self.assertEqual(idx.view(), {})
        idx.update("p", "settle", True)
        v = idx.view()
        self.assertEqual(set(v), {"p"})
        self.assertEqual(set(v["p"]), set(CHANNELS))
        self.assertTrue(all(isinstance(x, float) for x in v["p"].values()))
        self.assertEqual(v["p"]["show"], 0.5)
        with self.assertRaises(ValueError):
            idx.update("p", "bogus", True)
        with self.assertRaises(ValueError):
            idx.update("p", "settle", True, w=-1.0)


class TestBandit(unittest.TestCase):
    def test_determinism_same_seed(self):
        # (d) identical arm sequences under the same seed.
        arms = [0.05, 0.15, 0.30]

        def run(seed):
            b = ThompsonBandit(arms, seed)
            rewards = random.Random(99)  # identical reward stream
            seq = []
            for _ in range(200):
                a = b.select()
                seq.append(a)
                b.update(a, rewards.random())
            return seq

        self.assertEqual(run(7), run(7))
        b = ThompsonBandit(arms, 7)
        self.assertIn(b.select(), arms)

    def test_reward_clipping_documented_semantics(self):
        b = ThompsonBandit([0.1], 1)
        b.update(0.1, -3.0)  # signed penalty -> full failure
        self.assertEqual(b.snapshot()["ab"], [[1.0, 2.0]])
        b.update(0.1, 5.0)   # >1 -> capped full success
        self.assertEqual(b.snapshot()["ab"], [[2.0, 2.0]])
        b.update(0.1, 0.25)  # fractional -> soft evidence
        self.assertEqual(b.snapshot()["ab"], [[2.25, 2.75]])
        with self.assertRaises(ValueError):
            b.update(0.99, 1.0)  # unknown arm
        with self.assertRaises(ValueError):
            ThompsonBandit([], 1)

    def test_snapshot_restore_replays_rng(self):
        b = ThompsonBandit([0.1, 0.2], 5)
        snap = b.snapshot()
        future = [b.select() for _ in range(20)]
        b.restore(snap)
        self.assertEqual([b.select() for _ in range(20)], future)


class TestArchive(unittest.TestCase):
    def test_non_dominated_worked_example(self):
        # (e) maximise contribution, minimise disputes.
        ar = NonDominantArchive()
        t1 = {"markup": 0.10}
        t2 = {"markup": 0.20}
        t3 = {"markup": 0.30}
        t4 = {"markup": 0.40}
        self.assertTrue(ar.add(t1, {"contribution": 10.0, "disputes": 2.0}))
        # t2: more contribution AND more disputes -> non-dominated, kept.
        self.assertTrue(ar.add(t2, {"contribution": 12.0, "disputes": 3.0}))
        self.assertEqual(len(ar.points()), 2)
        # t3: less contribution AND more disputes -> dominated by t1.
        self.assertFalse(ar.add(t3, {"contribution": 8.0, "disputes": 4.0}))
        self.assertEqual(len(ar.points()), 2)
        # t4: more contribution AND fewer disputes -> dominates t1 and t2.
        self.assertTrue(ar.add(t4, {"contribution": 15.0, "disputes": 1.0}))
        pts = ar.points()
        self.assertEqual(len(pts), 1)
        self.assertEqual(pts[0]["theta"], t4)
        self.assertEqual(pts[0]["metrics"], {"contribution": 15.0, "disputes": 1.0})
        # Exact tie on both objectives: mutually non-dominated, both kept.
        self.assertTrue(ar.add({"markup": 0.50},
                               {"contribution": 15.0, "disputes": 1.0}))
        self.assertEqual(len(ar.points()), 2)
        with self.assertRaises(ValueError):
            ar.add({}, {"contribution": 1.0})  # missing 'disputes'

    def test_points_are_copies(self):
        ar = NonDominantArchive()
        theta = {"markup": 0.1}
        metrics = {"contribution": 1.0, "disputes": 0.0}
        ar.add(theta, metrics)
        theta["markup"] = 9.9
        metrics["contribution"] = -1.0
        got = ar.points()
        got[0]["theta"]["markup"] = 9.9
        self.assertEqual(ar.points()[0]["theta"], {"markup": 0.1})
        self.assertEqual(ar.points()[0]["metrics"]["contribution"], 1.0)


class TestRollback(unittest.TestCase):
    def test_rollback_restores_state_and_appends_compensating_entry(self):
        # (f) prior bandit/archive state restored; compensating entry
        # appended; original entries untouched.
        bandit = ThompsonBandit([0.1, 0.2], 5)
        archive = NonDominantArchive()
        rb = Rollback(bandit, archive)
        ledger = FakeLedger()
        orig = C.LedgerEntry(
            job_id=42, t=5, event="settle", q="supported",
            tau={"src": "test"}, delta_ref=(), payload={"x": 1},
        )
        ledger.append(orig)
        bandit_snap = bandit.snapshot()
        archive_snap = archive.snapshot()
        rb.register(42, job_id=42, t=5)

        # Job 42 learns (state moves away from the snapshot).
        bandit.update(0.1, 1.0)
        bandit.update(0.2, 0.0)
        archive.add({"markup": 0.1}, {"contribution": 10.0, "disputes": 1.0})
        self.assertNotEqual(bandit.snapshot()["ab"], bandit_snap["ab"])
        self.assertNotEqual(archive.snapshot(), archive_snap)

        entry = rb.rollback(42, ledger)
        self.assertEqual(entry.event, "rollback")
        self.assertEqual(entry.delta_ref, (42,))
        self.assertEqual(entry.q, "supported")
        self.assertEqual(entry.payload["kind"], "compensating")
        # Full prior state restored, including rng (hash-state).
        self.assertEqual(bandit.snapshot(), bandit_snap)
        self.assertEqual(archive.snapshot(), archive_snap)
        # Ledger: original untouched, compensating entry appended.
        entries = ledger.entries()
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0], orig)
        self.assertEqual(orig.payload, {"x": 1})
        self.assertIs(entries[1], entry)
        # One-shot: unknown sid raises.
        with self.assertRaises(KeyError):
            rb.rollback(42, ledger)
        with self.assertRaises(KeyError):
            rb.rollback(999, ledger)

    def test_internal_ledger_fallback(self):
        bandit = ThompsonBandit([0.1], 3)
        rb = Rollback(bandit)
        snap = bandit.snapshot()
        rb.register(7)  # job_id defaults to sid
        bandit.update(0.1, 1.0)
        entry = rb.rollback(7)  # no ledger injected -> internal list
        self.assertEqual(entry.delta_ref, (7,))
        self.assertEqual(rb.entries(), [entry])
        self.assertEqual(bandit.snapshot(), snap)

    def test_rollback_without_learning_objects(self):
        rb = Rollback()
        ledger = FakeLedger()
        rb.register(1, job_id=1, t=0)
        entry = rb.rollback(1, ledger)
        self.assertEqual(entry.payload["restored"], [])
        self.assertEqual(ledger.entries(), [entry])


if __name__ == "__main__":
    unittest.main()
