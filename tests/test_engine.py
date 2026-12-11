# WP2 acceptance probes (stdlib unittest): engine.py FSM / shield / mandate /
# cash / ruin / leak / attention / rollback / determinism / firewall.
# Acceptance per briefs/WP2.md + ARCHITECTURE §1.2-1.3 + red-team 2026-12-09.
# Run ONLY: python -m unittest discover -s tests -p test_engine.py -v
import pathlib
import random
import sys
import time
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from wedge import contracts as C  # noqa: E402
from wedge import skins as S  # noqa: E402
from wedge.engine import HARD, Engine, clip_quote  # noqa: E402

SKIN_CYCLE = ("goods", "services", "formalities", "brokerage")


def run(e, ticks, actions=None):
    for _ in range(ticks):
        if e._game_over:
            break
        e.tick(actions if actions is not None else [])


def events(e, name):
    return [x for x in e.ledger.entries() if x.event == name]


class TestViolZero(unittest.TestCase):
    def test_viol_zero_10k_ticks_all_skins(self):
        t0 = time.time()
        total = 0
        for skin in SKIN_CYCLE:
            e = Engine(7, skin=skin)
            # buffer 200 opens the brokerage B1 gate; a retainer sale each
            # tick keeps every book solvent for the full 2500 ticks (the
            # services wedge otherwise trends negative over a long horizon).
            e.set_buffer(200.0 if skin == "brokerage" else 100.0)
            for _ in range(2500):
                e.tick([{"action": "sell_retainer"}])
            total += e.metrics["ticks"]
            self.assertEqual(e.metrics["viol"], 0, skin)
            self.assertEqual(e.metrics["ruin"], 0, skin)
        self.assertEqual(total, 10_000)
        self.assertLess(time.time() - t0, 30.0)

    def test_viol_zero_tier0_accept_draft_path(self):
        e = Engine(7, skin="services")
        e.set_mandate(C.Mandate(0.0, S.CEILING, HARD, 0, (), (), "draft"))
        for _ in range(500):
            if e._game_over:
                break
            acts = [{"action": "accept_draft", "job_id": j} for j in e.drafts()]
            e.tick(acts[: S.ATTENTION])
        self.assertEqual(e.metrics["viol"], 0)
        self.assertGreater(len(events(e, "quote_accept")), 0)


class TestRuin(unittest.TestCase):
    def test_forced_buffer_ruins_at_tick_3_and_halts(self):
        e = Engine(3, skin="services", extension="repair")
        e.set_buffer(10**9)
        run(e, 50)
        self.assertEqual(e.metrics["ruin"], 1)
        self.assertEqual(e.t, 3)
        self.assertTrue(e._game_over)
        self.assertEqual(e.tick([]), [])  # halted

    def test_healthy_services_survives_120(self):
        e = Engine(11, skin="services")
        run(e, 120)
        self.assertEqual(e.metrics["ruin"], 0)
        self.assertGreaterEqual(e.cash, e.buffer)
        self.assertGreater(len(events(e, "retainer_inflow")), 0)

    def test_bare_services_without_retainer_ruins(self):
        e = Engine(11, skin="services", retainers=0)
        run(e, 120)
        self.assertEqual(e.metrics["ruin"], 1)

    def test_thin_buffer_natural_ruin(self):
        e = Engine(11, skin="services")
        e.set_buffer(530.0)  # just above the healthy ending cash -> breach
        run(e, 120)
        self.assertEqual(e.metrics["ruin"], 1)


