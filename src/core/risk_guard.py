"""당일 리스크 가드 — 쿨다운, 연속손실·일일손실 서킷브레이커, 변동성 역가중 사이징.

기존 전략에는 손절 직후 같은 종목을 다시 쫓아 들어가는 것(뇌동 재진입),
연속 손실 뒤에도 계속 매매하는 것, 변동성이 큰 종목에 똑같은 비중을
넣는 것을 막는 장치가 없었다. 이 모듈은 그 규칙을 상태 기계로 관리한다.

  - 종목별 쿨다운: 손절(ATR 손절/트레일링/본전 스탑) 후 stop_loss_cooldown_minutes,
    일반 손실 후 loss_cooldown_minutes 동안 해당 종목 신규 진입 금지
  - 연속 손실 서킷브레이커: max_consecutive_losses회 연속 순손실 시 당일 신규 진입 중단
  - 일일 최대 낙폭 한도: 당일 실현 순손실이 당일 시작 자본의 daily_loss_limit_pct를
    넘으면 당일 신규 진입 중단
  - 일일 최대 거래횟수: max_trades_per_day회 초과 진입 금지
  - 변동성 역가중 사이징: volatility_scale(atr_pct) ∈ [floor, cap]
"""

from datetime import datetime
from typing import Dict, Optional, Tuple

from .indicators import clamp


STOP_EXIT_CODES = {"stop_loss", "gap_stop", "trailing_stop", "breakeven_stop"}


