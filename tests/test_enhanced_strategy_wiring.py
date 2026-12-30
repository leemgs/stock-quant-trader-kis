import time
import unittest
from datetime import date, datetime, timedelta

from src.strategies.extreme_growth_strategy import ExtremeGrowthStrategy


class _Broker:
    def __init__(self):
        self.orders = []
        self.daily_calls = 0

    def send_sell_order(self, code, qty, price, order_type="01"):
        self.orders.append((code, qty, price, order_type))
        return {"rt_cd": "0", "msg1": "ok"}


class _Db:
    def __init__(self):
        self.logs = []

    def log_trade(self, code, type_, qty, price, profit=0, reason=None):
        self.logs.append({"code": code, "type": type_, "qty": qty, "price": price, "profit": profit,
                          "reason": reason})


class _DailyBroker(_Broker):
    def __init__(self, bars):
        super().__init__()
        self._bars = bars

    def get_daily_bars(self, code, days=40):
        self.daily_calls += 1
        return self._bars


def _strategy(broker=None, db=None, **eg):
    cfg = {"trading": {"max_trading_limit": 1_000_000, "max_stocks": 1, "extreme_growth": eg}}
    return ExtremeGrowthStrategy(broker or _Broker(), ["005930"], cfg, db=db)


class EnhancedDefaultsTest(unittest.TestCase):
    def test_enhanced_is_enabled_by_default_with_new_windows(self):
        s = _strategy()
        self.assertTrue(s.enhanced_enable)
        self.assertEqual(s.buy_start_time, "10:00:00")
        self.assertEqual(s.buy_end_time, "14:00:00")
        self.assertAlmostEqual(s.costs.round_trip_rate() * 100, 0.4314, places=3)
        self.assertEqual(s.exit_policy.time_stop_seconds, 180 * 60)
        self.assertEqual(s.risk_guard.max_consecutive_losses, 2)
        self.assertEqual(s.risk_guard.max_trades_per_day, 3)
        self.assertAlmostEqual(s.exit_policy.atr_stop_mult, 0.45)
        self.assertAlmostEqual(s.entry_filter.max_vwap_extension, 0.025)
        self.assertAlmostEqual(s.entry_filter.min_volume_surge, 0.8)
        self.assertAlmostEqual(s.entry_filter.max_volume_surge, 1.5)
        self.assertEqual(s.entry_filter.stock_trend_ma_window, 20)

    def test_config_overrides_and_disable_switch(self):
        s = _strategy(enhanced_enable=False, buy_start_time="09:15:00",
                      atr_stop_mult=0.55, time_stop_minutes=60, max_trades_per_day=5)
        self.assertFalse(s.enhanced_enable)
        self.assertEqual(s.buy_start_time, "09:15:00")
        self.assertAlmostEqual(s.exit_policy.atr_stop_mult, 0.55)
        self.assertEqual(s.exit_policy.time_stop_seconds, 3600)
        self.assertEqual(s.risk_guard.max_trades_per_day, 5)


class RiskScalingTest(unittest.TestCase):
    def test_apply_risk_scaling(self):
        s = _strategy()
        # 10주 × (변동성 0.5 × 국면 0.5) = 2.5 → 2주
        self.assertEqual(s.apply_risk_scaling(10, 0.5, 0.5), 2)
        # 소액 계좌: 1주에 0.35를 곱해도 최소 1주 유지
        self.assertEqual(s.apply_risk_scaling(1, 0.35, 1.0), 1)
        # 국면 비중 0(BEAR) → 진입 금지
        self.assertEqual(s.apply_risk_scaling(10, 1.0, 0.0), 0)
        self.assertEqual(s.apply_risk_scaling(0, 1.0, 1.0), 0)
        # 1을 넘는 배율은 1로 제한
        self.assertEqual(s.apply_risk_scaling(10, 5.0, 5.0), 10)

    def test_regime_exposure_scale(self):
        s = _strategy()
        self.assertEqual(s._compute_regime_exposure_scale({}), 1.0)
        self.assertEqual(s._compute_regime_exposure_scale(
            {"KR": {"state": "BULL"}, "US": {"state": "BULL"}}), 1.0)
        self.assertEqual(s._compute_regime_exposure_scale(
            {"KR": {"state": "BULL"}, "US": {"state": "NEUTRAL"}}), 0.5)
        self.assertEqual(s._compute_regime_exposure_scale(
            {"KR": {"state": "BEAR"}, "US": {"state": "BULL"}}), 0.0)


