import unittest

from src.core.portfolio import (
    compute_goal_progress,
    normalize_position,
    normalize_positions,
    parse_kis_balance_response,
    summarize_positions,
)


SAMPLE_BALANCE = {
    "rt_cd": "0",
    "msg1": "정상처리 되었습니다.",
    "output1": [
        {
            "pdno": "035720",
            "prdt_name": "카카오",
            "hldg_qty": "1",
            "pchs_avg_pric": "29650.0000",
            "prpr": "29250",
            "evlu_pfls_amt": "-400",
            "evlu_amt": "29250",
            "evlu_pfls_rt": "-1.35",
        },
        {  # 수량 0 종목은 보유 포지션에서 제외
            "pdno": "005930",
            "prdt_name": "삼성전자",
            "hldg_qty": "0",
            "pchs_avg_pric": "70000",
        },
    ],
    "output2": [
        {
            "dnca_tot_amt": "77965",
            "tot_evlu_amt": "107215",
        }
    ],
}


class ParseKisBalanceTest(unittest.TestCase):
    def test_parses_cash_total_and_holdings(self):
        parsed = parse_kis_balance_response(SAMPLE_BALANCE)
        self.assertEqual(parsed["cash"], 77965)
        self.assertEqual(parsed["total_assets"], 107215)
        self.assertEqual(len(parsed["positions"]), 1)
        pos = parsed["positions"][0]
        self.assertEqual(pos["code"], "035720")
        self.assertEqual(pos["name"], "카카오")
        self.assertEqual(pos["qty"], 1)
        self.assertEqual(pos["avg_price"], 29650)
        self.assertEqual(pos["current_price"], 29250)
        self.assertEqual(pos["eval_pnl"], -400)
        self.assertEqual(pos["eval_amount"], 29250)
        self.assertAlmostEqual(pos["pnl_pct"], -400 / 29650 * 100, places=2)

    def test_failed_response_returns_none(self):
        self.assertIsNone(parse_kis_balance_response({"rt_cd": "1", "msg1": "실패"}))
        self.assertIsNone(parse_kis_balance_response(None))

    def test_missing_current_price_is_derived_from_eval_amount(self):
        res = {
            "rt_cd": "0",
            "output1": [{
                "pdno": "035720", "hldg_qty": "2", "pchs_avg_pric": "10000",
                "evlu_amt": "21000",
            }],
            "output2": [{"dnca_tot_amt": "50000", "tot_evlu_amt": "71000"}],
        }
        pos = parse_kis_balance_response(res)["positions"][0]
        self.assertEqual(pos["current_price"], 10500)
        self.assertEqual(pos["eval_pnl"], 1000)


class PositionNormalizeSummaryTest(unittest.TestCase):
    def test_normalize_cached_position_with_plan_fields(self):
        norm = normalize_position({
            "code": "035720", "qty": 1, "avg_price": 29650,
            "current_price": 29250, "eval_pnl": -400, "eval_amount": 29250,
            "target_price": 31000, "stop_price": 28500, "plan_granularity": "bot",
        })
        self.assertEqual(norm["name"], "")
        self.assertEqual(norm["target_price"], 31000)
        self.assertEqual(norm["stop_price"], 28500)
        self.assertEqual(norm["plan_granularity"], "bot")

    def test_normalize_positions_keeps_unknown_as_none(self):
        self.assertIsNone(normalize_positions(None))
        self.assertEqual(normalize_positions([]), [])

    def test_summarize_positions(self):
        parsed = parse_kis_balance_response(SAMPLE_BALANCE)
        summary = summarize_positions(parsed["positions"])
        self.assertEqual(summary["count"], 1)
        self.assertEqual(summary["cost_basis"], 29650)
        self.assertEqual(summary["market_value"], 29250)
        self.assertEqual(summary["eval_pnl"], -400)
        self.assertAlmostEqual(summary["pnl_pct"], -400 / 29650 * 100, places=2)

    def test_summarize_empty_positions(self):
        summary = summarize_positions([])
        self.assertEqual(summary["count"], 0)
        self.assertEqual(summary["eval_pnl"], 0)
        self.assertEqual(summary["pnl_pct"], 0.0)


