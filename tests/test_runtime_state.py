import os
import tempfile
import unittest

from src.core.risk_guard import RiskGuard
from src.core.runtime_state import (
    Heartbeat, Watchdog, load_risk_state, save_risk_state)


class RiskStatePersistenceTest(unittest.TestCase):
    """재시작해도 서킷브레이커·쿨다운·당일 거래 종목이 풀리지 않는지."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "risk_state.json")

    def tearDown(self):
        self.tmp.cleanup()

    def _halted_guard(self):
        g = RiskGuard(max_consecutive_losses=2, stop_loss_cooldown_minutes=1440)
        g.start_day("2026-12-29", equity=100_000)
        g.record_trade("005930", -500, now=1_000_000, reason_code="stop_loss")
        g.record_trade("000660", -300, now=1_000_100, reason_code="loss")
        self.assertTrue(g.halted)
        return g

    def test_same_day_restart_keeps_halt_and_traded_codes(self):
        g = self._halted_guard()
        self.assertTrue(save_risk_state(self.path, "2026-12-29", g, {"005930", "000660"},
                                        {"035720": {"qty": 1}}))

        fresh = RiskGuard(max_consecutive_losses=2, stop_loss_cooldown_minutes=1440)
        restored, traded, unknown = load_risk_state(self.path, "2026-12-29", fresh,
                                                    now_epoch=1_000_200)
        self.assertTrue(restored)
        self.assertTrue(fresh.halted)
        self.assertEqual(fresh.consecutive_losses, 2)
        self.assertEqual(fresh.trades_today, 2)
        self.assertAlmostEqual(fresh.daily_pnl, -800)
        self.assertEqual(traded, {"005930", "000660"})
        self.assertIn("035720", unknown)
        ok, _ = fresh.can_enter("005930", now=1_000_200)
        self.assertFalse(ok)

    def test_next_day_keeps_only_unexpired_cooldowns(self):
        g = self._halted_guard()
        save_risk_state(self.path, "2026-12-29", g, {"005930"})

        fresh = RiskGuard(max_consecutive_losses=2)
        # 다음 날, 손절 쿨다운(24시간)은 아직 남아 있는 시각
        restored, traded, unknown = load_risk_state(self.path, "2026-12-30", fresh,
                                                    now_epoch=1_000_000 + 3600)
        self.assertFalse(restored)
        self.assertFalse(fresh.halted)
        self.assertEqual(traded, set())
        self.assertIn("005930", fresh.cooldown_until)

        later = RiskGuard()
        load_risk_state(self.path, "2026-12-31", later, now_epoch=1_000_000 + 2 * 86400)
        self.assertNotIn("005930", later.cooldown_until)

    def test_missing_or_broken_file_is_safe(self):
        g = RiskGuard()
        self.assertEqual(load_risk_state(self.path, "2026-12-29", g), (False, set(), {}))
        with open(self.path, "w") as f:
            f.write("{broken")
        self.assertEqual(load_risk_state(self.path, "2026-12-29", g), (False, set(), {}))


class WatchdogTest(unittest.TestCase):
    def test_stall_triggers_callback_only_after_timeout(self):
        hb = Heartbeat(path="")
        hb.last_beat = 1000.0
        calls = []
        wd = Watchdog(hb, timeout=600, on_stall=calls.append)
        self.assertFalse(wd.check_once(now=1500.0))
        self.assertTrue(wd.check_once(now=1700.0))
        self.assertEqual(len(calls), 1)

    def test_heartbeat_writes_file(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "hb")
            hb = Heartbeat(path=path)
            hb.beat()
            self.assertTrue(os.path.exists(path))


if __name__ == "__main__":
    unittest.main()


class StrategyRestartTest(unittest.TestCase):
    """전략 객체가 재시작(새 인스턴스) 뒤에도 당일 정지 상태를 이어가는지."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._old = os.environ.get("RISK_STATE_FILE")
        os.environ["RISK_STATE_FILE"] = os.path.join(self.tmp.name, "state.json")

    def tearDown(self):
        if self._old is None:
            os.environ.pop("RISK_STATE_FILE", None)
        else:
            os.environ["RISK_STATE_FILE"] = self._old
        self.tmp.cleanup()

    def _strategy(self, broker):
        from src.strategies.extreme_growth_strategy import ExtremeGrowthStrategy
        return ExtremeGrowthStrategy(broker, ["005930"], {"trading": {"extreme_growth": {}}})

    def test_sell_then_restart_keeps_traded_and_loss_count(self):
        class _Broker:
            is_virtual = True

            def send_sell_order(self, code, qty, price, order_type="01"):
                return {"rt_cd": "0"}

        s = self._strategy(_Broker())
        s._restore_risk_state()
        s.positions["005930"] = {"qty": 1, "buy_price": 10000, "buy_time": 0, "is_margin": False}
        s.sell_position("005930", current_price=9800, profit=-200, reason="손절", exit_code="stop_loss")
        self.assertIn("005930", s.traded_today)

        s2 = self._strategy(_Broker())
        s2._restore_risk_state()
        self.assertIn("005930", s2.traded_today)
        self.assertEqual(s2.risk_guard.consecutive_losses, 1)
        self.assertEqual(s2.risk_guard.trades_today, 1)
        ok, _ = s2.risk_guard.can_enter("005930", now=__import__("time").time())
        self.assertFalse(ok, "손절 쿨다운도 재시작 뒤 유지되어야 한다")
