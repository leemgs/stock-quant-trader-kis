import unittest

from src.core.trading_costs import TradingCosts


class TradingCostsTest(unittest.TestCase):
    def setUp(self):
        self.costs = TradingCosts(commission_rate=0.00015, sell_tax_rate=0.0020, slippage_rate=0.0010)

    def test_round_trip_rate_matches_manual_formula(self):
        expected = (1 + 0.00115) / (1 - 0.00315) - 1
        self.assertAlmostEqual(self.costs.round_trip_rate(), expected, places=9)
        # 2026년 국내 주식 가정 왕복비용 ≈ 0.431%
        self.assertAlmostEqual(self.costs.round_trip_rate() * 100, 0.4314, places=3)

    def test_net_pnl_is_negative_at_flat_price(self):
        # 같은 가격으로 사고팔아도 비용만큼 손실이어야 한다.
        pnl = self.costs.net_pnl(10000, 10000, 1)
        self.assertLess(pnl, 0)
        self.assertAlmostEqual(pnl, 10000 * 0.99685 - 10000 * 1.00115, places=4)

    def test_breakeven_price_makes_net_pnl_zero(self):
        be = self.costs.breakeven_price(10000)
        self.assertAlmostEqual(self.costs.net_pnl(10000, be, 10), 0.0, places=4)
        self.assertFalse(self.costs.is_net_profitable(10000, be - 1))
        self.assertTrue(self.costs.is_net_profitable(10000, be + 1))

    def test_net_return_example(self):
        # +1% 상승해도 비용 차감 후 순수익은 1%보다 작다
        r = self.costs.net_return(10000, 10100)
        self.assertLess(r, 0.01)
        self.assertGreater(r, 0.0)
        self.assertAlmostEqual(r, 10100 * 0.99685 / (10000 * 1.00115) - 1, places=9)

    def test_zero_buy_price_is_safe(self):
        self.assertEqual(self.costs.net_return(0, 100), 0.0)


if __name__ == "__main__":
    unittest.main()
