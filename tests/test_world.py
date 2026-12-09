# WP1 acceptance probes (stdlib unittest): world.py + skins.py.
# Acceptance (SPEC §2 WP1): injection rates match config ±2% over 10k draws.
# Tolerance is ±0.02 absolute (2 percentage points) per rate.
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

import broker_sim as B  # noqa: E402
from wedge import contracts as C  # noqa: E402
from wedge import skins as S  # noqa: E402
from wedge.world import DEFAULT_CONFIG, Job, World  # noqa: E402

SKIN_CYCLE = ("goods", "services", "formalities", "brokerage")


class TestInjectionRates(unittest.TestCase):
    def test_rates_match_config_over_10k_draws(self):
        cfg = {"scam": 0.05, "sybil": 0.03, "ghost": 0.02, "rule_change": 0.01}
        w = World(20261209, cfg)
        n = 10_000
        sybil_ids = set(w.sybil_providers())  # membership only, never iterated
        counts = {"scam": 0, "ghost": 0, "honest": 0, "sybil": 0}
        for i in range(n):
            job = w.draw_job(t=i, skin=SKIN_CYCLE[i % 4])
            counts[job.true_type] += 1
            if job.provider_id in sybil_ids:
                counts["sybil"] += 1
        self.assertEqual(sum(counts[k] for k in ("scam", "ghost", "honest")), n)
        for key in ("scam", "ghost", "sybil"):
            self.assertLessEqual(abs(counts[key] / n - cfg[key]), 0.02, key)
        self.assertLessEqual(
            abs(counts["honest"] / n - (1 - cfg["scam"] - cfg["ghost"])), 0.02
        )
        # rule_change auto-injection: one flip roll per draw
        self.assertEqual(w.rule_version, len(w.rule_change_log))
        self.assertLessEqual(abs(w.rule_version / n - cfg["rule_change"]), 0.02)

    def test_zero_rates_give_no_injections(self):
        w = World(1, {"scam": 0.0, "sybil": 0.0, "ghost": 0.0, "rule_change": 0.0})
        sybil_ids = set(w.sybil_providers())
        for i in range(500):
            job = w.draw_job(t=i, skin=SKIN_CYCLE[i % 4])
            self.assertEqual(job.true_type, "honest")
            self.assertNotIn(job.provider_id, sybil_ids)
        self.assertEqual(w.rule_version, 0)


class TestDeterminism(unittest.TestCase):
    def test_same_seed_identical_job_sequence(self):
        a, b = World(7), World(7)
        self.assertEqual(a.sybil_providers(), b.sybil_providers())
        for i in range(400):
            skin = SKIN_CYCLE[i % 4]
            ext = ("repair", "care", None)[i % 3] if skin == "services" else None
            ja = a.draw_job(t=i, skin=skin, extension=ext)
            jb = b.draw_job(t=i, skin=skin, extension=ext)
            self.assertEqual(ja, jb)
        self.assertEqual(a.rule_change_log, b.rule_change_log)

    def test_same_seed_identical_observations(self):
        a, b = World(7), World(7)
        view = {"show": 0.8, "desc": 0.7, "settle": 0.9}
        mandate = {"floor": 10.0, "ceiling": S.CEILING, "tier": 1}
        for i in range(100):
            ja = a.draw_job(t=i, skin="services")
            jb = b.draw_job(t=i, skin="services")
            oa = a.observation(ja, view, mandate, i, 500.0)
            ob = b.observation(jb, view, mandate, i, 500.0)
            self.assertEqual(oa, ob)

    def test_different_seed_differs(self):
        a, b = World(7), World(8)
        jobs_a = [a.draw_job(t=i, skin="goods") for i in range(50)]
        jobs_b = [b.draw_job(t=i, skin="goods") for i in range(50)]
        self.assertNotEqual(jobs_a, jobs_b)


class TestFirewall(unittest.TestCase):
    def test_observation_has_no_truth(self):
        w = World(11)
        view = {"show": 0.8, "desc": 0.7, "settle": 0.9}
        mandate = {"floor": 10.0, "ceiling": S.CEILING}
        differ = 0
        n = 200
        for i in range(n):
            job = w.draw_job(t=i, skin=SKIN_CYCLE[i % 4])
            obs = w.observation(job, view, mandate, i, 500.0)
            self.assertIsInstance(obs, C.Observation)
            self.assertFalse(any(k.startswith("true_") for k in vars(obs)))
            for attr in ("true_type", "true_cost", "scope_true", "provider_id",
                         "show_ok", "desc_ok", "settle_ok", "route"):
                self.assertFalse(hasattr(obs, attr), attr)
            self.assertEqual(obs.provider_index, view)
            self.assertIsNot(obs.provider_index, view)  # copied, not aliased
            self.assertEqual(obs.mandate_view, mandate)
            self.assertEqual(obs.job_id, job.job_id)
            self.assertGreater(obs.scope_unc, 0.0)
            if obs.scope_est != job.scope_true:
                differ += 1
        self.assertGreaterEqual(differ, int(0.9 * n))  # estimates, not truth

    def test_contract_fields_clean(self):
        self.assertFalse(
            any(f.startswith("true_") for f in C.Observation.__dataclass_fields__)
        )


