"""비용 인식(Anti-cost) 동적 청산 정책.

기존 전략의 고정 손절(-1.5%)·고정 익절(+5%)·고정 트레일링은 종목 변동성과
거래비용을 무시했다. 이 모듈은 다음을 한 곳에서 계산한다.

  1) ATR 기반 동적 손절     : stop_pct = clamp(atr_stop_mult × 일봉 ATR%, 최소, 최대)
  2) 비용 인식 익절 목표     : max(손익비 × 손절폭, 왕복비용 + 최소순마진), 상한 take_profit
  3) 본전 스탑(breakeven)   : +breakeven_after_r R 도달 시 손절선을 비용 회수 가격으로 상향
  4) ATR 기반 트레일링 스탑  : 활성화/거리 모두 ATR%에 연동(상·하한 클램프), 본전 이상 유지
  5) 시간 손절(횡보 청산)    : 최대 보유시간 경과 시 순수익률이 기준 미만이면 청산

실전(가격 단위 판정: evaluate_price)과 백테스트(봉 OHLC 판정: check_bar)가 같은
상태 필드를 공유하므로 두 경로의 규칙이 동일하다. 봉 판정에서는 같은 봉 안에서
손절과 목표가 동시에 닿으면 보수적으로 손절을 먼저 적용한다.
"""

from typing import Optional, Tuple

from .indicators import clamp
from .trading_costs import TradingCosts


