import unittest

from src.core.risk_guard import RiskGuard


class RiskGuardTest(unittest.TestCase):
    def _guard(self, **kw):
        g = RiskGuard(**kw)
        g.start_day("2026-12-19", equity=1_000_000)
        return g

    def test_fresh_day_allows_entry(self):
        g = self._guard()
        ok, reason = g.can_enter("005930", now=1_000_000)
        self.assertTrue(ok)
        self.assertEqual(reason, "")

    def test_stop_loss_sets_long_cooldown_for_same_code_only(self):
        g = self._guard(stop_loss_cooldown_minutes=1440)
        g.record_trade("005930", -15000, now=1_000_000, reason_code="stop_loss")
        ok, reason = g.can_enter("005930", now=1_000_000 + 60 * 60)   # 1시간 뒤
        self.assertFalse(ok)
        self.assertIn("쿨다운", reason)
        ok_other, _ = g.can_enter("000660", now=1_000_000 + 60)
        self.assertTrue(ok_other)
        # 24시간 뒤에는 해제
        ok_after, _ = g.can_enter("005930", now=1_000_000 + 24 * 3600 + 1)
        self.assertTrue(ok_after)

    def test_non_stop_loss_uses_short_cooldown(self):
        g = self._guard(loss_cooldown_minutes=30, stop_loss_cooldown_minutes=1440)
        g.record_trade("005930", -5000, now=1_000_000, reason_code="time_stop")
        self.assertFalse(g.can_enter("005930", now=1_000_000 + 60)[0])
        self.assertTrue(g.can_enter("005930", now=1_000_000 + 30 * 60 + 1)[0])

    def test_consecutive_losses_halt_for_day_and_win_resets_streak(self):
        g = self._guard(max_consecutive_losses=2, daily_loss_limit_pct=0.5)
        g.record_trade("A", 1000, now=100, reason_code="take_profit")
        self.assertEqual(g.consecutive_losses, 0)
        g.record_trade("A", -100, now=200, reason_code="stop_loss")
        self.assertEqual(g.consecutive_losses, 1)
        self.assertFalse(g.halted)
        g.record_trade("A", 500, now=300, reason_code="take_profit")
        self.assertEqual(g.consecutive_losses, 0)   # 승리 시 연속손실 초기화
        g.record_trade("B", -100, now=400, reason_code="stop_loss")
        g.record_trade("C", -100, now=500, reason_code="stop_loss")
        self.assertTrue(g.halted)
        self.assertIn("연속", g.halt_reason)
        ok, reason = g.can_enter("D", now=600)
        self.assertFalse(ok)
        self.assertIn("서킷브레이커", reason)
        # 새 날에는 해제된다
        g.start_day("2026-12-22", equity=1_000_000)
        self.assertFalse(g.halted)
        self.assertTrue(g.can_enter("D", now=700)[0])

    def test_daily_loss_limit_halts(self):
        g = self._guard(daily_loss_limit_pct=0.03, max_consecutive_losses=10)
        g.record_trade("A", -30001, now=100, reason_code="time_stop", equity=1_000_000)
        self.assertTrue(g.halted)
        self.assertIn("일일 최대 손실", g.halt_reason)

    def test_max_trades_per_day(self):
        g = self._guard(max_trades_per_day=2, max_consecutive_losses=10, daily_loss_limit_pct=0.5,
                        stop_loss_cooldown_minutes=0, loss_cooldown_minutes=0)
        g.record_trade("A", 100, now=100, reason_code="take_profit")
        g.record_trade("B", 100, now=200, reason_code="take_profit")
        ok, reason = g.can_enter("C", now=300)
        self.assertFalse(ok)
        self.assertIn("최대 거래횟수", reason)

    def test_volatility_inverse_scaling(self):
        g = self._guard(volatility_target_atr=0.03, volatility_scale_floor=0.35)
        self.assertAlmostEqual(g.volatility_scale(0.03), 1.0)
        self.assertAlmostEqual(g.volatility_scale(0.06), 0.5)
        self.assertAlmostEqual(g.volatility_scale(0.20), 0.35)   # 하한
        self.assertAlmostEqual(g.volatility_scale(0.01), 1.0)    # 상한
        self.assertEqual(g.volatility_scale(None), 1.0)
        self.assertEqual(g.volatility_scale(0), 1.0)

    def test_volatility_scaling_can_be_disabled(self):
        g = self._guard(volatility_target_atr=0)
        self.assertEqual(g.volatility_scale(0.10), 1.0)

    def test_set_day_start_equity_only_sets_once(self):
        g = RiskGuard()
        g.start_day("d1")
        g.set_day_start_equity(1_000_000)
        g.set_day_start_equity(999)
        self.assertEqual(g.day_start_equity, 1_000_000)

    def test_accepts_datetime_now(self):
        from datetime import datetime
        g = self._guard(stop_loss_cooldown_minutes=10)
        t0 = datetime(2026, 12, 19, 10, 0, 0)
        g.record_trade("A", -1, now=t0, reason_code="stop_loss")
        ok, _ = g.can_enter("A", now=datetime(2026, 12, 19, 10, 5, 0))
        self.assertFalse(ok)
        ok2, _ = g.can_enter("A", now=datetime(2026, 12, 19, 10, 11, 0))
        self.assertTrue(ok2)


if __name__ == "__main__":
    unittest.main()