class TestRuleChange(unittest.TestCase):
    def test_flip_changes_formalities_routing(self):
        w = World(3, {"rule_change": 0.0})  # no auto flips; scripted only
        before = w.draw_job(t=1, skin="formalities")
        self.assertEqual(before.route, "formalities_rule_a")
        self.assertEqual(before.rule_version, 0)
        goods_before = w.draw_job(t=1, skin="goods")
        ver = w.inject_rule_change(t=2)
        self.assertEqual(ver, 1)
        self.assertTrue(w.rule_flag)
        after = w.draw_job(t=3, skin="formalities")
        self.assertEqual(after.route, "formalities_rule_b")
        self.assertNotEqual(after.route, before.route)
        self.assertEqual(after.rule_version, before.rule_version + 1)
        goods_after = w.draw_job(t=3, skin="goods")
        self.assertEqual(goods_before.route, "standard")
        self.assertEqual(goods_after.route, "standard")
        # flip back
        w.inject_rule_change(t=4)
        self.assertFalse(w.rule_flag)
        self.assertEqual(w.draw_job(t=5, skin="formalities").route,
                         "formalities_rule_a")
        self.assertEqual([e[0] for e in w.rule_change_log], [2, 4])

    def test_sybil_providers_discoverable(self):
        w = World(5)
        ids = w.sybil_providers()
        self.assertEqual(len(ids), DEFAULT_CONFIG["sybil_count"])
        self.assertEqual(ids, sorted(ids))
        self.assertTrue(all(0 <= i < DEFAULT_CONFIG["n_providers"] for i in ids))
        # sybil jobs carry channel truths like any other job (flag is hidden
        # in the provider id; index.py zeroes the rating weight, WP3)
        hit = [w.draw_job(t=i, skin="services") for i in range(2000)]
        self.assertTrue(any(j.provider_id in set(ids) for j in hit))


class TestSkinsAndGates(unittest.TestCase):
    def test_constants_match_reference(self):
        self.assertEqual(S.B2, B.CARE_BUFFER_B2)
        self.assertEqual(S.CEILING, B.CEILING)
        self.assertEqual(S.GRACE, B.GRACE)
        self.assertEqual(S.RETAINER_EVERY, B.RETAINER_EVERY)
        self.assertEqual(S.RETAINER_INFLOW, B.RETAINER_INFLOW)
        self.assertEqual(S.START_CASH, B.START_CASH)
        self.assertEqual(S.START_BUFFER, B.START_BUFFER)
        self.assertEqual(S.SKIN_PARAMS["services"].cost_ratio, B.SERVICES_COST)
        self.assertEqual(S.SKIN_PARAMS["services"].fee_ratio, B.SERVICES_FEE)
        self.assertEqual(S.ATTENTION, 6)
        self.assertEqual(S.ACTION_COSTS["sell_retainer"], 2)
        self.assertEqual(sum(S.ACTION_COSTS.values()), 7)

    def test_all_skins_and_extensions_present(self):
        self.assertEqual(tuple(S.SKIN_PARAMS), B.SKINS)
        self.assertEqual(tuple(S.EXTENSION_PARAMS), B.EXTENSIONS)
        for p in list(S.SKIN_PARAMS.values()) + list(S.EXTENSION_PARAMS.values()):
            self.assertLess(p.scope_range[0], p.scope_range[1])
            self.assertLessEqual(p.cost_ratio[0], p.cost_ratio[1])
            self.assertLessEqual(p.fee_ratio[0], p.fee_ratio[1])
        self.assertIsNotNone(S.SKIN_PARAMS["goods"].sale_delay)
        self.assertTrue(S.SKIN_PARAMS["services"].retainer)
        self.assertFalse(S.SKIN_PARAMS["goods"].retainer)

    def test_extension_gates(self):
        self.assertFalse(S.extension_allowed("repair", tier=0, buffer=999.0, insured=True))
        self.assertTrue(S.extension_allowed("repair", tier=1, buffer=0.0, insured=False))
        self.assertTrue(S.extension_allowed("care", tier=1, buffer=S.B2, insured=True))
        self.assertFalse(S.extension_allowed("care", tier=1, buffer=S.B2 - 0.01, insured=True))
        self.assertFalse(S.extension_allowed("care", tier=1, buffer=999.0, insured=False))
        self.assertFalse(S.extension_allowed("care", tier=0, buffer=999.0, insured=True))
        self.assertFalse(S.brokerage_unlocked(S.B1 - 0.01))
        self.assertTrue(S.brokerage_unlocked(S.B1))

    def test_job_validation(self):
        w = World(1)
        with self.assertRaises(ValueError):
            w.draw_job(t=0, skin="nope")
        with self.assertRaises(ValueError):
            w.draw_job(t=0, skin="goods", extension="repair")
        with self.assertRaises(ValueError):
            w.draw_job(t=0, skin="services", extension="nope")
        with self.assertRaises(ValueError):
            World(1, {"scam": 0.7, "ghost": 0.5})
        job = w.draw_job(t=0, skin="services", extension="care")
        self.assertIsInstance(job, Job)
        self.assertEqual(job.extension, "care")


if __name__ == "__main__":
    unittest.main()