class RiskGuard:
    def __init__(
        self,
        max_consecutive_losses: int = 2,
        daily_loss_limit_pct: float = 0.03,
        max_trades_per_day: int = 3,
        loss_cooldown_minutes: int = 60,
        stop_loss_cooldown_minutes: int = 1440,
        volatility_target_atr: float = 0.03,
        volatility_scale_floor: float = 0.35,
        volatility_scale_cap: float = 1.0,
    ):
        self.max_consecutive_losses = int(max_consecutive_losses)
        self.daily_loss_limit_pct = float(daily_loss_limit_pct)
        self.max_trades_per_day = int(max_trades_per_day)
        self.loss_cooldown_minutes = int(loss_cooldown_minutes)
        self.stop_loss_cooldown_minutes = int(stop_loss_cooldown_minutes)
        self.volatility_target_atr = float(volatility_target_atr) if volatility_target_atr else 0.0
        self.volatility_scale_floor = float(volatility_scale_floor)
        self.volatility_scale_cap = float(volatility_scale_cap)

        self.day_key = None
        self.day_start_equity: Optional[float] = None
        self.daily_pnl = 0.0
        self.trades_today = 0
        self.consecutive_losses = 0
        self.halted = False
        self.halt_reason = ""
        # 종목별 쿨다운 만료 시각 (epoch seconds)
        self.cooldown_until: Dict[str, float] = {}

    # ── 일자 관리 ────────────────────────────────────────────────────────────
    def start_day(self, day_key=None, equity: Optional[float] = None) -> None:
        """새 거래일 시작: 당일 카운터 초기화(종목 쿨다운은 유지)."""
        self.day_key = day_key
        self.day_start_equity = float(equity) if equity else None
        self.daily_pnl = 0.0
        self.trades_today = 0
        self.consecutive_losses = 0
        self.halted = False
        self.halt_reason = ""

    def set_day_start_equity(self, equity: float) -> None:
        """당일 시작 자본이 아직 없을 때 최초로 확보한 값으로 설정한다."""
        if self.day_start_equity is None and equity and equity > 0:
            self.day_start_equity = float(equity)

    # ── 진입 가능 여부 ────────────────────────────────────────────────────────
    def can_enter(self, code: str, now) -> Tuple[bool, str]:
        """신규 진입 허용 여부와 사유를 반환한다. now는 epoch(float) 또는 datetime."""
        if self.halted:
            return False, f"서킷브레이커 발동({self.halt_reason})"
        if self.max_trades_per_day and self.trades_today >= self.max_trades_per_day:
            return False, f"일일 최대 거래횟수({self.max_trades_per_day}회) 도달"
        until = self.cooldown_until.get(code)
        if until is not None:
            now_epoch = self._to_epoch(now)
            if now_epoch < until:
                remain = int((until - now_epoch) // 60) + 1
                return False, f"손실 쿨다운({code}, 약 {remain}분 남음)"
        return True, ""

    # ── 매매 결과 기록 ────────────────────────────────────────────────────────
    def record_trade(self, code: str, net_pnl: float, now, reason_code: str = "",
                     equity: Optional[float] = None) -> None:
        """청산 결과(순손익)를 기록해 쿨다운·서킷브레이커를 갱신한다."""
        if equity and equity > 0:
            self.set_day_start_equity(equity)
        self.trades_today += 1
        self.daily_pnl += float(net_pnl)
        now_epoch = self._to_epoch(now)

        if net_pnl > 0:
            self.consecutive_losses = 0
        else:
            self.consecutive_losses += 1
            minutes = (self.stop_loss_cooldown_minutes
                       if reason_code in STOP_EXIT_CODES else self.loss_cooldown_minutes)
            if minutes and minutes > 0:
                self.cooldown_until[code] = now_epoch + minutes * 60.0
            if (self.max_consecutive_losses > 0
                    and self.consecutive_losses >= self.max_consecutive_losses):
                self.halted = True
                self.halt_reason = f"연속 {self.consecutive_losses}회 손실"

        if self.daily_loss_limit_pct > 0 and self.day_start_equity:
            limit = -abs(self.daily_loss_limit_pct) * self.day_start_equity
            if self.daily_pnl <= limit and not self.halted:
                self.halted = True
                self.halt_reason = (
                    f"일일 최대 손실 한도({self.daily_loss_limit_pct * 100:.1f}%) 초과")

    # ── 변동성 역가중 사이징 ──────────────────────────────────────────────────
    def volatility_scale(self, atr_pct: Optional[float]) -> float:
        """목표 ATR 대비 종목 ATR이 클수록 포지션을 줄인다. [floor, cap] 범위."""
        if not self.volatility_target_atr or not atr_pct or atr_pct <= 0:
            return 1.0
        raw = self.volatility_target_atr / float(atr_pct)
        return clamp(raw, self.volatility_scale_floor, self.volatility_scale_cap)

    # ── 상태 ─────────────────────────────────────────────────────────────────
    def state(self) -> dict:
        return {
            "halted": self.halted,
            "halt_reason": self.halt_reason,
            "consecutive_losses": self.consecutive_losses,
            "daily_pnl": round(self.daily_pnl, 2),
            "trades_today": self.trades_today,
            "day_start_equity": self.day_start_equity,
        }

    # ── 저장·복원 (재시작 시 서킷브레이커가 풀리지 않도록) ─────────────────────
    def to_dict(self) -> dict:
        return {
            "day_key": self.day_key,
            "day_start_equity": self.day_start_equity,
            "daily_pnl": self.daily_pnl,
            "trades_today": self.trades_today,
            "consecutive_losses": self.consecutive_losses,
            "halted": self.halted,
            "halt_reason": self.halt_reason,
            "cooldown_until": dict(self.cooldown_until),
        }

    def load_dict(self, data: dict, include_daily: bool = True,
                  now_epoch: Optional[float] = None) -> None:
        """저장된 상태를 복원한다. 종목 쿨다운은 아직 남은 것만, 일일 값은
        include_daily일 때만 복원한다."""
        data = data or {}
        for code, until in (data.get("cooldown_until") or {}).items():
            try:
                until = float(until)
            except (TypeError, ValueError):
                continue
            if now_epoch is None or until > now_epoch:
                self.cooldown_until[code] = max(until, self.cooldown_until.get(code, 0.0))
        if not include_daily:
            return
        self.day_key = data.get("day_key", self.day_key)
        equity = data.get("day_start_equity")
        self.day_start_equity = float(equity) if equity else self.day_start_equity
        self.daily_pnl = float(data.get("daily_pnl") or 0.0)
        self.trades_today = int(data.get("trades_today") or 0)
        self.consecutive_losses = int(data.get("consecutive_losses") or 0)
        self.halted = bool(data.get("halted", False))
        self.halt_reason = str(data.get("halt_reason") or "")

    @staticmethod
    def _to_epoch(now) -> float:
        if isinstance(now, datetime):
            return now.timestamp()
        return float(now)
