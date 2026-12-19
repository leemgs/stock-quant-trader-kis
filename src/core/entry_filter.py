"""진입 품질 필터 — 기존 스마트 모멘텀 신호 위에 얹는 2차 관문.

기존 신호(시가 대비 +1.5~7%, 3연속 상승, 당일 고점 근접)만으로는
'오전 초반 휩쏘', '이미 과확장된 추격 매수', '거래량 클라이맥스',
'약한 종가의 윗꼬리', '하락 추세 종목의 반등'을 걸러내지 못했다.

이 필터는 시세·거래량 데이터만으로 계산 가능한 6가지 조건을 추가로 본다.

  1) VWAP 추세 확인      : 현재가 ≥ 세션 VWAP (매수 우위)
  2) VWAP 괴리 밴드      : min_vwap_extension ≤ (현재가−VWAP)/VWAP ≤ max_vwap_extension
                            (너무 붙으면 모멘텀 없음, 너무 멀면 추격)
  3) 거래량 급증 밴드     : min_volume_surge ≤ (직전 5분봉 거래량 / 이전 봉 평균) ≤ max_volume_surge
                            (거래량 없는 돌파와 클라이맥스 폭증을 모두 배제)
  4) 당일 상승률 상한     : (현재가 / 전일종가 − 1) ≤ max_day_return (전일 대비 과확장 추격 방지)
  5) 종가 위치            : 직전 완성 5분봉 종가가 봉 내 상단 min_bar_close_position 이상
                            (윗꼬리 달린 약한 마감 배제)
  6) 종목 일봉 추세       : 현재가 ≥ 일봉 20일 이동평균 (일봉 데이터 확보 시)
"""

from typing import Optional, Tuple

from .indicators import clamp


class EnhancedEntryFilter:
    def __init__(
        self,
        min_vwap_extension: float = 0.008,
        max_vwap_extension: float = 0.025,
        min_volume_surge: Optional[float] = 0.8,
        max_volume_surge: Optional[float] = 1.5,
        max_day_return: Optional[float] = 0.05,
        min_bar_close_position: Optional[float] = 0.8,
        stock_trend_ma_window: int = 20,
        max_open_extension_atr: Optional[float] = None,
    ):
        self.min_vwap_extension = min_vwap_extension
        self.max_vwap_extension = max_vwap_extension
        self.min_volume_surge = min_volume_surge
        self.max_volume_surge = max_volume_surge
        self.max_day_return = max_day_return
        self.min_bar_close_position = min_bar_close_position
        self.stock_trend_ma_window = int(stock_trend_ma_window) if stock_trend_ma_window else 0
        self.max_open_extension_atr = max_open_extension_atr

    def evaluate(self, snapshot: dict) -> Tuple[bool, str]:
        """snapshot으로 (통과여부, 사유) 반환. 통과 시 사유는 '통과'."""
        price = float(snapshot.get("price") or 0)
        if price <= 0:
            return False, "가격 정보 없음"

        # 1) VWAP 추세 및 괴리 밴드
        vwap = snapshot.get("vwap")
        if vwap and vwap > 0:
            if price < vwap:
                return False, "VWAP 하회"
            extension = (price - vwap) / vwap
            if self.max_vwap_extension is not None and extension > self.max_vwap_extension:
                return False, f"VWAP 과확장(+{extension * 100:.2f}%)"
            if self.min_vwap_extension is not None and extension < self.min_vwap_extension:
                return False, f"VWAP 괴리 미달(+{extension * 100:.2f}%)"
        else:
            return False, "VWAP 계산 불가(표본 부족)"

        # 2) 거래량 급증 밴드
        surge = snapshot.get("volume_surge")
        if self.min_volume_surge is not None or self.max_volume_surge is not None:
            if surge is None:
                return False, "거래량 비교 표본 부족"
            if self.min_volume_surge is not None and surge < self.min_volume_surge:
                return False, f"거래량 부족(급증비 {surge:.2f} < {self.min_volume_surge})"
            if self.max_volume_surge is not None and surge > self.max_volume_surge:
                return False, f"거래량 클라이맥스(급증비 {surge:.2f} > {self.max_volume_surge})"

        # 3) 당일 상승률 상한(전일 종가 기준 추격 방지)
        prev_close = snapshot.get("prev_close")
        if self.max_day_return is not None and prev_close and prev_close > 0:
            day_return = price / prev_close - 1.0
            if day_return > self.max_day_return:
                return False, f"전일 대비 과상승(+{day_return * 100:.2f}%)"

        # 4) 직전 완성봉 종가 위치
        bar_pos = snapshot.get("bar_close_position")
        if self.min_bar_close_position is not None:
            if bar_pos is None:
                return False, "직전 봉 정보 없음"
            if bar_pos < self.min_bar_close_position:
                return False, f"약한 종가(봉 내 위치 {bar_pos:.2f})"

        # 5) 종목 일봉 추세 (MA20)
        if self.stock_trend_ma_window > 0:
            ma20 = snapshot.get("ma20")
            if ma20 and ma20 > 0 and price < ma20:
                return False, f"종목 일봉 {self.stock_trend_ma_window}일선 하회"

        # 6) (선택) 시가 대비 ATR 확장 상한
        if self.max_open_extension_atr is not None:
            atr_pct = snapshot.get("atr_pct")
            open_price = snapshot.get("open")
            if atr_pct and atr_pct > 0 and open_price and open_price > 0:
                pct_from_open = price / open_price - 1.0
                cap = clamp(self.max_open_extension_atr * atr_pct,
                            0.015, snapshot.get("max_breakout_threshold") or 0.07)
                if pct_from_open > cap:
                    return False, f"ATR 대비 과확장(+{pct_from_open * 100:.2f}%)"

        return True, "통과"