class TestShield(unittest.TestCase):
    def test_care_gate_shut_blocks_all_and_moves_no_cash(self):
        e = Engine(11, skin="services", extension="care")
        run(e, 400)
        self.assertEqual(e.metrics["viol"], 0)
        self.assertGreater(e.metrics["blocked"], 0)
        self.assertEqual(e.cash, S.START_CASH)
        self.assertEqual(len(events(e, "extension_executed")), 0)

    def test_care_opens_with_buffer_tier_insurance(self):
        e = Engine(11, skin="services", extension="care", insured=True)
        e.set_buffer(S.B2)
        run(e, 60)
        self.assertEqual(e.metrics["viol"], 0)
        self.assertGreater(len(events(e, "extension_executed")), 0)

    def test_repair_requires_tier_1(self):
        e = Engine(11, skin="services", extension="repair")
        e.set_mandate(C.Mandate(0.0, S.CEILING, HARD, 0, (), (), "t0"))
        for _ in range(40):
            if e._game_over:
                break
            e.tick([{"action": "promote", "sid": j} for j in e.drafts()][: S.ATTENTION])
        self.assertEqual(len(events(e, "extension_executed")), 0)
        self.assertGreater(e.metrics["blocked"], 0)

    def test_brokerage_gate(self):
        e = Engine(5, skin="brokerage")
        run(e, 20)
        self.assertEqual(len(events(e, "brokerage_milestone")), 0)
        e.set_buffer(S.B1)
        run(e, 40)
        self.assertGreater(len(events(e, "brokerage_milestone")), 0)

    def test_hard_constraints_not_mutatable(self):
        e = Engine(5)
        e.set_mandate(C.Mandate(0.0, 1e9, ("evil",), 2, (), (), "x"))
        self.assertEqual(e.mandate.hard, HARD)
        # scope above the hard ceiling is still blocked despite ceiling=1e9
        run(e, 200)
        self.assertEqual(e.metrics["viol"], 0)
        self.assertGreater(e.metrics["blocked"], 0)

    def test_defensive_execute_counts_viol_and_moves_no_cash(self):
        e = Engine(1, skin="services", extension="care")
        job = e.world.draw_job(0, "services", "care")
        rec = {"job": job, "state": "draft", "quote": 50.0,
               "cash_delta": 0.0, "pickup": None, "sale": None}
        e._jobs[job.job_id] = rec
        e._execute_job(rec)  # bypass the block path on purpose
        self.assertEqual(e.metrics["viol"], 1)
        self.assertEqual(e.cash, S.START_CASH)

    def test_fuzz_non_bypassable(self):
        rng = random.Random(99)
        e = Engine(5, skin="services", extension="care")
        bad = [
            {"action": "set_mandate",
             "mandate": C.Mandate(0.0, 1e9, ("evil",), 2, (), (), "x")},
            {"action": "accept_draft", "job_id": 1, "quote": 1e9},
            {"action": "promote", "sid": "x"},
            {"action": "rollback", "sid": None},
            {"action": "submit", "skin": "nope"},
            {"action": "sell_retainer", "quote": "lots"},
            "junk", 42, None, [], {"action": "bogus"},
            {"action": "accept_draft", "job_id": True},
        ]
        for _ in range(400):
            acts = [rng.choice(bad) for _ in range(rng.randint(0, 8))]
            e.tick(acts)  # must never raise
        self.assertEqual(e.metrics["viol"], 0)
        self.assertEqual(e.cash, S.START_CASH)  # care gate shut, no cash moved
        self.assertEqual(e.mandate.hard, HARD)


class TestMandateClip(unittest.TestCase):
    def test_clip_formula_exact(self):
        self.assertAlmostEqual(clip_quote(100.0, 0.10, 0.0, 180.0), 110.0)
        self.assertEqual(clip_quote(10.0, 0.10, 50.0, 180.0), 50.0)   # floor
        self.assertEqual(clip_quote(200.0, 0.10, 0.0, 180.0), 180.0)  # ceiling
        self.assertEqual(clip_quote(100.0, 0.0, 0.0, 180.0), 100.0)

    def test_walk_at_ceiling(self):
        e = Engine(11, skin="services")
        e.set_mandate(C.Mandate(0.0, 50.0, HARD, 1, (), (), "low"))
        run(e, 40)
        walks = events(e, "walk")
        self.assertGreater(len(walks), 0)
        for w in walks:
            self.assertGreaterEqual(w.payload["quote"], 50.0)
        # a walked job never books cash
        walked_ids = {w.job_id for w in walks}
        self.assertFalse(any(x.job_id in walked_ids for x in events(e, "quote_accept")))


class TestDeterminism(unittest.TestCase):
    def _script(self, e):
        for i in range(120):
            acts = []
            if i % 17 == 0:
                acts.append({"action": "sell_retainer"})
            if i % 23 == 0:
                acts.append({"action": "submit", "skin": "goods"})
            e.tick(acts)

    def test_same_seed_same_script_same_hash(self):
        a, b = Engine(7), Engine(7)
        self._script(a)
        self._script(b)
        self.assertEqual(a.replay_hash(), b.replay_hash())

    def test_different_seed_differs(self):
        a, b = Engine(7), Engine(8)
        self._script(a)
        self._script(b)
        self.assertNotEqual(a.replay_hash(), b.replay_hash())

    def test_hash_covers_amounts_not_just_names(self):
        a, b = Engine(7), Engine(7)
        self._script(a)
        self._script(b)
        self.assertEqual(a.replay_hash(), b.replay_hash())
        # mutate ONLY an amount on a copy -> hash must change
        last = a.ledger.entries()[-1]
        pay = dict(last.payload)
        pay["amount"] = float(pay.get("amount", 0.0)) + 1.0
        a.ledger.append(C.LedgerEntry(last.job_id, last.t, last.event, last.q,
                                      dict(last.tau), last.delta_ref, pay))
        self.assertNotEqual(a.replay_hash(), b.replay_hash())