class GoalProgressTest(unittest.TestCase):
    """상단 KPI와 수익 도전 진행 바가 같은 기준(모순 없음)을 쓰는지 검증."""

    def test_live_account_example(self):
        # 운영 원금 90,000원 / 목표 수익 100,000원 / 현재 총자산 107,215원
        gp = compute_goal_progress(107215, 90000, 100000)
        self.assertEqual(gp["target_assets"], 190000)
        self.assertEqual(gp["asset_gain"], 17215)
        self.assertAlmostEqual(gp["progress_pct"], 17.215, places=3)
        self.assertAlmostEqual(gp["bar_fraction"], 0.17215, places=5)
        self.assertAlmostEqual(gp["asset_achievement_pct"], 107215 / 190000 * 100, places=3)
        self.assertEqual(gp["remaining_profit"], 100000 - 17215)
        self.assertFalse(gp["achieved"])
        # KPI에 쓰는 progress_pct와 진행 바 bar_fraction이 같은 비율이다
        self.assertAlmostEqual(gp["bar_fraction"] * 100, gp["progress_pct"], places=6)

    def test_goal_achieved_caps_bar_at_one(self):
        gp = compute_goal_progress(200000, 90000, 100000)
        self.assertTrue(gp["achieved"])
        self.assertAlmostEqual(gp["progress_pct"], 110.0, places=3)
        self.assertEqual(gp["bar_fraction"], 1.0)
        self.assertEqual(gp["remaining_profit"], 0.0)
        self.assertEqual(gp["remaining_to_target_assets"], 0.0)

    def test_loss_shows_negative_progress_but_bar_at_zero(self):
        gp = compute_goal_progress(80000, 90000, 100000)
        self.assertAlmostEqual(gp["progress_pct"], -10.0, places=3)
        self.assertEqual(gp["bar_fraction"], 0.0)
        self.assertEqual(gp["remaining_profit"], 110000)

    def test_zero_profit_goal_does_not_divide_by_zero(self):
        gp = compute_goal_progress(100000, 100000, 0)
        self.assertEqual(gp["progress_pct"], 100.0)
        self.assertEqual(gp["bar_fraction"], 1.0)
        self.assertTrue(gp["achieved"])


class BotPositionSnapshotTest(unittest.TestCase):
    """봇이 대시보드 캐시에 저장할 보유 포지션 스냅샷(목표가·손절가 포함)."""

    class _DummyBroker:
        pass

    def _strategy(self):
        from src.strategies.extreme_growth_strategy import ExtremeGrowthStrategy
        cfg = {"trading": {"extreme_growth": {}}}
        return ExtremeGrowthStrategy(self._DummyBroker(), ["035720"], cfg)

    def test_snapshot_includes_display_plan_without_mutating_trading_positions(self):
        s = self._strategy()
        s.positions["035720"] = {
            "qty": 1, "buy_price": 29650, "buy_time": 0, "is_margin": False,
        }
        s._holdings_meta["035720"] = {
            "name": "카카오", "current_price": 29250, "eval_pnl": -400, "eval_amount": 29250,
        }
        snap = s._build_positions_snapshot()
        self.assertEqual(len(snap), 1)
        item = snap[0]
        self.assertEqual(item["code"], "035720")
        self.assertEqual(item["name"], "카카오")
        self.assertEqual(item["avg_price"], 29650)
        self.assertEqual(item["current_price"], 29250)
        self.assertEqual(item["eval_pnl"], -400)
        self.assertIsNotNone(item["target_price"])
        self.assertGreater(item["target_price"], item["avg_price"])
        self.assertIsNotNone(item["stop_price"])
        self.assertLess(item["stop_price"], item["avg_price"])
        self.assertEqual(item["plan_granularity"], "default")
        # 표시용 계획 계산이 실제 매매 포지션 상태를 바꾸지 않는다
        self.assertNotIn("stop_price", s.positions["035720"])
        self.assertNotIn("target_price", s.positions["035720"])

    def test_save_balance_to_file_writes_positions_for_dashboard(self):
        import json
        import os
        import tempfile
        s = self._strategy()
        s.positions["035720"] = {
            "qty": 1, "buy_price": 29650, "buy_time": 0, "is_margin": False,
        }
        s._holdings_meta["035720"] = {
            "name": "카카오", "current_price": 29250, "eval_pnl": -400, "eval_amount": 29250,
        }
        old_cwd = os.getcwd()
        with tempfile.TemporaryDirectory() as tmp:
            try:
                os.chdir(tmp)
                s.save_balance_to_file(77965, 107215)
                with open(os.path.join(tmp, "data", "balance_cache.json"), encoding="utf-8") as f:
                    saved = json.load(f)
            finally:
                os.chdir(old_cwd)
        self.assertEqual(saved["cash"], 77965)
        self.assertEqual(saved["total_assets"], 107215)
        self.assertEqual(len(saved["positions"]), 1)
        self.assertEqual(saved["positions"][0]["code"], "035720")
        self.assertEqual(saved["positions"][0]["name"], "카카오")
        self.assertIsNotNone(saved["positions"][0]["target_price"])
        self.assertIsNotNone(saved["positions"][0]["stop_price"])


if __name__ == "__main__":
    unittest.main()
