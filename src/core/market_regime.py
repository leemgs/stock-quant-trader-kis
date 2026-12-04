import time
import logging

import requests

try:
    import yfinance as yf  # 폴백용 (직접 조회 실패 시)
except Exception:  # noqa: BLE001
    yf = None


# 국면 상태 상수
BULL = "BULL"        # 상승세 — 추세선 위 + 당일 상승
NEUTRAL = "NEUTRAL"  # 중립   — 추세선 위이나 당일 약세
BEAR = "BEAR"        # 하락세 — 추세선 이탈 또는 당일 급락


class MarketRegimeFilter:
    """한국·미국 시장의 국면(상승/중립/하락)을 판정하여 신규 매수를 게이트하는 필터.

    기본 전략은 '양국 시장이 상승세일 때만 단타 진입'이다. 개별 종목의 모멘텀
    신호와 별개로, 시장 대표 지수 자체가 상승세가 아니면 신규 매수를 시도하지
    않는다. (보유 포지션의 익절/손절/청산은 이 필터와 무관하게 항상 동작해야
    하므로, 이 필터는 오직 '신규 진입'만 차단한다.)

    ── 지수 단위 판정 ──────────────────────────────────────────────────────
      BEAR    : 현재가가 이동평균선(기본 20일) 아래  또는  당일 -crash_threshold 이하 급락
      BULL    : 현재가가 이동평균선 이상  그리고  당일 등락률 >= 0
      NEUTRAL : 그 외 (추세선 위이나 당일 소폭 약세)

    ── 국가 단위 종합 ──────────────────────────────────────────────────────
    한 국가의 여러 지수(예: KOSPI + KOSDAQ)를 다음과 같이 종합한다.
      BEAR    : 하나라도 BEAR          (보수적 — 한쪽만 무너져도 하락으로 본다)
      BULL    : 전부 BULL
      NEUTRAL : 그 외

    ── 국가 간 종합 (country_policy) ───────────────────────────────────────
      'any' (기본) : 한 나라라도 BEAR이면 매수 차단 — 자본 보존 우선
      'all'        : 모든 나라가 BEAR일 때만 매수 차단

    ── 진입 조건 (entry_mode) ──────────────────────────────────────────────
      'bull_only' (기본) : 감시 국가가 전부 BULL일 때만 매수 허용
      'not_bear'         : BEAR 차단 조건에만 걸리지 않으면 매수 허용 (중립장 허용)

    yfinance 호출 부하 및 rate limit을 고려하여 판정 결과를 cache_ttl초 동안 캐시한다.
    데이터 조회에 실패하면(네트워크 오류 등) 직전 정상 판정값을 재사용하며, 그마저 없으면
    매매를 불필요하게 전면 중단하지 않도록 '차단 안 함'(fail-open)으로 간주하고 경고만 남긴다.
    """

    # 지수 심볼 → (국가 코드, 사람이 읽기 쉬운 이름)
    _INDEX_META = {
        "^KS11": ("KR", "KOSPI"),
        "^KQ11": ("KR", "KOSDAQ"),
        "^GSPC": ("US", "S&P500"),
        "^IXIC": ("US", "NASDAQ"),
        "^DJI": ("US", "DOW"),
        "^RUT": ("US", "RUSSELL2000"),
    }

    _COUNTRY_NAMES = {"KR": "한국", "US": "미국"}

    def __init__(self, indices=None, ma_window=20, crash_threshold=0.015,
                 cache_ttl=300, aggregation="any", country_policy=None,
                 entry_mode="bull_only"):
        # 감시 대상 지수 (기본: 한국 코스피·코스닥 + 미국 S&P500·나스닥)
        self.indices = indices if indices else ["^KS11", "^KQ11", "^GSPC", "^IXIC"]
        # 추세 판정용 이동평균 기간(일)
        self.ma_window = int(ma_window)
        # 급락 판정 임계값 (0.015 = 당일 -1.5% 이하 급락 시 BEAR)
        self.crash_threshold = float(crash_threshold)
        # 판정 결과 캐시 유효시간(초)
        self.cache_ttl = int(cache_ttl)

        # 국가 간 종합 방식. 구버전 설정 키(aggregation)를 그대로 쓰던 배포본과의
        # 호환을 위해 country_policy가 없으면 aggregation 값을 승계한다.
        policy = country_policy if country_policy else aggregation
        self.country_policy = policy if policy in ("any", "all") else "any"
        # 하위 호환: 기존 코드가 참조하던 속성명 유지
        self.aggregation = self.country_policy

        self.entry_mode = entry_mode if entry_mode in ("bull_only", "not_bear") else "bull_only"

        # 캐시: {'blocked': bool, 'reason': str, 'detail': dict, 'time': float}
        self._cache = {"blocked": False, "reason": "", "detail": {}, "time": 0.0}
        # 마지막으로 성공적으로 판정한 결과 (조회 실패 시 재사용)
        self._last_good = None

    # ── 이름 헬퍼 ────────────────────────────────────────────────────────────
    def _index_name(self, symbol):
        meta = self._INDEX_META.get(symbol)
        return meta[1] if meta else symbol

    def _index_country(self, symbol):
        """지수가 속한 국가 코드. 미등록 심볼은 자기 자신을 하나의 그룹으로 취급한다."""
        meta = self._INDEX_META.get(symbol)
        return meta[0] if meta else symbol

    def _country_name(self, country):
        return self._COUNTRY_NAMES.get(country, country)

    # ── 데이터 조회 ──────────────────────────────────────────────────────────
    def _fetch_closes(self, symbol):
        """일봉 종가 리스트를 반환. 야후 차트 API(requests) 우선, 실패 시 yfinance 폴백.

        서버에 고정된 구버전 yfinance(0.2.31)가 야후 API 변경으로 조회에 계속 실패해
        하락장 필터가 무력화되던 문제를 피하기 위해, 대시보드와 동일한 경량 차트
        엔드포인트를 직접 호출한다.
        """
        headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
        for host in ("query1.finance.yahoo.com", "query2.finance.yahoo.com"):
            url = f"https://{host}/v8/finance/chart/{symbol}?range=1y&interval=1d"
            try:
                resp = requests.get(url, headers=headers, timeout=10)
                resp.raise_for_status()
                data = resp.json()
                result = (data.get("chart", {}).get("result") or [None])[0]
                if not result:
                    continue
                quote = (result.get("indicators", {}).get("quote") or [{}])[0]
                closes = [c for c in (quote.get("close") or []) if c is not None]
                if len(closes) >= 2:
                    return [float(c) for c in closes]
            except Exception:  # noqa: BLE001
                continue
        # 폴백: yfinance
        if yf is not None:
            try:
                lookback_days = max(self.ma_window * 2, 40)
                hist = yf.Ticker(symbol).history(period=f"{lookback_days}d")
                closes = hist["Close"].dropna() if hist is not None and "Close" in hist else None
                if closes is not None and len(closes) >= 2:
                    return [float(c) for c in closes.tolist()]
            except Exception:  # noqa: BLE001
                pass
        return None

    # ── 지수 단위 판정 ───────────────────────────────────────────────────────
    def _evaluate_index(self, symbol):
        """단일 지수의 국면을 판정. (state, reason) 반환. 데이터 부재 시 (None, 사유)."""
        closes = self._fetch_closes(symbol)
        if not closes or len(closes) < 2:
            return None, f"{self._index_name(symbol)} 데이터 부족"

        current = float(closes[-1])
        prev_close = float(closes[-2])
        change_pct = (current - prev_close) / prev_close if prev_close else 0.0

        # 이동평균은 확보된 데이터가 부족하면 가능한 범위(최소 5)로 축소하여 계산
        window = min(self.ma_window, len(closes))
        window = max(window, 5) if len(closes) >= 5 else len(closes)
        ma = float(sum(closes[-window:]) / window)

        below_ma = current < ma
        acute_crash = change_pct <= -self.crash_threshold

        name = self._index_name(symbol)
        if below_ma or acute_crash:
            parts = []
            if below_ma:
                parts.append(f"{window}일 이평선({ma:,.1f}) 하회(현재 {current:,.1f})")
            if acute_crash:
                parts.append(f"당일 급락 {change_pct*100:+.2f}%")
            return BEAR, f"{name}: " + ", ".join(parts)

        if change_pct >= 0:
            return BULL, (f"{name}: 상승세(현재 {current:,.1f} ≥ {window}일 이평선 "
                          f"{ma:,.1f}, 당일 {change_pct*100:+.2f}%)")

        return NEUTRAL, (f"{name}: 중립(추세선 위이나 당일 {change_pct*100:+.2f}% 약세, "
                         f"현재 {current:,.1f} ≥ {window}일 이평선 {ma:,.1f})")

    # ── 국가 단위 종합 ───────────────────────────────────────────────────────
    def _aggregate_country(self, states):
        """한 국가의 지수 상태 목록을 종합. 하나라도 BEAR면 BEAR, 전부 BULL이면 BULL."""
        if any(s == BEAR for s in states):
            return BEAR
        if states and all(s == BULL for s in states):
            return BULL
        return NEUTRAL

    def _compute(self):
        """감시 지수 전체를 평가하여 (신규 매수 차단 여부, 사유, 상세)를 산출."""
        # 국가별로 (state, reason) 수집 — 데이터 확보에 성공한 지수만
        by_country = {}
        for symbol in self.indices:
            try:
                state, reason = self._evaluate_index(symbol)
            except Exception as e:  # noqa: BLE001
                logging.warning(f"⚠️ [MarketRegime] {self._index_name(symbol)} 지수 조회 에러: {e}")
                continue
            if state is None:
                logging.warning(f"⚠️ [MarketRegime] {reason}")
                continue
            by_country.setdefault(self._index_country(symbol), []).append((state, reason))

        if not by_country:
            # 모든 지수 조회 실패 → 직전 정상값 재사용, 없으면 fail-open
            if self._last_good is not None:
                logging.warning("⚠️ [MarketRegime] 지수 데이터 조회 실패. 직전 판정값을 재사용합니다.")
                return (self._last_good["blocked"], self._last_good["reason"],
                        self._last_good["detail"])
            logging.warning("⚠️ [MarketRegime] 지수 데이터 조회 실패 및 이전 판정값 없음. 매수를 차단하지 않습니다.")
            return False, "지수 데이터 부재 (fail-open)", {}

        country_states = {}
        detail = {}
        for country, entries in by_country.items():
            states = [s for s, _ in entries]
            cstate = self._aggregate_country(states)
            country_states[country] = cstate
            detail[country] = {
                "state": cstate,
                "indices": [{"state": s, "reason": r} for s, r in entries],
            }

        bear_countries = [c for c, s in country_states.items() if s == BEAR]

        # 1단계: 하락 국면에 의한 차단
        if self.country_policy == "all":
            bear_blocked = len(bear_countries) == len(country_states)
        else:  # 'any'
            bear_blocked = len(bear_countries) > 0

        # 2단계: 진입 조건 (상승세 요구)
        non_bull = [c for c, s in country_states.items() if s != BULL]
        bull_blocked = bool(non_bull) if self.entry_mode == "bull_only" else False

        blocked = bear_blocked or bull_blocked
        reason = self._build_reason(blocked, bear_blocked, bull_blocked,
                                    country_states, detail)

        self._last_good = {"blocked": blocked, "reason": reason, "detail": detail}
        return blocked, reason, detail

    def _build_reason(self, blocked, bear_blocked, bull_blocked, country_states, detail):
        """로그에 그대로 남길 사람이 읽는 사유 문자열을 만든다."""
        summary = ", ".join(
            f"{self._country_name(c)} {s}" for c, s in sorted(country_states.items())
        )
        if not blocked:
            return f"[{summary}] 전 시장 상승세 — 신규 매수 허용"

        causes = []
        if bear_blocked:
            bears = [c for c, s in country_states.items() if s == BEAR]
            names = "·".join(self._country_name(c) for c in sorted(bears))
            causes.append(f"{names} 하락 국면")
        if bull_blocked:
            non_bull = [c for c, s in country_states.items() if s != BULL]
            names = "·".join(self._country_name(c) for c in sorted(non_bull))
            causes.append(f"{names} 상승세 미확인")

        # 차단 근거가 된 지수의 구체적 수치를 덧붙여 '왜 막혔는지' 추적 가능하게 함
        evidence = []
        for country in sorted(detail):
            if country_states[country] == BULL:
                continue
            for idx in detail[country]["indices"]:
                if idx["state"] != BULL:
                    evidence.append(idx["reason"])

        text = f"[{summary}] " + " / ".join(causes)
        if evidence:
            text += " — " + "; ".join(evidence)
        return text

    # ── 공개 API ─────────────────────────────────────────────────────────────
    def evaluate(self, force=False):
        """(신규 매수 차단 여부, 사유)를 반환. cache_ttl초 동안 결과를 캐시한다."""
        blocked, reason, _ = self.evaluate_detail(force=force)
        return blocked, reason

    def evaluate_detail(self, force=False):
        """(차단 여부, 사유, 국가별 상세)를 반환."""
        now = time.time()
        if not force and now - self._cache["time"] < self.cache_ttl and self._cache["time"] > 0:
            return self._cache["blocked"], self._cache["reason"], self._cache["detail"]

        blocked, reason, detail = self._compute()
        self._cache = {"blocked": blocked, "reason": reason, "detail": detail, "time": now}
        return blocked, reason, detail

    def is_bear_market(self, force=False):
        """신규 매수가 차단되어야 하면 True. (하위 호환용 별칭)"""
        blocked, _ = self.evaluate(force=force)
        return blocked

    def should_block_new_buy(self, force=False):
        """신규 매수를 차단해야 하면 True."""
        blocked, _ = self.evaluate(force=force)
        return blocked
