import unittest

from src.core.entry_filter import EnhancedEntryFilter


def _snap(**kw):
    base = {
        "price": 10180.0, "open": 10000.0, "high": 10180.0, "low": 10050.0,
        "prev_close": 10000.0,   # 당일 +1.8%
        "vwap": 10080.0,         # 괴리 +0.99%
        "volume_surge": 1.1,     # 0.8~1.5 밴드 내
        "bar_close_position": 0.9,
        "ma20": 9800.0,          # 일봉 20일선 위
        "atr_pct": 0.03,
        "max_breakout_threshold": 0.07,
    }
    base.update(kw)
    return base


class EnhancedEntryFilterTest(unittest.TestCase):
    def setUp(self):
        self.f = EnhancedEntryFilter()

    def test_passes_good_snapshot(self):
        ok, reason = self.f.evaluate(_snap())
        self.assertTrue(ok, reason)
        self.assertEqual(reason, "통과")

    def test_rejects_below_vwap(self):
        ok, reason = self.f.evaluate(_snap(price=10050.0, vwap=10080.0))
        self.assertFalse(ok)
        self.assertIn("VWAP 하회", reason)

    def test_rejects_overextended_from_vwap(self):
        ok, reason = self.f.evaluate(_snap(price=10350.0, vwap=10000.0))
        self.assertFalse(ok)
        self.assertIn("과확장", reason)

    def test_rejects_too_close_to_vwap(self):
        ok, reason = self.f.evaluate(_snap(price=10030.0, vwap=10000.0))  # +0.3% < 0.8%
        self.assertFalse(ok)
        self.assertIn("괴리 미달", reason)

    def test_requires_vwap(self):
        ok, reason = self.f.evaluate(_snap(vwap=None))
        self.assertFalse(ok)
        self.assertIn("VWAP", reason)

    def test_volume_surge_band(self):
        ok, reason = self.f.evaluate(_snap(volume_surge=0.5))
        self.assertFalse(ok)
        self.assertIn("거래량 부족", reason)
        ok, reason = self.f.evaluate(_snap(volume_surge=2.5))
        self.assertFalse(ok)
        self.assertIn("클라이맥스", reason)
        ok, _ = self.f.evaluate(_snap(volume_surge=0.8))
        self.assertTrue(ok)
        ok, _ = self.f.evaluate(_snap(volume_surge=1.5))
        self.assertTrue(ok)

    def test_requires_volume_surge_sample(self):
        ok, reason = self.f.evaluate(_snap(volume_surge=None))
        self.assertFalse(ok)
        self.assertIn("표본", reason)

    def test_day_return_chase_cap(self):
        ok, reason = self.f.evaluate(_snap(price=10600.0, prev_close=10000.0, vwap=10400.0))
        self.assertFalse(ok)
        self.assertIn("과상승", reason)
        # 비활성화 가능
        f = EnhancedEntryFilter(max_day_return=None)
        ok, _ = f.evaluate(_snap(price=10600.0, prev_close=10000.0, vwap=10400.0))
        self.assertTrue(ok)

    def test_weak_close_rejected(self):
        ok, reason = self.f.evaluate(_snap(bar_close_position=0.4))
        self.assertFalse(ok)
        self.assertIn("약한 종가", reason)
        ok, _ = self.f.evaluate(_snap(bar_close_position=None))
        self.assertFalse(ok)

    def test_stock_trend_filter(self):
        ok, reason = self.f.evaluate(_snap(ma20=10500.0))
        self.assertFalse(ok)
        self.assertIn("20일선 하회", reason)
        # MA20 데이터가 없으면 통과(fail-open)
        ok, _ = self.f.evaluate(_snap(ma20=None))
        self.assertTrue(ok)
        # 필터 끄기
        f = EnhancedEntryFilter(stock_trend_ma_window=0)
        ok, _ = f.evaluate(_snap(ma20=10500.0))
        self.assertTrue(ok)

    def test_optional_open_extension_atr(self):
        f = EnhancedEntryFilter(max_open_extension_atr=1.0)
        # 시가 대비 +1.8%, ATR 3% → 1.0×ATR=3% 이내 → 통과
        ok, _ = f.evaluate(_snap(price=10180.0, open=10000.0, atr_pct=0.03))
        self.assertTrue(ok)
        # 시가 대비 +2.5%, ATR 2% → 상한 2% 초과 → 거부
        ok, reason = f.evaluate(_snap(price=10250.0, open=10000.0, atr_pct=0.02, vwap=10100.0))
        self.assertFalse(ok)
        self.assertIn("ATR 대비", reason)

    def test_zero_price_rejected(self):
        ok, _ = self.f.evaluate(_snap(price=0))
        self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main()
