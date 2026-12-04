import unittest

from src.strategies.extreme_growth_strategy import ExtremeGrowthStrategy


class _Broker:
    """수량 계산만 검증하므로 주문/시세 호출은 필요 없다."""


class _StubLeverage:
    """켈리/레버리지 산출을 고정값으로 대체한다."""

    def __init__(self, budget, kelly=0.1, max_margin_rate=2.0):
        self._budget = budget
        self._kelly = kelly
        self.max_margin_rate = max_margin_rate

    def get_optimal_budget(self, current_account_balance, use_margin):
        return self._budget

    def calculate_kelly_fraction(self):
        return self._kelly


def _strategy(max_trading_limit=100000, budget=0, kelly=0.1, max_stocks=1, **eg):
    cfg = {"trading": {
        "max_trading_limit": max_trading_limit,
        "max_stocks": max_stocks,
        "extreme_growth": eg,
    }}
    s = ExtremeGrowthStrategy(_Broker(), ["005930"], cfg)
    s.leverage_manager = _StubLeverage(budget, kelly=kelly)
    return s


class TradingLimitBypassTest(unittest.TestCase):
    """MAX_TRADING_LIMIT이 '켈리 마비 방지' 폴백으로 우회되던 문제."""

    def test_exhausted_limit_blocks_fallback_purchase(self):
        # 실제 운영 상태 재현: 한도 10,000원인데 29,650원어치를 이미 보유.
        # 예수금(77,716원)은 넉넉하지만 한도가 음수이므로 매수하면 안 된다.
        s = _strategy(max_trading_limit=10000, budget=0)
        qty, _, available = s.calculate_target_qty(
            current_price=30000, real_cash=77716, open_positions_cost=29650)
        self.assertEqual(available, 0)
        self.assertEqual(qty, 0)

    def test_fallback_allows_one_share_when_limit_has_room(self):
        s = _strategy(max_trading_limit=100000, budget=0)
        qty, _, available = s.calculate_target_qty(
            current_price=30000, real_cash=77716, open_positions_cost=0)
        self.assertEqual(available, 77716)
        self.assertEqual(qty, 1)

    def test_fallback_needs_cash_for_margin_safety_margin(self):
        # 예수금이 현재가의 1.35배(40,500원)에 못 미치면 폴백도 작동하지 않는다.
        s = _strategy(max_trading_limit=100000, budget=0)
        qty, _, _ = s.calculate_target_qty(
            current_price=30000, real_cash=40000, open_positions_cost=0)
        self.assertEqual(qty, 0)

    def test_limit_boundary_is_inclusive(self):
        s = _strategy(max_trading_limit=30000, budget=0)
        qty, _, _ = s.calculate_target_qty(
            current_price=30000, real_cash=77716, open_positions_cost=0)
        self.assertEqual(qty, 1, "잔여 한도 == 현재가면 1주 허용")

    def test_one_won_short_of_limit_blocks_purchase(self):
        s = _strategy(max_trading_limit=30000, budget=0)
        qty, _, _ = s.calculate_target_qty(
            current_price=30000, real_cash=77716, open_positions_cost=1)
        self.assertEqual(qty, 0, "잔여 한도가 1원이라도 모자라면 매수 금지")


class BudgetAndCapTest(unittest.TestCase):
    def test_margin_safety_cap_limits_quantity(self):
        # 예산으로는 2주지만 증거금 안전 마진(1.35배) 상한에 걸려 1주로 잘린다.
        s = _strategy(max_trading_limit=100000, budget=60000)
        qty, budget, _ = s.calculate_target_qty(
            current_price=30000, real_cash=77716, open_positions_cost=0)
        self.assertEqual(budget, 60000)
        self.assertEqual(qty, 1)

    def test_quantity_follows_budget_when_cash_is_ample(self):
        s = _strategy(max_trading_limit=1000000, budget=90000)
        qty, _, _ = s.calculate_target_qty(
            current_price=30000, real_cash=500000, open_positions_cost=0)
        self.assertEqual(qty, 3)

    def test_budget_is_capped_by_available_capital(self):
        # 레버리지 매니저가 과도한 예산을 내놔도 가용 원금을 넘지 못한다.
        s = _strategy(max_trading_limit=50000, budget=10**9)
        qty, budget, available = s.calculate_target_qty(
            current_price=10000, real_cash=500000, open_positions_cost=0)
        self.assertEqual(available, 50000)
        self.assertEqual(budget, 50000)
        self.assertEqual(qty, 5)

    def test_zero_limit_means_unlimited(self):
        # max_trading_limit=0이면 한도 없이 예수금 기준으로만 계산한다.
        s = _strategy(max_trading_limit=0, budget=60000)
        _, _, available = s.calculate_target_qty(
            current_price=30000, real_cash=77716, open_positions_cost=0)
        self.assertEqual(available, 77716)

    def test_zero_price_does_not_crash(self):
        s = _strategy(max_trading_limit=100000, budget=60000)
        qty, _, _ = s.calculate_target_qty(
            current_price=0, real_cash=77716, open_positions_cost=0)
        self.assertEqual(qty, 0)


class MaxStocksTest(unittest.TestCase):
    """MAX_STOCKS가 전략에 반영되지 않던 문제 (trading 레벨 설정)."""

    def test_max_stocks_is_read_from_trading_config(self):
        self.assertEqual(_strategy(max_stocks=3).max_stocks, 3)

    def test_defaults_to_one(self):
        s = ExtremeGrowthStrategy(_Broker(), ["005930"], {"trading": {"extreme_growth": {}}})
        self.assertEqual(s.max_stocks, 1)

    def test_gate_condition_matches_position_count(self):
        s = _strategy(max_stocks=2)
        s.positions = {"005930": {"qty": 1, "buy_price": 100}}
        self.assertLess(len(s.positions), s.max_stocks)
        s.positions["000660"] = {"qty": 1, "buy_price": 100}
        self.assertGreaterEqual(len(s.positions), s.max_stocks)


if __name__ == "__main__":
    unittest.main()
