import datetime
import unittest

from src.backtester.intraday_replay import MarketData, run_replay, split_folds
from src.core.trading_costs import TradingCosts

KST = datetime.timezone(datetime.timedelta(hours=9))
DAY = datetime.date(2026, 12, 19)


def _ts(hh, mm):
    return datetime.datetime(2026, 12, 19, hh, mm, tzinfo=KST)


def _make_bars(rows):
    bars = []
    for hh, mm, o, h, l, c, v in rows:
        bars.append({"ts": _ts(hh, mm), "o": float(o), "h": float(h), "l": float(l),
                     "c": float(c), "v": float(v)})
    return bars


RALLY_ROWS = [
    (9, 30, 10000, 10000, 9990, 10000, 30000),
    (9, 35, 10000, 10030, 10000, 10030, 30000),
    (9, 40, 10030, 10060, 10030, 10060, 30000),
    (9, 45, 10060, 10090, 10060, 10090, 30000),
    (9, 50, 10090, 10120, 10090, 10120, 30000),
    (9, 55, 10120, 10180, 10120, 10180, 30000),   # 10:00 결정 시점 신호
    (10, 0, 10180, 10250, 10170, 10240, 30000),   # 진입 봉(시가 10180)
    (10, 5, 10240, 10300, 10220, 10290, 30000),
    (10, 10, 10290, 10400, 10280, 10380, 30000),  # 고가 10400 → 고도화 목표가 터치
    (10, 15, 10380, 10420, 10350, 10400, 30000),
]

STOP_FIRST_ROWS = RALLY_ROWS[:6] + [
    (10, 0, 10180, 10500, 10000, 10200, 30000),   # 손절·목표 동시 터치(보수적으로 손절)
    (10, 5, 10200, 10250, 10100, 10200, 30000),
    (10, 10, 10200, 10200, 10100, 10150, 30000),
    (10, 15, 10150, 10150, 10100, 10100, 30000),
]


def _data(rows):
    bars = _make_bars(rows)
    symbol = {
        "bars": {DAY: bars},
        "atr_by_date": {DAY: 0.03},
        "ma20_by_date": {DAY: 9800.0},
        "prev_close_by_date": {DAY: 10000.0},
        "daily_dates": [DAY],
        "daily_closes": [10000.0],
    }
    return MarketData([DAY], {"AAA": symbol}, regime={})


class ReplayTest(unittest.TestCase):
    def test_both_modes_take_one_trade_and_apply_costs(self):
        data = _data(RALLY_ROWS)
        base = run_replay(data, mode="baseline", regime_mode="off")
        enh = run_replay(data, mode="enhanced", regime_mode="off")
        costs = TradingCosts()

        self.assertEqual(base["trades"], 1)
        self.assertEqual(enh["trades"], 1)
        self.assertEqual(base["reasons"], {"daily_liquidation": 1})
        self.assertEqual(enh["reasons"], {"take_profit": 1})
        self.assertEqual(base["win_rate"], 100.0)
        self.assertEqual(enh["win_rate"], 100.0)

        # 진입가 = 신호 다음 봉 시가 10180 (양쪽 동일)
        # 고도화: ATR 3% → 목표 +2.025% = 10386.145 에 청산
        expected_tp = 10180 * (1 + 0.02025)
        expected_ret_enh = (expected_tp * (1 - costs.sell_cost_rate)) / (
            10180 * (1 + costs.buy_cost_rate)) - 1
        self.assertAlmostEqual(enh["avg_ret_pct"], round(expected_ret_enh * 100, 3), places=2)
        # 기존: 당일 종가 10400 청산
        expected_ret_base = (10400 * (1 - costs.sell_cost_rate)) / (
            10180 * (1 + costs.buy_cost_rate)) - 1
        self.assertAlmostEqual(base["avg_ret_pct"], round(expected_ret_base * 100, 3), places=2)
        # 두 전략 모두 비용(약 0.431%)이 순수익률에 반영되어 총수익률보다 낮다
        self.assertAlmostEqual(base["avg_cost_drag_pct"], base["avg_gross_pct"] - base["avg_ret_pct"], places=2)
        self.assertGreater(base["avg_gross_pct"], base["avg_ret_pct"])

    def test_stop_checked_before_target_in_same_bar(self):
        data = _data(STOP_FIRST_ROWS)
        enh = run_replay(data, mode="enhanced", regime_mode="off")
        base = run_replay(data, mode="baseline", regime_mode="off")
        self.assertEqual(enh["reasons"], {"stop_loss": 1})
        self.assertLess(enh["avg_ret_pct"], 0)
        self.assertEqual(base["reasons"], {"stop_loss": 1})
        self.assertLess(base["avg_ret_pct"], 0)

    def test_no_signal_produces_no_trades(self):
        flat = []
        for i in range(8):
            t = 9 * 60 + 30 + 5 * i
            hh, mm = divmod(t, 60)
            flat.append((hh, mm, 10000, 10000, 10000, 10000, 1000))
        data = _data(flat)
        for mode in ("baseline", "enhanced"):
            m = run_replay(data, mode=mode, regime_mode="off")
            self.assertEqual(m["trades"], 0)
            self.assertEqual(m["net_return_pct"], 0.0)
            self.assertIsNone(m["payoff"])

    def test_enhanced_filter_blocks_bad_entry(self):
        # 거래량 급증비가 너무 큰(클라이맥스) 마지막 봉: 기존은 진입, 고도화는 필터 탈락
        rows = list(RALLY_ROWS[:7])  # 신호 봉(09:55) + 진입 봉(10:00) 이후 장 종료
        rows[5] = (9, 55, 10120, 10180, 10120, 10180, 90000)  # 급증비 3.0 > 1.5
        data = _data(rows)
        base = run_replay(data, mode="baseline", regime_mode="off")
        enh = run_replay(data, mode="enhanced", regime_mode="off")
        self.assertEqual(base["trades"], 1)
        self.assertEqual(enh["trades"], 0)

    def test_split_folds_partitions_dates(self):
        dates = [datetime.date(2026, 1, 1) + datetime.timedelta(days=i) for i in range(10)]
        folds = split_folds(dates, 3)
        self.assertEqual([len(s) for _, s in folds], [3, 3, 4])
        merged = [d for _, subset in folds for d in subset]
        self.assertEqual(merged, dates)


if __name__ == "__main__":
    unittest.main()
