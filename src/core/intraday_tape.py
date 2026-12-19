"""실시간 시세 샘플로 당일 5분봉을 조립하고 초단기 미세구조 지표를 계산한다.

KIS 현재가 조회는 현재가·누적거래량·누적거래대금을 준다. 이를 폴링할 때마다
IntradayTape에 넣으면 별도 분봉 API 없이도 다음을 계산할 수 있다.

  - 세션 VWAP (누적거래대금 / 누적거래량, 없으면 샘플 가중평균 가격)
  - 직전 완성 5분봉의 거래량 급증비 (직전 봉 거래량 / 이전 봉 평균 거래량)
  - 직전 완성 5분봉의 종가 위치 (0=저가, 1=고가) — 윗꼬리 여부 판단

백테스트(5분봉 리플레이)도 같은 정의를 쓰므로 실전과 검증의 규칙이 일치한다.
"""

from datetime import datetime, timedelta
from typing import Optional


class IntradayTape:
    def __init__(self, bar_minutes: int = 5, max_bars: int = 120, max_prior_bars: int = 10):
        self.bar_minutes = int(bar_minutes)
        self.max_bars = int(max_bars)
        self.max_prior_bars = int(max_prior_bars)
        self._date = None
        self._bars = []
        self._last_cum_volume = None
        self._turnover = 0.0
        self._volume = 0.0
        self._last_trade_value = None

    # ── 내부 헬퍼 ────────────────────────────────────────────────────────────
    def reset(self):
        self._date = None
        self._bars = []
        self._last_cum_volume = None
        self._turnover = 0.0
        self._volume = 0.0
        self._last_trade_value = None

    def _bucket_start(self, ts: datetime) -> datetime:
        minute = (ts.minute // self.bar_minutes) * self.bar_minutes
        return ts.replace(minute=minute, second=0, microsecond=0)

    @property
    def bars(self):
        return self._bars

    # ── 데이터 입력 ──────────────────────────────────────────────────────────
    def update(
        self,
        price: float,
        cum_volume: float,
        ts: datetime,
        trade_value: Optional[float] = None,
    ) -> "IntradayTape":
        """시세 샘플 한 건을 반영한다.

        price: 현재가, cum_volume: 당일 누적거래량, ts: 시각(로컬),
        trade_value: 당일 누적거래대금(선택).
        """
        if price is None or price <= 0:
            return self
        price = float(price)

        if self._date != ts.date():
            self.reset()
            self._date = ts.date()

        cum = max(0.0, float(cum_volume or 0.0))
        if self._last_cum_volume is None:
            # 장 시작 직후 첫 샘플: 누적거래량 전체를 첫 봉 거래량으로 반영
            delta = cum
        else:
            delta = max(0.0, cum - self._last_cum_volume)
        self._last_cum_volume = cum

        self._volume += delta
        self._turnover += price * delta
        if trade_value is not None and trade_value > 0:
            self._last_trade_value = float(trade_value)

        start = self._bucket_start(ts)
        end = start + timedelta(minutes=self.bar_minutes)
        if not self._bars or self._bars[-1]["start"] != start:
            self._bars.append({
                "start": start, "end": end, "open": price, "high": price,
                "low": price, "close": price, "volume": delta,
            })
            if len(self._bars) > self.max_bars:
                self._bars = self._bars[-self.max_bars:]
        else:
            bar = self._bars[-1]
            bar["high"] = max(bar["high"], price)
            bar["low"] = min(bar["low"], price)
            bar["close"] = price
            bar["volume"] += delta
        return self

    # ── 지표 ─────────────────────────────────────────────────────────────────
    def completed_bars(self, ts: datetime):
        """ts 시점에 이미 완성된 봉 목록(종료시각 <= ts)."""
        return [b for b in self._bars if b["end"] <= ts]

    def session_vwap(self, quote: Optional[dict] = None) -> Optional[float]:
        """세션 VWAP. 누적거래대금이 있으면 정확값, 없으면 샘플 가중평균."""
        if quote:
            tv = quote.get("trade_value")
            vol = quote.get("volume")
            if tv and vol and float(vol) > 0 and float(tv) > 0:
                return float(tv) / float(vol)
        if self._last_trade_value and self._volume > 0:
            return self._last_trade_value / self._volume
        if self._volume > 0 and self._turnover > 0:
            return self._turnover / self._volume
        return None

    def volume_surge_ratio(self, ts: datetime) -> Optional[float]:
        """직전 완성봉 거래량 / 직전 최대 10개 완성봉 평균 거래량.

        완성봉이 3개 미만이면 None(표본 부족).
        """
        comp = self.completed_bars(ts)
        if len(comp) < 3:
            return None
        last_vol = comp[-1]["volume"]
        prior = comp[:-1][-self.max_prior_bars:]
        avg = sum(b["volume"] for b in prior) / len(prior) if prior else 0.0
        if avg <= 0:
            return None
        return last_vol / avg

    def last_bar_close_position(self, ts: datetime) -> Optional[float]:
        """직전 완성봉 종가의 봉 내 위치(0=저가, 1=고가). 완성봉 없으면 None."""
        comp = self.completed_bars(ts)
        if not comp:
            return None
        bar = comp[-1]
        if bar["high"] > bar["low"]:
            return (bar["close"] - bar["low"]) / (bar["high"] - bar["low"])
        return 0.5