class DailyContextTest(unittest.TestCase):
    def _bars(self, today: date):
        bars = []
        # 오늘 포함 30일. 오늘 봉은 컨텍스트 계산에서 제외되어야 한다.
        for i in range(30):
            d = today - timedelta(days=29 - i)
            close = 10000 + i * 10
            bars.append({"date": d.strftime("%Y%m%d"), "open": close - 5, "high": close + 50,
                         "low": close - 50, "close": close, "volume": 1000})
        return bars

    def test_context_uses_only_previous_days_and_caches(self):
        today = date(2026, 12, 19)
        bars = self._bars(today)
        broker = _DailyBroker(bars)
        s = _strategy(broker=broker)
        ctx = s._get_daily_context("005930", today)
        self.assertEqual(broker.daily_calls, 1)
        self.assertIsNotNone(ctx["atr_pct"])
        self.assertGreater(ctx["atr_pct"], 0)
        # MA20 = 오늘을 제외한 직전 20개 종가의 평균
        prev_closes = [b["close"] for b in bars[:-1]]
        self.assertAlmostEqual(ctx["ma20"], sum(prev_closes[-20:]) / 20)
        # 캐시 적중 시 재조회하지 않는다
        s._get_daily_context("005930", today)
        self.assertEqual(broker.daily_calls, 1)

    def test_context_without_daily_api_is_safe(self):
        s = _strategy(broker=_Broker())
        ctx = s._get_daily_context("005930", date(2026, 12, 19))
        self.assertIsNone(ctx["atr_pct"])
        self.assertIsNone(ctx["ma20"])

    def test_fallback_atr_pct_from_quote(self):
        s = _strategy()
        quote = {"price": 10100, "high": 10200, "low": 9900, "change_pct": 1.0}
        # 전일 종가 = 10100/1.01 = 10000, TR = max(300, 200, 100) = 300 → 3%
        self.assertAlmostEqual(s._fallback_atr_pct(quote), 0.03, places=6)
        self.assertIsNone(s._fallback_atr_pct(None))
        self.assertIsNone(s._fallback_atr_pct({"price": 0}))


class TapeSnapshotTest(unittest.TestCase):
    def test_snapshot_from_live_samples(self):
        s = _strategy()
        base = datetime(2026, 12, 19, 9, 0)
        samples = [
            (base, 10000, 1000),
            (base + timedelta(minutes=5), 10100, 2000),
            (base + timedelta(minutes=10), 10200, 3000),
            (base + timedelta(minutes=15), 10300, 4000),
            (base + timedelta(minutes=20), 10400, 5000),
            (base + timedelta(minutes=21), 10350, 5200),
            (base + timedelta(minutes=24), 10500, 6000),
        ]
        for ts, price, vol in samples:
            s._update_tape("005930", {"price": price, "volume": vol, "trade_value": 0}, ts)
        now_dt = base + timedelta(minutes=25)
        quote = {"price": 10500, "open": 10000, "high": 10500, "low": 9950,
                 "volume": 6000, "change_pct": 5.0, "trade_value": 61200000}
        ctx = {"atr_pct": 0.03, "ma20": 10000}
        snap = s._build_entry_snapshot("005930", quote, now_dt, ctx)
        # 누적거래대금/거래량 = 61200000/6000 = 10200
        self.assertAlmostEqual(snap["vwap"], 10200.0)
        self.assertIsNotNone(snap["volume_surge"])
        self.assertAlmostEqual(snap["bar_close_position"], 1.0)  # 09:20봉: 고가=종가=10500
        self.assertEqual(snap["prev_close"], 10000.0)  # 10500/1.05
        self.assertEqual(snap["ma20"], 10000)
        self.assertEqual(snap["atr_pct"], 0.03)

    def test_snapshot_without_trade_value_uses_tape_vwap(self):
        s = _strategy()
        ts = datetime(2026, 12, 19, 9, 0)
        s._update_tape("005930", {"price": 100, "volume": 100, "trade_value": 0}, ts)
        s._update_tape("005930", {"price": 200, "volume": 200, "trade_value": 0},
                       ts + timedelta(minutes=1))
        quote = {"price": 200, "open": 100, "high": 200, "low": 100, "volume": 200,
                 "change_pct": 0.0, "trade_value": 0}
        snap = s._build_entry_snapshot("005930", quote, ts + timedelta(minutes=2), {"atr_pct": None})
        # (100×100 + 200×100)/200 = 150
        self.assertAlmostEqual(snap["vwap"], 150.0)


class SellPositionNetPnlTest(unittest.TestCase):
    def _setup(self, enhanced=True):
        broker = _Broker()
        db = _Db()
        s = _strategy(broker=broker, db=db, enhanced_enable=enhanced)
        s.risk_guard.start_day("2026-12-19", equity=1_000_000)
        pos = {"qty": 10, "buy_price": 10000, "buy_time": time.time(), "is_margin": False}
        if enhanced:
            pos.update(s.exit_policy.plan_entry(10000, 0.03))
        s.positions["005930"] = pos
        return s, broker, db

    def test_sell_records_net_profit_and_updates_risk_guard(self):
        s, broker, db = self._setup(enhanced=True)
        s.sell_position("005930", current_price=9900, profit=-1000, reason="테스트", exit_code="stop_loss")
        self.assertEqual(len(broker.orders), 1)
        expected = s.costs.net_pnl(10000, 9900, 10)
        self.assertLess(expected, 0)
        self.assertAlmostEqual(db.logs[-1]["profit"], expected, places=2)
        self.assertNotIn("005930", s.positions)
        self.assertIn("005930", s.traded_today)
        self.assertEqual(s.risk_guard.trades_today, 1)
        # 손절 → 해당 종목 쿨다운 설정
        self.assertIn("005930", s.risk_guard.cooldown_until)
        # 켈리/레버리지 피드백도 순손익 기준으로 반영
        self.assertEqual(len(s.leverage_manager.trades), 1)
        self.assertFalse(s.leverage_manager.trades[0][0])  # is_win=False

    def test_legacy_mode_keeps_gross_profit(self):
        s, broker, db = self._setup(enhanced=False)
        s.sell_position("005930", current_price=9900, profit=-1000, reason="테스트")
        self.assertAlmostEqual(db.logs[-1]["profit"], -1000)
        self.assertEqual(s.risk_guard.trades_today, 0)


if __name__ == "__main__":
    unittest.main()
