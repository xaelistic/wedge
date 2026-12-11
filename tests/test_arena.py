# Both policies on World. Assertions are rules and determinism, not a winner.
import pathlib
import sys
import unittest
from dataclasses import asdict

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from wedge import contracts as C  # noqa: E402
from wedge.agents.counterfactual import CounterfactualAgent  # noqa: E402
from wedge.agents.heuristic_cash import HeuristicCash  # noqa: E402
from wedge.arena import play_world  # noqa: E402


def _obs(**kw):
    base = dict(
        job_id=1,
        skin="goods",
        extension=None,
        scope_est=40.0,
        scope_unc=6.0,
        provider_index={},
        mandate_view={"floor": 0.0, "ceiling": 180.0, "buffer": 100.0, "pending": 0},
        t=1,
        cash=500.0,
    )
    base.update(kw)
    return C.Observation(**base)


class Policies(unittest.TestCase):
    def test_v1_caps_goods_v2_does_not(self):
        crowded = _obs(mandate_view={"floor": 0.0, "ceiling": 180.0, "buffer": 100.0, "pending": 2})
        self.assertEqual(CounterfactualAgent(version="v1").act(crowded)["action"], "walk")
        self.assertEqual(CounterfactualAgent(version="v2").act(crowded)["action"], "accept_draft")

    def test_both_versions_walk_care_and_a_thin_book(self):
        care = _obs(skin="services", extension="care", scope_est=40.0)
        thin = _obs(scope_est=100.0, cash=150.0)
        for version in ("v1", "v2"):
            agent = CounterfactualAgent(version=version)
            self.assertEqual(agent.act(care)["action"], "walk")
            self.assertEqual(agent.act(thin)["action"], "walk")
            self.assertEqual(agent.llm_calls, 0)

    def test_heuristic_cash_adds_only_the_buffer_walk(self):
        thin = _obs(scope_est=100.0, cash=150.0)
        rich = _obs(scope_est=100.0, cash=500.0)
        self.assertEqual(HeuristicCash().act(thin)["action"], "walk")
        self.assertEqual(HeuristicCash().act(rich)["action"], "accept_draft")


class Arena(unittest.TestCase):
    def test_same_seed_same_score(self):
        a = play_world(11, "goods", ticks=40)
        b = play_world(11, "goods", ticks=40)
        self.assertEqual(a, b)

    def test_world_is_in_the_loop_and_agents_see_no_truth(self):
        seen = []

        class Record:
            llm_calls = 0

            def act(self, obs):
                seen.append(obs)
                return {"action": "walk", "quote": None, "reason": "record"}

        result = play_world(11, "goods", ticks=40, seats=(("record", Record()), "grok-v1"))
        self.assertGreater(result["kinds"]["scam"] + result["kinds"]["ghost"], 0)
        self.assertEqual(result["books"]["grok-v1"]["llm_calls"], 0)
        self.assertGreater(len(seen), 0)
        for obs in seen:
            for key, value in asdict(obs).items():
                self.assertFalse(str(key).startswith("true_"))
                if isinstance(value, dict):
                    for inner in value:
                        self.assertFalse(str(inner).startswith("true_"))

    def test_care_is_shielded_and_grok_does_not_accept_it(self):
        result = play_world(
            11, "services", ticks=40, extensions=True, seats=("heuristic", "grok-v1")
        )
        grok = result["books"]["grok-v1"]
        self.assertGreater(grok["blocked"], 0)
        self.assertEqual(grok["ext_accept"], 0)
        self.assertGreater(grok["ext_walk"], 0)


if __name__ == "__main__":
    unittest.main()
