import unittest

from src.core.exit_policy import ExitPolicy
from src.core.trading_costs import TradingCosts


def _policy(**kw):
    return ExitPolicy(costs=TradingCosts(), **kw)


class PlanEntryTest(unittest.TestCase):
    def test_atr_based_stop_and_target(self):
        p = _policy()
        plan = p.plan_entry(10000, atr_pct=0.04)
        # 손절폭 = 0.45 × 4% = 1.8%
        self.assertAlmostEqual(plan["stop_pct"], 0.018)
        self.assertAlmostEqual(plan["stop_price"], 10000 * (1 - 0.018))
        # 목표폭 = 1.5 × 1.8% = 2.7% (비용 하한 0.931% 충족, 상한 5% 이하)
        self.assertAlmostEqual(plan["target_pct"], 0.027)
        self.assertAlmostEqual(plan["target_price"], 10270.0)
        self.assertAlmostEqual(plan["trail_activation_pct"], 0.02)
        self.assertAlmostEqual(plan["trail_dist_pct"], 0.01)
        self.assertAlmostEqual(plan["breakeven_price"], p.costs.breakeven_price(10000))
        self.assertEqual(plan["trail_active"], False)
        self.assertIsNone(plan["trail_stop"])

    def test_min_and_max_clamps(self):
        p = _policy()
        quiet = p.plan_entry(10000, atr_pct=0.005)   # 0.225% → 최소 0.8%
        self.assertAlmostEqual(quiet["stop_pct"], 0.008)
        self.assertAlmostEqual(quiet["target_pct"], max(1.5 * 0.008, p.costs.round_trip_rate() + 0.005))
        self.assertAlmostEqual(quiet["trail_activation_pct"], 0.01)
        self.assertAlmostEqual(quiet["trail_dist_pct"], 0.006)

        wild = p.plan_entry(10000, atr_pct=0.10)     # 4.5% → 최대 3%
        self.assertAlmostEqual(wild["stop_pct"], 0.03)
        self.assertAlmostEqual(wild["target_pct"], 0.045)
        self.assertAlmostEqual(wild["trail_activation_pct"], 0.03)
        self.assertAlmostEqual(wild["trail_dist_pct"], 0.02)

    def test_fallback_when_atr_missing(self):
        p = _policy(stop_loss=0.015)
        plan = p.plan_entry(10000, atr_pct=None)
        self.assertAlmostEqual(plan["stop_pct"], 0.015)
        self.assertAlmostEqual(plan["target_pct"], 1.5 * 0.015)
        self.assertIsNone(plan["atr_pct"])

    def test_target_cannot_go_below_cost_breakeven_plus_margin(self):
        p = _policy(take_profit=0.01, risk_reward_ratio=1.0, min_net_margin=0.005)
        plan = p.plan_entry(10000, atr_pct=0.04)
        # risk_reward=1.8% 보다 비용+마진 하한(≈0.93%)이 낮으므로 1.8%가 유지되지만,
        # take_profit=1.0% 상한 때문에 1.0%로 잘린다. 하한이 상한보다 크면 하한이 우선한다.
        self.assertLessEqual(plan["target_pct"], 0.01 + 1e-12)
        p2 = _policy(take_profit=0.05, risk_reward_ratio=0.01, min_net_margin=0.005)
        plan2 = p2.plan_entry(10000, atr_pct=0.40)  # stop 3% → rr 0.03% < 비용하한
        self.assertAlmostEqual(plan2["target_pct"], p2.costs.round_trip_rate() + 0.005)


class TrailingAndBreakevenTest(unittest.TestCase):
    def _pos(self, **kw):
        p = _policy()
        pos = {"buy_price": 10000, "buy_time": 0.0, "qty": 1}
        pos.update(p.plan_entry(10000, atr_pct=0.03))  # stop 1.35%=9865, activation 1.5%, dist 0.75%
        pos.update(kw)
        return p, pos

    def test_breakeven_lock_after_one_r(self):
        p, pos = self._pos()
        risk = pos["risk_per_share"]  # 135원
        p.update_trailing(pos, 10000 + risk)   # +1R 도달 → 손절선을 본전으로 올림
        self.assertAlmostEqual(pos["stop_price"], p.costs.breakeven_price(10000))
        # +1.35%는 트레일링 활성화 기준(+1.5%)에 아직 못 미친다
        self.assertFalse(pos["trail_active"])

    def test_trailing_activates_and_trails_high(self):
        p, pos = self._pos()
        p.update_trailing(pos, 10200)  # +2% → 활성화(1.5%) 및 기준가 갱신
        self.assertTrue(pos["trail_active"])
        self.assertAlmostEqual(pos["trail_stop"], max(10200 * (1 - 0.0075), p.costs.breakeven_price(10000)))
        first_stop = pos["trail_stop"]
        p.update_trailing(pos, 10150)  # 고점 갱신 없음 → 기준가 유지
        self.assertAlmostEqual(pos["trail_stop"], first_stop)
        p.update_trailing(pos, 10400)  # 고점 갱신 → 기준가 상향
        self.assertGreater(pos["trail_stop"], first_stop)

    def test_trailing_stop_never_below_breakeven(self):
        p, pos = self._pos()
        p.update_trailing(pos, 10160)  # 활성화, dist 0.75% → 10081 > breakeven 10043
        self.assertGreaterEqual(pos["trail_stop"], p.costs.breakeven_price(10000))


