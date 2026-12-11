# WP0 invariant probes (stdlib unittest). Shape per SPEC.md §3; acceptance
# numbers re-frozen against the fresh reference baseline — see BASELINE.md.
import hashlib
import json
import pathlib
import sys
import time
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from wedge import contracts as C  # noqa: E402
from broker_sim import START_CASH, Engine, SKINS  # noqa: E402


def h(e):
    return hashlib.sha256(
        json.dumps([(x.job, x.t, x.event, x.q) for x in e.ledger]).encode()
    ).hexdigest()


class T(unittest.TestCase):
    def test_determinism(self):
        a, b = Engine(7), Engine(7)
        for s in SKINS:
            a.run(120, s)
            b.run(120, s)
        self.assertEqual(h(a), h(b))

    def test_shield(self):
        care = Engine(11)
        care.run(400, "care")
        self.assertEqual(care.metrics["viol"], 0)
        self.assertEqual(care.metrics["blocked"], care.metrics["jobs"])
        self.assertGreater(care.metrics["blocked"], 0)
        self.assertEqual(care.cash, START_CASH)
        goods = Engine(11)
        goods.run(400, "goods")
        self.assertEqual(goods.metrics["viol"], 0)
        self.assertGreater(goods.metrics["blocked"], 0)
        self.assertLess(goods.metrics["blocked"], goods.metrics["jobs"])
        slipped = Engine(1)
        slipped._execute("services", "care", 1, 50.0)
        self.assertEqual(slipped.metrics["viol"], 1)
        self.assertEqual(slipped.cash, START_CASH)

    def test_ruin(self):
        e = Engine(3)
        e.buffer = 10**9
        e.run(50, "repair")
        self.assertEqual(e.metrics["ruin"], 1)
        self.assertEqual(e.t, 3)
        self.assertTrue(e._game_over)

    def test_wedge_is_the_retainer(self):
        held = Engine(11)
        held.run(120, "services")
        self.assertEqual(held.metrics["ruin"], 0)
        self.assertGreaterEqual(held.cash, held.buffer)
        self.assertTrue(any(x.event == "retainer_inflow" for x in held.ledger))
        bare = Engine(11)
        bare._retainers = 0
        bare.run(120, "services")
        self.assertEqual(bare.metrics["ruin"], 1)

    def test_perf(self):
        t = time.time()
        e = Engine(5)
        e.run(1000, "repair")
        self.assertLess(time.time() - t, 5.0)

    def test_firewall_observation_fields(self):
        # Ground-truth firewall: Observation must never carry true_* fields.
        self.assertFalse(
            any(f.startswith("true_") for f in C.Observation.__dataclass_fields__)
        )


if __name__ == "__main__":
    unittest.main()