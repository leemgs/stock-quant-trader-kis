import unittest

from src.core.indicators import average_true_range, clamp, daily_atr_pct, sma, true_range


class IndicatorsTest(unittest.TestCase):
    def test_sma(self):
        self.assertEqual(sma([1, 2, 3, 4], 2), 3.5)
        self.assertEqual(sma([1, 2, 3], 3), 2.0)
        self.assertIsNone(sma([1, 2], 3))
        self.assertIsNone(sma([], 2))

    def test_true_range_uses_gap_and_range(self):
        # 고가-저가 10, 전일 종가 갭 30 → TR 30
        self.assertEqual(true_range(high=110, low=100, prev_close=80), 30)
        self.assertEqual(true_range(high=105, low=95, prev_close=100), 10)

    def test_average_true_range(self):
        highs = [10, 12, 14]
        lows = [8, 10, 12]
        closes = [9, 11, 13]
        # TR: 2, max(2,3,1)=3, max(2,3,1)=3 → 평균(마지막 2개)=3
        self.assertAlmostEqual(average_true_range(highs, lows, closes, period=2), 3.0)
        self.assertAlmostEqual(average_true_range(highs, lows, closes, period=3), (2 + 3 + 3) / 3)
        self.assertIsNone(average_true_range(highs, lows, closes, period=5))

    def test_daily_atr_pct(self):
        highs = [110] * 15
        lows = [100] * 15
        closes = [105] * 15
        # TR=10, ATR=10, 마지막 종가 105 → 9.5238%
        self.assertAlmostEqual(daily_atr_pct(highs, lows, closes, 14), 10 / 105, places=9)
        self.assertIsNone(daily_atr_pct([1], [1], [1], 14))

    def test_clamp(self):
        self.assertEqual(clamp(5, 0, 10), 5)
        self.assertEqual(clamp(-1, 0, 10), 0)
        self.assertEqual(clamp(11, 0, 10), 10)
        self.assertEqual(clamp(5, 10, 0), 5)


if __name__ == "__main__":
    unittest.main()
