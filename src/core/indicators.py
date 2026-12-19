"""기술적 지표 계산 유틸리티 (외부 의존성 없이 순수 파이썬)."""

from typing import Optional, Sequence


def sma(values: Sequence[float], period: int) -> Optional[float]:
    """단순 이동평균(마지막 period 개). 데이터 부족 시 None."""
    if not values or period <= 0 or len(values) < period:
        return None
    window = list(values)[-period:]
    return sum(window) / len(window)


def true_range(high: float, low: float, prev_close: float) -> float:
    """True Range: 당일 변동폭과 전일 종가 갭을 함께 반영."""
    return max(high - low, abs(high - prev_close), abs(low - prev_close))


def average_true_range(
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    period: int = 14,
) -> Optional[float]:
    """마지막 period 구간의 TR 단순평균 ATR. 데이터 부족 시 None.

    highs/lows/closes는 시간순(오래된 것 → 최신)이어야 한다.
    첫 봉의 TR은 high-low로 계산하고, 이후 봉은 직전 종가를 사용한다.
    """
    n = min(len(highs), len(lows), len(closes))
    if n < 2 or period <= 0:
        return None
    trs = [highs[0] - lows[0]]
    for i in range(1, n):
        trs.append(true_range(highs[i], lows[i], closes[i - 1]))
    if len(trs) < period:
        return None
    return sum(trs[-period:]) / period


def daily_atr_pct(
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    period: int = 14,
) -> Optional[float]:
    """일봉 ATR을 마지막 종가로 나눈 비율(분수). 계산 불가 시 None."""
    atr = average_true_range(highs, lows, closes, period)
    if atr is None or not closes or closes[-1] <= 0:
        return None
    return atr / closes[-1]


def clamp(value: float, low: float, high: float) -> float:
    """value를 [low, high] 범위로 자른다."""
    if high < low:
        low, high = high, low
    return max(low, min(high, value))
