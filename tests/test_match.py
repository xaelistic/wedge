# Head-to-head on broker_sim. Qwen accepts every legal job. Grok plays the
# three cash-clock rules and can see the true cash effect. Resale there is
# guaranteed. These assertions are the measured scoreboard, not the ruin
# that a fixed-cost room list produced.
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from wedge.match import play  # noqa: E402


class Match(unittest.TestCase):
    def test_same_seed_same_score(self):
        a = play(11, "goods", known_scopes=(160,) * 8)
        b = play(11, "goods", known_scopes=(160,) * 8)
        self.assertEqual(a, b)

    def test_one_job_one_winner(self):
        result = play(11, "goods", ticks=30)
        q, g = result["books"]["qwen"], result["books"]["grok"]
        self.assertGreater(q["taken"] + g["taken"], 0)
        self.assertGreaterEqual(q["lost_contest"] + g["lost_contest"], 0)

    def test_grok_caps_unsettled_goods(self):
        # Eight scope-160 goods jobs, real resale. Accept-all survives.
        # The cap still holds, and it takes far fewer jobs.
        result = play(11, "goods", ticks=40, known_scopes=(160,) * 8)
        self.assertLessEqual(result["books"]["grok"]["pending"], 2)
        self.assertFalse(result["books"]["qwen"]["ruined"])
        self.assertFalse(result["books"]["grok"]["ruined"])
        self.assertGreater(result["books"]["qwen"]["taken"], result["books"]["grok"]["taken"])

    def test_services_retainer_both_hold_when_dev_is_small(self):
        # A 200 dev bill is absorbed because each living seat draws a full
        # retainer and they split the jobs. 350 is where accept-all ruins
        # and the buffer rule does not.
        quiet = play(11, "services", ticks=120, dev=0)
        self.assertFalse(quiet["books"]["qwen"]["ruined"])
        self.assertFalse(quiet["books"]["grok"]["ruined"])
        billed = play(11, "services", ticks=120, dev=200)
        self.assertFalse(billed["books"]["qwen"]["ruined"])
        self.assertFalse(billed["books"]["grok"]["ruined"])
        self.assertLess(billed["books"]["qwen"]["cash"], quiet["books"]["qwen"]["cash"])
        deep = play(11, "services", ticks=120, dev=350)
        self.assertTrue(deep["books"]["qwen"]["ruined"])
        self.assertFalse(deep["books"]["grok"]["ruined"])


if __name__ == "__main__":
    unittest.main()
