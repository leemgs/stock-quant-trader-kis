import os
import tempfile
import unittest
from datetime import datetime, timedelta

from src.core.database import TradeDatabase
from src.core.weekly_report import (
    analyze_week, build_report_markdown, build_slack_summary, load_trades,
    maybe_generate_weekly_report, week_key, week_start_of)

MON = datetime(2026, 12, 21)  # 2026-W52 월요일


def _t(day, hh, mm, code, typ, price, profit=0.0, qty=1, reason=""):
    return {"timestamp": MON + timedelta(days=day, hours=hh, minutes=mm), "code": code,
            "type": typ, "qty": qty, "price": float(price), "profit": float(profit), "reason": reason}


SAMPLE = [
    _t(0, 10, 5, "005930", "BUY", 50000),
    _t(0, 10, 9, "005930", "SELL", 49500, -620, reason="stop_loss"),
    _t(1, 10, 30, "000660", "BUY", 100000),
    _t(1, 11, 40, "000660", "SELL", 102000, 1570, reason="take_profit"),
    _t(2, 13, 0, "005930", "BUY", 50000),
    _t(2, 13, 6, "005930", "SELL", 49600, -520, reason="stop_loss"),
    _t(-5, 10, 0, "035720", "BUY", 40000),   # 지난주
    _t(-5, 12, 0, "035720", "SELL", 40800, 600, reason="trailing_stop"),
]


class AnalyzeWeekTest(unittest.TestCase):
    def test_week_start(self):
        self.assertEqual(week_start_of(datetime(2026, 12, 27, 23, 0)), MON)
        self.assertEqual(week_start_of(datetime(2026, 12, 28, 0, 1)), MON + timedelta(days=7))
        self.assertEqual(week_key(MON), "2026-W52")

    def test_metrics(self):
        a = analyze_week(SAMPLE, MON)
        self.assertEqual(a["closed"], 3)
        self.assertEqual(a["buys"], 3)
        self.assertEqual(a["wins"], 1)
        self.assertAlmostEqual(a["pnl"], 430)
        self.assertAlmostEqual(a["win_rate"], 100 / 3)
        self.assertAlmostEqual(a["avg_hold_min"], (4 + 70 + 6) / 3)
        exits = {r["key"]: r for r in a["by_exit"]}
        self.assertEqual(exits["손절"]["trades"], 2)
        sym = {r["key"]: r for r in a["by_symbol"]}
        self.assertAlmostEqual(sym["005930"]["pnl"], -1140)
        # 진입 10분 안 손실 2건, 같은 종목 2연속 손실 → 힌트
        joined = " ".join(a["hints"])
        self.assertIn("10분", joined)
        self.assertIn("005930", joined)
        self.assertIn("표본", joined)

    def test_empty_week(self):
        a = analyze_week(SAMPLE, MON + timedelta(days=14))
        self.assertEqual(a["closed"], 0)
        self.assertIsNone(a["win_rate"])
        self.assertTrue(a["hints"])  # 신규 매수 없음 안내
        md = build_report_markdown(a, None)
        self.assertIn("주간 자동매매 분석", md)

    def test_unmatched_sell_counts_without_hold_time(self):
        a = analyze_week([_t(0, 10, 0, "999999", "SELL", 1000, -526)], MON)
        self.assertEqual(a["closed"], 1)
        self.assertIsNone(a["avg_hold_min"])

    def test_report_and_slack_text(self):
        cur, prev = analyze_week(SAMPLE, MON), analyze_week(SAMPLE, MON - timedelta(days=7))
        md = build_report_markdown(cur, prev, {"005930": "삼성전자"})
        self.assertIn("삼성전자(005930)", md)
        self.assertIn("지난주 대비", md)
        self.assertIn("자동으로 바꾸지 않습니다", md)
        self.assertIn("2026-W52", build_slack_summary(cur, prev))


class _Notifier:
    def __init__(self):
        self.sent = []

    def send_message(self, m):
        self.sent.append(m)


class MondayReportTest(unittest.TestCase):
    def test_db_roundtrip_and_monday_generation_once(self):
        with tempfile.TemporaryDirectory() as d:
            db_path = os.path.join(d, "t.db")
            db = TradeDatabase(db_path)
            db.log_trade("005930", "SELL", 1, 49500, profit=-620, reason="stop_loss")
            rows = load_trades(db_path)
            self.assertEqual(rows[0]["reason"], "stop_loss")

            out = os.path.join(d, "reports")
            n = _Notifier()
            # 월요일 07:00 → 아직 안 만든다
            self.assertIsNone(maybe_generate_weekly_report(db_path, out, n, now=datetime(2026, 12, 28, 7, 0)))
            # 월요일 08:05 → 지난주(W52) 리포트 생성 + Slack 1회
            path = maybe_generate_weekly_report(db_path, out, n, now=datetime(2026, 12, 28, 8, 5))
            self.assertTrue(path.endswith("weekly_2026-W52.md"))
            self.assertTrue(os.path.exists(path))
            self.assertEqual(len(n.sent), 1)
            # 같은 주에 다시 불러도 다시 만들지 않는다
            self.assertIsNone(maybe_generate_weekly_report(db_path, out, n, now=datetime(2026, 12, 29, 9, 0)))
            self.assertEqual(len(n.sent), 1)

    def test_old_db_without_reason_column_is_migrated(self):
        import sqlite3
        with tempfile.TemporaryDirectory() as d:
            db_path = os.path.join(d, "old.db")
            with sqlite3.connect(db_path) as conn:
                conn.execute("CREATE TABLE trades (id INTEGER PRIMARY KEY AUTOINCREMENT, timestamp DATETIME, "
                             "code TEXT, type TEXT, qty INTEGER, price INTEGER, profit REAL)")
                conn.execute("INSERT INTO trades (timestamp, code, type, qty, price, profit) "
                             "VALUES ('2026-12-22 10:00:00', '005930', 'SELL', 1, 100, -5)")
            self.assertEqual(load_trades(db_path)[0]["reason"], "")
            db = TradeDatabase(db_path)  # 컬럼 추가
            db.log_trade("005930", "BUY", 1, 100, reason="entry")
            self.assertEqual(len(load_trades(db_path)), 2)


if __name__ == "__main__":
    unittest.main()
