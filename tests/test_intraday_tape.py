import unittest
from datetime import datetime, timedelta

from src.core.intraday_tape import IntradayTape


def _dt(h, m, s=0):
    return datetime(2026, 12, 19, h, m, s)


class IntradayTapeTest(unittest.TestCase):
    def test_builds_5min_bars_from_samples(self):
        tape = IntradayTape()
        t = _dt(9, 0)
        tape.update(100, 100, t)
        tape.update(102, 150, t + timedelta(minutes=2))
        tape.update(99, 200, t + timedelta(minutes=4))
        tape.update(101, 260, t + timedelta(minutes=5))
        self.assertEqual(len(tape.bars), 2)
        first = tape.bars[0]
        self.assertEqual((first["open"], first["high"], first["low"], first["close"]), (100, 102, 99, 101 - 2))
        self.assertEqual(first["volume"], 200)
        self.assertEqual(first["start"], _dt(9, 0))
        self.assertEqual(first["end"], _dt(9, 5))
        # 09:04:59 시점에는 첫 봉만 완성
        self.assertEqual(len(tape.completed_bars(_dt(9, 4, 59))), 0)
        self.assertEqual(len(tape.completed_bars(_dt(9, 5))), 1)
        self.assertEqual(len(tape.completed_bars(_dt(9, 6))), 1)
        self.assertEqual(tape.bars[1]["volume"], 60)

    def test_first_sample_volume_is_attributed_to_first_bar(self):
        tape = IntradayTape()
        tape.update(100, 5000, _dt(9, 0, 10))
        self.assertEqual(tape.bars[0]["volume"], 5000)
        # 누적거래량이 줄어드는 비정상 응답은 0으로 처리
        tape.update(100, 4000, _dt(9, 1))
        self.assertEqual(tape.bars[0]["volume"], 5000)

    def test_day_change_resets_tape(self):
        tape = IntradayTape()
        tape.update(100, 1000, datetime(2026, 12, 18, 14, 55))
        tape.update(101, 2000, datetime(2026, 12, 18, 15, 0))
        self.assertEqual(len(tape.bars), 2)
        tape.update(200, 100, datetime(2026, 12, 19, 9, 0))
        self.assertEqual(len(tape.bars), 1)
        self.assertEqual(tape.bars[0]["open"], 200)
        self.assertEqual(tape.bars[0]["volume"], 100)

    def test_session_vwap_prefers_trade_value(self):
        tape = IntradayTape()
        tape.update(100, 100, _dt(9, 0))
        tape.update(110, 200, _dt(9, 1))
        # 누적거래대금이 있으면 정확한 VWAP = 거래대금/거래량
        self.assertAlmostEqual(tape.session_vwap({"trade_value": 21000, "volume": 200}), 105.0)
        # 없으면 샘플 가중평균: (100*100 + 110*100)/200 = 105
        self.assertAlmostEqual(tape.session_vwap(), 105.0)
        self.assertIsNone(IntradayTape().session_vwap())

    def test_volume_surge_ratio(self):
        tape = IntradayTape()
        # 봉별 거래량: 100, 100, 100, 300 (마지막 완성봉 급증 3.0배)
        cum = 0
        vols = [100, 100, 100, 300]
        for i, v in enumerate(vols):
            cum += v
            tape.update(100, cum, _dt(9, 0) + timedelta(minutes=5 * i))
        # 09:15 시점 완성봉 3개(100,100,100): prior 평균 100 → 100/100 = 1.0
        self.assertAlmostEqual(tape.volume_surge_ratio(_dt(9, 15)), 1.0)
        # 09:20 시점 완성봉 4개: prior 평균 100 → 300/100 = 3.0
        self.assertAlmostEqual(tape.volume_surge_ratio(_dt(9, 20)), 3.0)
        # 완성봉 2개 이하 → None
        self.assertIsNone(IntradayTape().volume_surge_ratio(_dt(9, 15)))

    def test_last_bar_close_position(self):
        tape = IntradayTape()
        t = _dt(9, 0)
        tape.update(100, 100, t)
        tape.update(90, 110, t + timedelta(minutes=1))
        tape.update(95, 120, t + timedelta(minutes=2))
        # 봉: high=100, low=90, close=95 → (95-90)/(100-90)=0.5
        self.assertAlmostEqual(tape.last_bar_close_position(_dt(9, 5)), 0.5)
        self.assertIsNone(IntradayTape().last_bar_close_position(_dt(9, 5)))

    def test_invalid_price_is_ignored(self):
        tape = IntradayTape()
        tape.update(0, 100, _dt(9, 0))
        tape.update(None, 100, _dt(9, 1))
        self.assertEqual(len(tape.bars), 0)


if __name__ == "__main__":
    unittest.main()
