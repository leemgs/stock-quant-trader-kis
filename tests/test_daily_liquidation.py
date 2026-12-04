import unittest

from src.strategies.extreme_growth_strategy import ExtremeGrowthStrategy


class _DummyBroker:
    """장 마감 청산 '판단'만 검증하므로 주문/시세 호출은 필요 없다."""


def _strategy(**extreme_growth_cfg):
    cfg = {"trading": {"extreme_growth": extreme_growth_cfg}}
    return ExtremeGrowthStrategy(_DummyBroker(), ["005930"], cfg)


def _pos(buy_price=10000, qty=1, is_margin=False):
    return {"qty": qty, "buy_price": buy_price, "is_margin": is_margin}


class DayTradingLiquidationTest(unittest.TestCase):
    """단타 모드(기본): 장 마감 시 손익과 무관하게 전량 청산한다."""

    def setUp(self):
        self.s = _strategy()  # force_daily_liquidation 기본 True

    def test_enabled_by_default(self):
        self.assertTrue(self.s.force_daily_liquidation)

    def test_losing_cash_position_is_liquidated(self):
        should_sell, reason = self.s.decide_close_liquidation(_pos(10000), current_price=9000)
        self.assertTrue(should_sell)
        self.assertIn("단타", reason)

    def test_winning_cash_position_is_liquidated(self):
        should_sell, _ = self.s.decide_close_liquidation(_pos(10000), current_price=11000)
        self.assertTrue(should_sell)

    def test_breakeven_cash_position_is_liquidated(self):
        should_sell, _ = self.s.decide_close_liquidation(_pos(10000), current_price=10000)
        self.assertTrue(should_sell)

    def test_margin_position_still_takes_priority(self):
        should_sell, reason = self.s.decide_close_liquidation(
            _pos(10000, is_margin=True), current_price=9000)
        self.assertTrue(should_sell)
        self.assertIn("미수", reason)

    def test_limit_up_overnight_is_disabled_under_day_trading(self):
        s = _strategy(limit_up_overnight=True)
        held = s.decide_limit_up_overnight(
            "005930", current_price=12950, limit_up_price=13000,
            orderbook_data={"limit_bid_remains": 100, "total_volume": 10})
        self.assertFalse(held)


class LegacyOvernightTest(unittest.TestCase):
    """force_daily_liquidation=false: 수익일 때만 마감 청산하던 구버전 동작."""

    def setUp(self):
        self.s = _strategy(force_daily_liquidation=False, round_trip_cost=0.005)

    def test_losing_cash_position_is_held_overnight(self):
        should_sell, reason = self.s.decide_close_liquidation(_pos(10000), current_price=9000)
        self.assertFalse(should_sell)
        self.assertIn("오버나잇", reason)

    def test_profit_below_round_trip_cost_is_held_overnight(self):
        # 왕복 비용 0.5% 미만의 미세 수익은 실질 손실이므로 청산하지 않는다.
        should_sell, _ = self.s.decide_close_liquidation(_pos(10000), current_price=10040)
        self.assertFalse(should_sell)

    def test_profit_above_round_trip_cost_is_liquidated(self):
        should_sell, reason = self.s.decide_close_liquidation(_pos(10000), current_price=10060)
        self.assertTrue(should_sell)
        self.assertIn("익절", reason)

    def test_margin_position_is_always_liquidated(self):
        should_sell, reason = self.s.decide_close_liquidation(
            _pos(10000, is_margin=True), current_price=9000)
        self.assertTrue(should_sell)
        self.assertIn("미수", reason)


class MissingMarginFlagTest(unittest.TestCase):
    def test_position_without_margin_flag_defaults_to_liquidation(self):
        """is_margin 정보가 없는 포지션은 안전하게 미수로 간주해 청산한다."""
        s = _strategy(force_daily_liquidation=False)
        pos = {"qty": 1, "buy_price": 10000}  # is_margin 없음
        should_sell, reason = s.decide_close_liquidation(pos, current_price=9000)
        self.assertTrue(should_sell)
        self.assertIn("미수", reason)


class RegimeWiringTest(unittest.TestCase):
    """전략이 새 시장 국면 설정을 실제로 넘겨받는지."""

    def test_defaults_watch_both_countries(self):
        s = _strategy()
        self.assertEqual(s.market_regime.indices, ["^KS11", "^KQ11", "^GSPC", "^IXIC"])
        self.assertEqual(s.market_regime.country_policy, "any")
        self.assertEqual(s.market_regime.entry_mode, "bull_only")

    def test_config_overrides_are_passed_through(self):
        cfg = {"trading": {
            "extreme_growth": {},
            "market_regime": {"indices": ["^GSPC"], "country_policy": "all",
                              "entry_mode": "not_bear"},
        }}
        s = ExtremeGrowthStrategy(_DummyBroker(), ["005930"], cfg)
        self.assertEqual(s.market_regime.indices, ["^GSPC"])
        self.assertEqual(s.market_regime.country_policy, "all")
        self.assertEqual(s.market_regime.entry_mode, "not_bear")


if __name__ == "__main__":
    unittest.main()


class BalanceSyncFailureTest(unittest.TestCase):
    """계좌 잔고 조회 실패가 로그 없이 묻히지 않는지 (조용한 실패 방지)."""

    class _FailingApi:
        def __init__(self, response):
            self.response = response

        def fetch_balance(self):
            return self.response

    class _Broker:
        def __init__(self, response):
            self.api = BalanceSyncFailureTest._FailingApi(response)

    def _run_sync(self, response):
        s = _strategy()
        s.broker = self._Broker(response)
        s.positions = {"005930": _pos(10000)}
        with self.assertLogs(level="ERROR") as logs:
            s.sync_positions_with_account()
        return s, "\n".join(logs.output)

    def test_api_error_is_logged_and_positions_are_kept(self):
        s, output = self._run_sync({"rt_cd": "9", "msg1": "HTTP Request failed: timed out"})
        self.assertIn("잔고 조회 실패", output)
        self.assertIn("timed out", output)
        # 조회에 실패했다고 보유 포지션을 날리면 안 된다.
        self.assertIn("005930", s.positions)

    def test_malformed_response_is_logged(self):
        _, output = self._run_sync(None)
        self.assertIn("비정상 응답 형식", output)

    def test_error_without_message_falls_back_to_rt_cd(self):
        _, output = self._run_sync({"rt_cd": "1"})
        self.assertIn("rt_cd=1", output)
