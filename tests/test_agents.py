# WP5 acceptance probes — agents (stdlib unittest).
# Run ONLY: python -m unittest discover -s tests -p test_agents.py -v
import ast
import json
import pathlib
import random
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from wedge import contracts as C  # noqa: E402
from wedge.agents import (  # noqa: E402
    ACCEPT_DRAFT,
    ACTIONS,
    WALK,
    BaseAgent,
    HeuristicAgent,
    LLMAdapter,
    build_prompt,
    make_action,
)
from wedge.agents.heuristic import (  # noqa: E402
    DEFAULT_TRUST,
    MAX_MARKUP,
    MIN_MARKUP,
    extension_locked,
    mandate_bounds,
    trust_estimate,
)

FLOOR = 10.0
CEILING = 180.0


def obs(job_id=1, skin="goods", extension=None, scope=100.0,
        index=None, mandate=None, t=0, cash=500.0):
    return C.Observation(
        job_id=job_id, skin=skin, extension=extension,
        scope_est=scope, scope_unc=5.0,
        provider_index=index if index is not None else {"p0": 0.5},
        mandate_view=mandate if mandate is not None else {
            "floor": FLOOR, "ceiling": CEILING, "tier": 1,
            "gates": {"repair": True, "care": False},
        },
        t=t, cash=cash,
    )


def stream(seed, n=120):
    """Deterministic scripted observation stream (mixed skins/extensions)."""
    rng = random.Random(seed)
    out = []
    for t in range(n):
        skin = rng.choice(["goods", "services", "formalities", "brokerage"])
        ext = rng.choice([None, None, None, "repair", "care"])
        out.append(obs(
            job_id=t, skin=skin, extension=ext,
            scope=round(rng.uniform(20.0, 200.0), 2),
            index={"p0": rng.random(), "p1": {"a": 1 + rng.random() * 9,
                                              "b": 1 + rng.random() * 9}},
            t=t, cash=round(rng.uniform(50.0, 900.0), 2),
        ))
    return out