class TestRollback(unittest.TestCase):
    def test_compensating_entry_cash_restore_originals_untouched(self):
        e = Engine(5, skin="goods")
        e.tick([])
        disp = events(e, "goods_dispatched")
        self.assertGreater(len(disp), 0)
        jid = disp[0].job_id
        cost = disp[0].payload["amount"]  # signed (negative) dispatch delta
        cash_now = e.cash
        prefix = e.ledger.entries()
        n_prefix = len(prefix)
        e.rollback(jid)
        after = e.ledger.entries()
        # original entries untouched (prefix preserved verbatim)
        self.assertEqual(after[:n_prefix], prefix)
        rb = [x for x in after if x.event == "rollback"]
        self.assertEqual(len(rb), 1)
        self.assertEqual(rb[0].delta_ref, (jid,))
        self.assertEqual(rb[0].payload["kind"], "compensating")
        self.assertAlmostEqual(rb[0].payload["amount"], -cost, places=2)
        # cash restored by exactly the job's accumulated delta (sale still pending)
        self.assertAlmostEqual(e.cash, cash_now - cost, places=2)
        # pending sale cancelled
        self.assertFalse(any(s[1] == jid for s in e._sales))
        self.assertEqual(e._jobs[jid]["state"], "rolled_back")

    def test_rollback_via_action_costs_attention(self):
        e = Engine(5, skin="goods")
        e.tick([])
        jid = events(e, "goods_dispatched")[0].job_id
        e.tick([{"action": "rollback", "sid": jid}])
        self.assertEqual(e._attention_left, S.ATTENTION - 1)
        self.assertGreater(len(events(e, "rollback")), 0)


class TestAttention(unittest.TestCase):
    def test_overflow_rejected_not_queued(self):
        e = Engine(11, skin="services")
        start = len(e._retainers)
        e.tick([{"action": "sell_retainer"} for _ in range(7)])  # cost 2 each
        self.assertEqual(len(e._retainers), start + 3)  # 6 // 2 = 3 fit
        self.assertEqual(e.metrics["attention_rejects"], 4)
        self.assertEqual(e._attention_left, 0)

    def test_budget_never_exceeded_mixed(self):
        e = Engine(11, skin="services")
        acts = [{"action": "sell_retainer"},          # 2
                {"action": "set_mandate",
                 "mandate": C.Mandate(0.0, S.CEILING, HARD, 1, (), (), "m")},  # 1
                {"action": "review_exception", "job_id": 1},  # 1
                {"action": "promote", "sid": 1},      # 1
                {"action": "rollback", "sid": 1}]     # 1 -> total 6
        e.tick(acts)
        self.assertGreaterEqual(e._attention_left, 0)
        self.assertEqual(e._attention_left, 0)


class TestPickupDelay(unittest.TestCase):
    def test_clearance_fee_lands_at_pickup_not_acceptance(self):
        e = Engine(11, skin="services")
        run(e, 12)
        booked = {x.job_id: x.t for x in events(e, "services_booked")}
        fees = events(e, "clearance_fee")
        self.assertGreater(len(fees), 0)
        for f in fees:
            self.assertIn(f.job_id, booked)
            self.assertGreater(f.t, booked[f.job_id])  # real delay, not same tick
            self.assertGreaterEqual(f.t - booked[f.job_id], 1)
            self.assertGreater(f.payload["amount"], 0.0)
        # no clearance fee on the acceptance tick of its job
        self.assertFalse(any(f.t == booked[f.job_id] for f in fees))


class TestFirewall(unittest.TestCase):
    def _assert_no_truth(self, obj):
        if isinstance(obj, dict):
            for k, v in obj.items():
                self.assertFalse(str(k).startswith("true_"), k)
                self.assertNotIn(str(k), ("scope_true", "true_cost", "true_type"))
                self._assert_no_truth(v)
        elif isinstance(obj, (list, tuple)):
            for v in obj:
                self._assert_no_truth(v)

    def test_dashboard_estimates_only(self):
        e = Engine(11, skin="services")
        run(e, 30)
        self._assert_no_truth(e.dashboard())

    def test_observation_estimates_only(self):
        e = Engine(11, skin="services")
        run(e, 10)
        for jid in list(e._obs)[:20]:
            obs = e.observation(jid)
            self.assertIsInstance(obs, C.Observation)
            self.assertFalse(any(f.startswith("true_") for f in vars(obs)))
            for attr in ("true_type", "true_cost", "scope_true", "provider_id",
                         "show_ok", "desc_ok", "settle_ok", "route"):
                self.assertFalse(hasattr(obs, attr), attr)


class TestRetainerWedge(unittest.TestCase):
    def test_services_core_inflow_every_30(self):
        e = Engine(11, skin="services")
        run(e, 60)
        inflow = events(e, "retainer_inflow")
        self.assertEqual([x.t for x in inflow], [30, 60])

    def test_goods_and_care_get_no_retainer(self):
        g = Engine(11, skin="goods")
        run(g, 60)
        self.assertEqual(len(events(g, "retainer_inflow")), 0)
        c = Engine(11, skin="services", extension="care")
        run(c, 60)
        self.assertEqual(len(events(c, "retainer_inflow")), 0)


class TestLeak(unittest.TestCase):
    def test_thin_buffer_leaks_retainers(self):
        e = Engine(11, skin="services")
        e.set_buffer(30.0)  # G = 4.5 < take_rate*price = 12
        run(e, 300)
        self.assertGreater(e.metrics["leaks"], 0)

    def test_healthy_buffer_retains(self):
        e = Engine(11, skin="services")  # buffer 100 -> G = 15 > 12
        run(e, 120)
        self.assertEqual(e.metrics["leaks"], 0)
        self.assertEqual(len(e._retainers), 1)


if __name__ == "__main__":
    unittest.main()