class EvaluatePriceTest(unittest.TestCase):
    def _pos(self, **kw):
        p = _policy()
        pos = {"buy_price": 10000, "buy_time": 0.0, "qty": 1}
        pos.update(p.plan_entry(10000, atr_pct=0.04))  # stop 9820, target 10270
        pos.update(kw)
        return p, pos

    def test_stop_loss(self):
        p, pos = self._pos()
        exited, code, _ = p.evaluate_price(pos, 9800, now_ts=10)
        self.assertTrue(exited)
        self.assertEqual(code, "stop_loss")

    def test_breakeven_stop_code(self):
        p, pos = self._pos()
        pos["stop_price"] = p.costs.breakeven_price(10000)
        exited, code, _ = p.evaluate_price(pos, 10040, now_ts=10)
        self.assertTrue(exited)
        self.assertEqual(code, "breakeven_stop")

    def test_trailing_stop(self):
        p, pos = self._pos()
        pos["trail_active"] = True
        pos["trail_high"] = 10400
        pos["trail_stop"] = 10300
        exited, code, _ = p.evaluate_price(pos, 10290, now_ts=10)
        self.assertTrue(exited)
        self.assertEqual(code, "trailing_stop")

    def test_take_profit(self):
        p, pos = self._pos()
        exited, code, _ = p.evaluate_price(pos, 10300, now_ts=10)
        self.assertTrue(exited)
        self.assertEqual(code, "take_profit")

    def test_no_exit_in_middle(self):
        p, pos = self._pos()
        exited, code, _ = p.evaluate_price(pos, 10050, now_ts=10)
        self.assertFalse(exited)
        self.assertEqual(code, "")

    def test_time_stop_and_time_profit(self):
        p, pos = self._pos()
        pos["buy_time"] = 0.0
        # 순수익 < 1% → 시간 손절
        exited, code, _ = p.evaluate_price(pos, 10100, now_ts=10800 + 1)
        self.assertTrue(exited)
        self.assertEqual(code, "time_stop")
        # 순수익 ≥ 1% (소폭 상승이지만 1.5% 이상) → 시간 경과 익절
        exited, code, _ = p.evaluate_price(pos, 10250, now_ts=10800 + 1)
        self.assertTrue(exited)
        self.assertEqual(code, "time_profit")
        # 시간 전에는 시간 청산 없음
        exited, _, _ = p.evaluate_price(pos, 10100, now_ts=100)
        self.assertFalse(exited)


class CheckBarTest(unittest.TestCase):
    def _pos(self):
        p = _policy()
        pos = {"buy_price": 10000, "buy_time": 0.0, "qty": 1}
        pos.update(p.plan_entry(10000, atr_pct=0.04))  # stop 9820, target 10270
        return p, pos

    def test_stop_checked_before_target_in_same_bar(self):
        p, pos = self._pos()
        exited, code, _, fill = p.check_bar(pos, 10000, 10350, 9800, 10200, now_ts=10)
        self.assertTrue(exited)
        self.assertEqual(code, "stop_loss")
        self.assertAlmostEqual(fill, pos["stop_price"])

    def test_gap_down_fills_at_open(self):
        p, pos = self._pos()
        exited, code, _, fill = p.check_bar(pos, 9700, 9800, 9600, 9700, now_ts=10)
        self.assertTrue(exited)
        self.assertEqual(code, "gap_stop")
        self.assertAlmostEqual(fill, 9700)

    def test_target_fill_uses_open_if_gap_up(self):
        p, pos = self._pos()
        exited, code, _, fill = p.check_bar(pos, 10300, 10400, 10250, 10350, now_ts=10)
        self.assertTrue(exited)
        self.assertEqual(code, "take_profit")
        self.assertAlmostEqual(fill, 10300)

    def test_trailing_uses_prior_bar_level_and_updates_after(self):
        p, pos = self._pos()
        # 1봉째: 고점 10250(활성화·트레일 갱신), 청산 없음
        exited, _, _, _ = p.check_bar(pos, 10000, 10250, 9950, 10200, now_ts=10)
        self.assertFalse(exited)
        self.assertTrue(pos["trail_active"])
        trail_stop = pos["trail_stop"]
        # 2봉째: 저가가 기준선 이탈 → 트레일링 스탑
        exited, code, _, fill = p.check_bar(pos, 10200, 10220, trail_stop - 1, 10000, now_ts=20)
        self.assertTrue(exited)
        self.assertEqual(code, "trailing_stop")
        self.assertAlmostEqual(fill, trail_stop)

    def test_no_same_bar_trailing_using_same_bar_high(self):
        p, pos = self._pos()
        pos["target_price"] = 10500.0  # 목표가가 멀어 청산이 트레일링에만 달린 상황
        # 한 봉 안에서 고점 10400 찍고 저가 10200으로 밀린 경우,
        # 이 봉 고가로 만든 트레일 기준(10322)을 같은 봉에 적용하지 않는다(보수적).
        exited, code, _, _ = p.check_bar(pos, 10000, 10400, 10200, 10250, now_ts=10)
        self.assertFalse(exited)
        # 다음 봉에서 기준선 이탈 시 청산
        exited2, code2, _, _ = p.check_bar(pos, 10250, 10260, 10200, 10210, now_ts=20)
        self.assertTrue(exited2)
        self.assertEqual(code2, "trailing_stop")


if __name__ == "__main__":
    unittest.main()