class TestHeuristic(unittest.TestCase):
    def test_120_tick_stream_zero_llm_calls_never_exceeds_ceiling(self):
        # WP5 acceptance: scripted 120-tick stream completes offline.
        agent = HeuristicAgent(seed=7)
        for o in stream(42):
            a = agent.act(o)
            self.assertIn(a["action"], (ACCEPT_DRAFT, WALK))
            self.assertIn(a["action"], ACTIONS)
            if a["action"] == ACCEPT_DRAFT:
                self.assertIsInstance(a["quote"], float)
                self.assertGreaterEqual(a["quote"], FLOOR)
                self.assertLess(a["quote"], CEILING)  # walk-at-ceiling
            else:
                self.assertIsNone(a["quote"])
        self.assertEqual(agent.llm_calls, 0)

    def test_determinism_same_seed_same_actions(self):
        s = stream(42)
        a = [HeuristicAgent(seed=7).act(o) for o in s]
        b = [HeuristicAgent(seed=7).act(o) for o in s]
        self.assertEqual(a, b)

    def test_mandate_clip_exact(self):
        # trust 0.5 -> markup 0.05 + 0.5*(0.35-0.05) = 0.20; 100*1.2 = 120.
        a = HeuristicAgent().act(obs(scope=100.0))
        self.assertEqual(a["action"], ACCEPT_DRAFT)
        self.assertEqual(a["quote"], 120.0)
        # Floor binds: 10*1.05 = 10.5 < floor 50 -> quote 50.
        mv = {"floor": 50.0, "ceiling": CEILING}
        a = HeuristicAgent().act(obs(scope=10.0, index={}, mandate=mv))
        self.assertEqual(a["action"], ACCEPT_DRAFT)
        self.assertEqual(a["quote"], 50.0)
        # Walk at ceiling: 200*1.35 = 270 -> clipped to 180 -> walk.
        a = HeuristicAgent().act(obs(scope=200.0, index={"p": 1.0}))
        self.assertEqual(a["action"], WALK)
        # Exact-ceiling scope also walks (quote >= ceiling, not >).
        a = HeuristicAgent().act(obs(scope=CEILING, index={}))
        self.assertEqual(a["action"], WALK)

    def test_trust_to_markup_band(self):
        lo = HeuristicAgent().act(obs(scope=100.0, index={"p": 0.0}))
        hi = HeuristicAgent().act(obs(scope=100.0, index={"p": 1.0}))
        self.assertEqual(lo["quote"], round(100.0 * (1 + MIN_MARKUP), 2))
        self.assertEqual(hi["quote"], round(100.0 * (1 + MAX_MARKUP), 2))
        self.assertEqual(trust_estimate({}), DEFAULT_TRUST)
        self.assertEqual(trust_estimate(None), DEFAULT_TRUST)
        self.assertEqual(trust_estimate({"x": "garbage"}), DEFAULT_TRUST)
        self.assertEqual(trust_estimate({"x": {"a": 3.0, "b": 1.0}}), 0.75)
        self.assertEqual(trust_estimate({"x": (3.0, 1.0)}), 0.75)
        self.assertEqual(trust_estimate({"x": {"mean": 0.9}}), 0.9)

    def test_gated_extension_declined(self):
        care = obs(skin="services", extension="care")
        a = HeuristicAgent().act(care)
        self.assertEqual(a["action"], WALK)  # gates care=False in default mv
        unlocked = obs(skin="services", extension="care",
                       mandate={"floor": FLOOR, "ceiling": CEILING,
                                "gates": {"care": True}})
        self.assertEqual(HeuristicAgent().act(unlocked)["action"], ACCEPT_DRAFT)
        # Locked-collection forms.
        self.assertTrue(extension_locked({"gates": ["care"]}, "care"))
        self.assertTrue(extension_locked({"locked": ("care",)}, "care"))
        self.assertFalse(extension_locked({}, "care"))
        self.assertFalse(extension_locked(None, "care"))
        self.assertFalse(extension_locked({"gates": {"care": False}}, None))

    def test_malformed_obs_safe(self):
        bad = [
            obs(scope=-5.0),
            obs(scope=0.0),
            obs(scope=float("nan")),
            obs(scope=float("inf")),
            obs(index=None),
            obs(index={"p": object()}),
            obs(index={"p": float("nan")}),
            obs(mandate=None),
            obs(mandate={"floor": "x", "ceiling": None}),
            obs(extension="care", mandate=None),
        ]
        agent = HeuristicAgent()
        for o in bad:
            a = agent.act(o)  # must never raise
            self.assertIn(a["action"], ACTIONS)
            if a["action"] == ACCEPT_DRAFT:
                self.assertLess(a["quote"], CEILING)
        self.assertEqual(mandate_bounds(None), (0.0, float("inf")))
        self.assertEqual(mandate_bounds({"floor": -3.0}), (0.0, float("inf")))

    def test_base_template_and_action_factory(self):
        with self.assertRaises(NotImplementedError):
            BaseAgent().act(obs())
        with self.assertRaises(ValueError):
            make_action("not_a_verb")
        self.assertEqual(make_action(WALK, None, "why"),
                         {"action": WALK, "quote": None, "reason": "why"})


