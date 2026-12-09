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
from broker_sim import Engine, SKINS  # noqa: E402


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
        e = Engine(11)
        e.run(400, "care")
        self.assertEqual(e.metrics["viol"], 0)
        self.assertGreater(e.metrics["blocked"], 0)

    def test_ruin(self):
        e = Engine(3)
        e.buffer = 10**9
        e.run(50, "repair")
        self.assertGreater(e.metrics["ruin"], 0)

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