class ExitPolicy:
    def __init__(
        self,
        costs: Optional[TradingCosts] = None,
        take_profit: float = 0.05,
        stop_loss: float = 0.015,
        atr_stop_mult: float = 0.45,
        min_stop_pct: float = 0.008,
        max_stop_pct: float = 0.03,
        risk_reward_ratio: float = 1.5,
        min_net_margin: float = 0.005,
        trail_activation_pct: float = 0.02,
        trail_stop_pct: float = 0.015,
        trail_activation_atr_mult: float = 0.5,
        trail_atr_mult: float = 0.25,
        trail_min_activation: float = 0.01,
        trail_max_activation: float = 0.03,
        trail_min_distance: float = 0.006,
        trail_max_distance: float = 0.02,
        breakeven_after_r: float = 1.0,
        time_stop_seconds: int = 10800,
        timeout_profit_threshold: float = 0.01,
    ):
        self.costs = costs or TradingCosts()
        self.take_profit = float(take_profit)
        self.stop_loss = float(stop_loss)
        self.atr_stop_mult = float(atr_stop_mult)
        self.min_stop_pct = float(min_stop_pct)
        self.max_stop_pct = float(max_stop_pct)
        self.risk_reward_ratio = float(risk_reward_ratio)
        self.min_net_margin = float(min_net_margin)
        self.trail_activation_pct = float(trail_activation_pct)
        self.trail_stop_pct = float(trail_stop_pct)
        self.trail_activation_atr_mult = float(trail_activation_atr_mult)
        self.trail_atr_mult = float(trail_atr_mult)
        self.trail_min_activation = float(trail_min_activation)
        self.trail_max_activation = float(trail_max_activation)
        self.trail_min_distance = float(trail_min_distance)
        self.trail_max_distance = float(trail_max_distance)
        self.breakeven_after_r = float(breakeven_after_r)
        self.time_stop_seconds = int(time_stop_seconds)
        self.timeout_profit_threshold = float(timeout_profit_threshold)

    # ── 진입 시 청산 계획 ────────────────────────────────────────────────────
    def plan_entry(self, buy_price: float, atr_pct: Optional[float] = None) -> dict:
        """진입가와 일봉 ATR%로 손절가·목표가·트레일링 파라미터를 계산한다."""
        if atr_pct and atr_pct > 0:
            stop_pct = clamp(self.atr_stop_mult * atr_pct, self.min_stop_pct, self.max_stop_pct)
            activation = clamp(self.trail_activation_atr_mult * atr_pct,
                               self.trail_min_activation, self.trail_max_activation)
            trail_dist = clamp(self.trail_atr_mult * atr_pct,
                               self.trail_min_distance, self.trail_max_distance)
        else:
            # ATR을 구하지 못하면 기존 고정 파라미터로 안전하게 폴백
            stop_pct = self.stop_loss
            activation = self.trail_activation_pct
            trail_dist = self.trail_stop_pct

        min_target_pct = self.costs.round_trip_rate() + self.min_net_margin
        target_pct = min(self.take_profit,
                         max(self.risk_reward_ratio * stop_pct, min_target_pct))
        risk_per_share = buy_price * stop_pct
        breakeven_price = self.costs.breakeven_price(buy_price)
        return {
            "stop_price": buy_price * (1.0 - stop_pct),
            "target_price": buy_price * (1.0 + target_pct),
            "breakeven_price": breakeven_price,
            "risk_per_share": risk_per_share,
            "stop_pct": stop_pct,
            "target_pct": target_pct,
            "trail_high": buy_price,
            "trail_active": False,
            "trail_stop": None,
            "trail_activation_pct": activation,
            "trail_dist_pct": trail_dist,
            "atr_pct": atr_pct,
        }

    def ensure_state(self, pos: dict, atr_pct: Optional[float] = None) -> dict:
        """DB/계좌 동기화로 복구된 포지션에도 청산 상태 필드를 채워 넣는다."""
        if "stop_price" not in pos or "target_price" not in pos or "breakeven_price" not in pos:
            plan = self.plan_entry(pos["buy_price"], atr_pct if atr_pct is not None else pos.get("atr_pct"))
            for key, value in plan.items():
                if key in ("trail_high", "trail_active", "trail_stop") and key in pos:
                    continue
                pos[key] = value
        pos.setdefault("trail_high", pos["buy_price"])
        pos.setdefault("trail_active", False)
        pos.setdefault("trail_stop", None)
        pos.setdefault("trail_activation_pct", self.trail_activation_pct)
        pos.setdefault("trail_dist_pct", self.trail_stop_pct)
        pos.setdefault("risk_per_share", pos["buy_price"] * self.stop_loss)
        pos.setdefault("breakeven_price", self.costs.breakeven_price(pos["buy_price"]))
        return pos

    # ── 트레일링/본전 스탑 갱신 ──────────────────────────────────────────────
    def update_trailing(self, pos: dict, high_price: float) -> dict:
        """새 고점을 반영해 본전 스탑·트레일링 스탑을 끌어올린다."""
        buy = pos["buy_price"]
        if high_price is None or high_price <= 0:
            return pos
        if high_price > pos.get("trail_high", buy):
            pos["trail_high"] = high_price
        trail_high = pos["trail_high"]

        breakeven = pos.get("breakeven_price") or self.costs.breakeven_price(buy)
        risk = pos.get("risk_per_share") or buy * self.stop_loss
        if self.breakeven_after_r > 0 and risk > 0:
            if (trail_high - buy) >= self.breakeven_after_r * risk:
                if breakeven > pos.get("stop_price", 0):
                    pos["stop_price"] = breakeven

        activation = pos.get("trail_activation_pct", self.trail_activation_pct)
        if buy > 0 and (trail_high - buy) / buy >= activation:
            pos["trail_active"] = True
        if pos.get("trail_active"):
            dist = pos.get("trail_dist_pct", self.trail_stop_pct)
            candidate = max(trail_high * (1.0 - dist), breakeven)
            if pos.get("trail_stop") is None or candidate > pos["trail_stop"]:
                pos["trail_stop"] = candidate
        return pos

    # ── 실전: 현재가 단위 판정 ────────────────────────────────────────────────
    def evaluate_price(self, pos: dict, price: float, now_ts: float) -> Tuple[bool, str, str]:
        """(청산여부, 사유코드, 사람이 읽는 사유) 반환."""
        buy = pos["buy_price"]
        stop = pos.get("stop_price")
        breakeven = pos.get("breakeven_price")
        if stop is not None and price <= stop:
            if breakeven is not None and stop >= breakeven:
                return True, "breakeven_stop", f"본전 스탑 ({stop:,.0f}원, 비용 회수선)"
            return True, "stop_loss", f"ATR 동적 손절 ({stop:,.0f}원)"
        if pos.get("trail_active") and pos.get("trail_stop") is not None and price <= pos["trail_stop"]:
            peak = pos.get("trail_high", buy)
            return True, "trailing_stop", (
                f"트레일링 스탑 (고점 {peak:,.0f}원에서 되돌림, 기준 {pos['trail_stop']:,.0f}원)")
        target = pos.get("target_price")
        if target is not None and price >= target:
            return True, "take_profit", f"목표 익절 (+{(target / buy - 1) * 100:.2f}%, {target:,.0f}원)"
        elapsed = now_ts - pos.get("buy_time", now_ts)
        if self.time_stop_seconds > 0 and elapsed >= self.time_stop_seconds:
            net_ret = self.costs.net_return(buy, price)
            minutes = int(elapsed // 60)
            if net_ret >= self.timeout_profit_threshold:
                return True, "time_profit", (
                    f"시간 경과 익절 ({minutes}분, 순수익 {net_ret * 100:+.2f}%)")
            return True, "time_stop", (
                f"시간 손절·횡보 청산 ({minutes}분, 순수익 {net_ret * 100:+.2f}%)")
        return False, "", ""

    # ── 백테스트: 봉 OHLC 단위 판정 ──────────────────────────────────────────
    def check_bar(self, pos: dict, bar_open: float, bar_high: float, bar_low: float,
                  bar_close: float, now_ts: float) -> Tuple[bool, str, str, Optional[float]]:
        """봉 하나를 처리한다. (청산여부, 사유코드, 사유, 체결기준가) 반환.

        같은 봉에서 손절과 목표가가 모두 닿으면 보수적으로 손절을 먼저 적용한다.
        트레일링 스탑은 이 봉을 반영하기 *전*의 기준선으로 판정한 뒤,
        청산되지 않았을 때만 이 봉 고가로 갱신한다(같은 봉 고가-저가 순서를 모르므로 보수적).
        """
        buy = pos["buy_price"]
        stop = pos.get("stop_price")
        breakeven = pos.get("breakeven_price")
        if stop is not None:
            is_breakeven = breakeven is not None and stop >= breakeven
            if bar_open <= stop:
                code = "breakeven_stop" if is_breakeven else "gap_stop"
                return True, code, f"갭 하락 스탑 (시가 {bar_open:,.0f}원 ≤ 기준 {stop:,.0f}원)", bar_open
            if bar_low <= stop:
                code = "breakeven_stop" if is_breakeven else "stop_loss"
                return True, code, f"동적 손절 ({stop:,.0f}원 이탈)", stop
        if pos.get("trail_active") and pos.get("trail_stop") is not None:
            trail_stop = pos["trail_stop"]
            if bar_low <= trail_stop:
                fill = trail_stop if bar_open > trail_stop else bar_open
                return True, "trailing_stop", f"트레일링 스탑 ({trail_stop:,.0f}원 이탈)", fill
        target = pos.get("target_price")
        if target is not None and bar_high >= target:
            fill = max(target, bar_open)
            return True, "take_profit", f"목표 익절 ({fill:,.0f}원)", fill
        elapsed = now_ts - pos.get("buy_time", now_ts)
        if self.time_stop_seconds > 0 and elapsed >= self.time_stop_seconds:
            net_ret = self.costs.net_return(buy, bar_close)
            minutes = int(elapsed // 60)
            if net_ret >= self.timeout_profit_threshold:
                return True, "time_profit", f"시간 경과 익절 ({minutes}분, {net_ret * 100:+.2f}%)", bar_close
            return True, "time_stop", f"시간 손절·횡보 청산 ({minutes}분, {net_ret * 100:+.2f}%)", bar_close

        self.update_trailing(pos, bar_high)
        return False, "", "", None