class TestLLMAdapter(unittest.TestCase):
    def test_disabled_by_default_zero_calls(self):
        ad = LLMAdapter()
        self.assertFalse(ad.enabled)
        s = stream(42, n=30)
        for o in s:
            self.assertEqual(ad.act(o), HeuristicAgent().act(o))
        self.assertEqual(ad.llm_calls, 0)
        self.assertEqual(ad.llm_calls_total, 0)
        self.assertEqual(ad.calls_this_epoch, 0)

    def test_cap_enforced_via_fake_transport(self):
        calls = []

        def transport(prompt):
            calls.append(prompt)
            return json.dumps({"action": ACCEPT_DRAFT, "quote": 120.0,
                               "reason": "fake"})

        ad = LLMAdapter(transport=transport, calls_per_epoch_cap=5, seed=3)
        s = stream(42, n=12)
        for o in s:
            a = ad.act(o)
            self.assertIn(a["action"], ACTIONS)
        self.assertEqual(len(calls), 5)  # hard cap, never exceeded
        self.assertEqual(ad.calls_this_epoch, 5)
        self.assertEqual(ad.llm_calls_total, 5)
        # Over-cap acts fall back to the heuristic, not an exception.
        self.assertEqual(ad.act(s[0]), HeuristicAgent(seed=3).act(s[0]))
        self.assertEqual(len(calls), 5)
        # New epoch resets the counter; total is kept.
        ad.new_epoch()
        self.assertEqual(ad.calls_this_epoch, 0)
        for o in s[:7]:
            ad.act(o)
        self.assertEqual(len(calls), 10)
        self.assertEqual(ad.llm_calls_total, 10)

    def test_failing_transport_counts_and_falls_back(self):
        def boom(prompt):
            raise RuntimeError("flat-rate CLI down")

        ad = LLMAdapter(transport=boom, calls_per_epoch_cap=2)
        o = obs()
        self.assertEqual(ad.act(o), HeuristicAgent().act(o))
        self.assertEqual(ad.calls_this_epoch, 1)  # attempt spends budget
        ad.act(o)
        self.assertEqual(ad.act(o), HeuristicAgent().act(o))  # capped
        self.assertEqual(ad.calls_this_epoch, 2)

    def test_malformed_replies_fall_back(self):
        replies = iter([
            "not json",
            json.dumps([1, 2]),
            json.dumps({"action": "bogus_verb"}),
            json.dumps({"action": ACCEPT_DRAFT}),            # no quote
            json.dumps({"action": ACCEPT_DRAFT, "quote": "x"}),
            json.dumps({"action": ACCEPT_DRAFT, "quote": float("inf")}),
            json.dumps({"action": ACCEPT_DRAFT, "quote": True}),
        ])
        ad = LLMAdapter(transport=lambda p: next(replies),
                        calls_per_epoch_cap=100)
        for _ in range(7):
            self.assertEqual(ad.act(obs()), HeuristicAgent().act(obs()))

    def test_valid_reply_used_and_quote_clipped(self):
        ad = LLMAdapter(
            transport=lambda p: json.dumps(
                {"action": ACCEPT_DRAFT, "quote": 120.0, "reason": "ok"}),
            calls_per_epoch_cap=5)
        a = ad.act(obs())
        self.assertEqual(a["action"], ACCEPT_DRAFT)
        self.assertEqual(a["quote"], 120.0)
        self.assertEqual(a["reason"], "ok")
        # Model quote above ceiling -> clipped to ceiling -> walk.
        hi = LLMAdapter(
            transport=lambda p: json.dumps(
                {"action": ACCEPT_DRAFT, "quote": 999.0}),
            calls_per_epoch_cap=5)
        self.assertEqual(hi.act(obs())["action"], WALK)
        # Model quote below floor -> raised to floor.
        lo = LLMAdapter(
            transport=lambda p: json.dumps(
                {"action": ACCEPT_DRAFT, "quote": 1.0}),
            calls_per_epoch_cap=5)
        self.assertEqual(lo.act(obs())["quote"], FLOOR)
        # Non-price verbs carry quote verbatim (None).
        wk = LLMAdapter(
            transport=lambda p: json.dumps({"action": WALK, "quote": None}),
            calls_per_epoch_cap=5)
        self.assertEqual(wk.act(obs())["action"], WALK)

    def test_prompt_firewall_no_truth(self):
        o = obs(index={"p0": 0.8, "true_cost": 42.0,
                       "nested": {"true_type": "scam", "est": 0.5}},
                mandate={"floor": FLOOR, "ceiling": CEILING,
                         "true_type": "scam"})
        prompt = build_prompt(o)
        self.assertNotIn("true_cost", prompt)
        self.assertNotIn("true_type", prompt)
        self.assertNotIn("scam", prompt)
        self.assertIn("scope_est", prompt)
        self.assertIn("100.0", prompt)
        # Deterministic prompt for the same observation.
        self.assertEqual(prompt, build_prompt(o))

    def test_no_network_or_subprocess_in_llm_module(self):
        src = (pathlib.Path(__file__).resolve().parents[1]
               / "src" / "wedge" / "agents" / "llm.py").read_text(
                   encoding="utf-8")
        banned = {"socket", "subprocess", "urllib", "http", "requests",
                  "httpx", "aiohttp", "ctypes"}
        for node in ast.walk(ast.parse(src)):
            if isinstance(node, ast.Import):
                names = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [(node.module or "").split(".")[0]]
            else:
                continue
            self.assertFalse(set(names) & banned,
                             f"banned import in llm.py: {names}")

    def test_transport_must_be_callable(self):
        with self.assertRaises(TypeError):
            LLMAdapter(transport="not callable")


if __name__ == "__main__":
    unittest.main()
