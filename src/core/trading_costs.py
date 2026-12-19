"""국내 주식 단타 거래비용 모델.

수수료·증권거래세·슬리피지를 하나의 객체로 묶어
'비용을 뺀 실질 손익'과 '손익분기 가격'을 일관되게 계산한다.

기본 가정 (2026년 기준, KIS 온라인 수수료 및 국내 주식 세율):
  - 위탁 수수료: 0.015% (매수·매도 각각)
  - 증권거래세: 0.20% (매도 시, 2026년부터 KOSPI 0.05%+농특세 0.15% / KOSDAQ 0.20%)
  - 슬리피지: 0.10% (매수·매도 각각, 시장가 주문 보수적 가정)

왕복 비용 ≈ 0.431% 로, 기존 코드의 `round_trip_cost` 기본값(0.5%)보다
약간 보수적으로 낮게 잡혀 있다. 필요하면 .env에서 조정할 수 있다.
"""

from dataclasses import dataclass


@dataclass
class TradingCosts:
    commission_rate: float = 0.00015
    sell_tax_rate: float = 0.0020
    slippage_rate: float = 0.0010

    @property
    def buy_cost_rate(self) -> float:
        """매수 측 비용률(수수료 + 슬리피지)."""
        return self.commission_rate + self.slippage_rate

    @property
    def sell_cost_rate(self) -> float:
        """매도 측 비용률(수수료 + 거래세 + 슬리피지)."""
        return self.commission_rate + self.sell_tax_rate + self.slippage_rate

    def round_trip_rate(self) -> float:
        """매수→매도 왕복 시 원금 대비 비용 비율."""
        return (1.0 + self.buy_cost_rate) / (1.0 - self.sell_cost_rate) - 1.0

    def buy_total(self, price: float, qty: int) -> float:
        """매수 시 실제로 나가는 총 현금."""
        return price * qty * (1.0 + self.buy_cost_rate)

    def sell_proceeds(self, price: float, qty: int) -> float:
        """매도 시 실제로 들어오는 총 현금."""
        return price * qty * (1.0 - self.sell_cost_rate)

    def net_pnl(self, buy_price: float, sell_price: float, qty: int) -> float:
        """비용을 모두 차감한 순손익(원)."""
        return self.sell_proceeds(sell_price, qty) - self.buy_total(buy_price, qty)

    def net_return(self, buy_price: float, sell_price: float) -> float:
        """비용 차감 후 순수익률(분수, 예: -0.004 = -0.4%)."""
        if buy_price <= 0:
            return 0.0
        return (sell_price * (1.0 - self.sell_cost_rate)) / (
            buy_price * (1.0 + self.buy_cost_rate)
        ) - 1.0

    def breakeven_price(self, buy_price: float) -> float:
        """비용을 회수해 순손익 0이 되는 매도 가격."""
        return buy_price * (1.0 + self.buy_cost_rate) / (1.0 - self.sell_cost_rate)

    def is_net_profitable(self, buy_price: float, sell_price: float) -> bool:
        """이 매도 가격이 비용 차감 후에도 플러스인지."""
        return sell_price > self.breakeven_price(buy_price)
