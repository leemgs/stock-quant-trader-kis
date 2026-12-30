import gc
import numpy as np
import pandas as pd
import time
import logging
from datetime import datetime, timezone, timedelta
from .base_strategy import BaseStrategy
from core.leverage_manager import DynamicLeverageManager
from core.market_regime import MarketRegimeFilter
from core.trading_costs import TradingCosts
from core.exit_policy import ExitPolicy
from core.risk_guard import RiskGuard
from core.entry_filter import EnhancedEntryFilter
from core.intraday_tape import IntradayTape
from core.indicators import daily_atr_pct, sma
from core.market_session import get_market_status, off_hours_key, off_hours_reason
from core.portfolio import parse_kis_balance_response
from core.runtime_state import (
    Heartbeat, Watchdog, default_state_path, load_risk_state, save_risk_state)
from core.weekly_report import maybe_generate_weekly_report

class ExtremeGrowthStrategy(BaseStrategy):
    """
    지정된 자본금으로 지정된 기간 동안 목표 수익을 달성하기 위한 극단적 초단기/고위험 스캘핑 전략
    """
    def __init__(self, broker, universe, config, db=None):
        super().__init__(broker)
        self.universe = universe
        self.config = config.get('trading', {}).get('extreme_growth', {})
        self.take_profit = config.get('trading', {}).get('take_profit', 0.05)  # 익절: 5%
        self.db = db
        self.positions = {} # 현재 보유 포지션 관리
        # 잔고 동기화 시 KIS 응답에서 얻은 표시용 메타(종목명·현재가·평가손익)
        # — 실제 매매 판단에는 쓰지 않고 대시보드 캐시(balance_cache.json)에만 기록한다.
        self._holdings_meta = {}
        # 장외 대기 로그 스팸 방지용 마지막 로그 상태 키(날짜+사유)
        self._off_hours_log_key = None

        initial_capital = config.get('trading', {}).get('investment_budget', 10000)
        self.initial_capital = initial_capital
        self.max_trading_limit = config.get('trading', {}).get('max_trading_limit', 100000)
        self.leverage_manager = DynamicLeverageManager(initial_capital=initial_capital)
        self._cash_balance_cache = {'value': None, 'time': 0}  # 예수금 캐시 (30초)

        self.holding_timeout = int(self.config.get('holding_timeout', 1800))  # 30분 기본값
        self.daily_open_prices = {}
        self.traded_today = set()
        self.current_date = time.strftime("%Y-%m-%d")

        # ─── 스마트 모멘텀 전략 파라미터 ──────────────────────────────────────
        # 신규 매수 진입 시작 시간 (장초반 가짜 돌파/고변동성 손실 차단용, 고도화 기본 10:00)
        self.buy_start_time = self.config.get('buy_start_time', '10:00:00')
        # 신규 매수 진입 마감 시간 (장 마감 15:15 전 청산할 시간을 남기기 위해 기본 14:00)
        self.buy_end_time = self.config.get('buy_end_time', '14:00:00')
        # 진입 조건: 시가 대비 상승 임계값 (기본 1.5%) — 의미 있는 상승장에서만 진입
        self.breakout_threshold = float(self.config.get('breakout_threshold', 0.015))
        # 진입 조건: 시가 대비 최대 상승 제한값 (추격 매수 및 상단 꼭대기 물림 방지, 기본 7.0%)
        self.max_breakout_threshold = float(self.config.get('max_breakout_threshold', 0.07))
        # 진입 조건: 연속 상승 틱 수 — N번 연속 가격이 올라야 매수 신호 확정
        self.momentum_ticks = int(self.config.get('momentum_ticks', 3))
        # 진입 조건: 최소 모멘텀 상승률 (기본 0.2%)
        self.momentum_min_pct = float(self.config.get('momentum_min_pct', 0.002))
        # 진입 조건: 고점 대비 최대 하락 버퍼 (당일 최고가 대비 이 비율 내에 있어야 breakout으로 간주, 기본 1.0%)
        self.breakout_high_buffer = float(self.config.get('breakout_high_buffer', 0.01))
        # 손절 비율 (전체 설정의 trading section에서 읽어옴, 기본값 1.5%)
        # 불필요한 노이즈 손절을 완화하기 위해 .env에 설정이 없으면 기본값 2.5%(0.025) 적용 권장
        self.stop_loss = float(config.get('trading', {}).get('stop_loss', 0.025))
        # 손절 조건: 고점 대비 하락 비율 (트레일링 스탑, 기본 1.5%)
        self.trailing_stop_pct = float(self.config.get('trailing_stop', 0.015))
        # 트레일링 스탑 활성화 임계값 (트레일링 스탑 비율보다 최소 0.5% 이상 높게 설정하여 손실 매도 차단)
        self.trailing_stop_activation = float(self.config.get('trailing_activation', max(self.trailing_stop_pct + 0.005, self.take_profit * 0.5)))
        # 현재가 캐시 유효시간(초). 모멘텀 확인 반응성과 API 부하의 균형 (기본 5초)
        self.price_cache_ttl = int(self.config.get('price_cache_ttl', 5))
        # 청산 조건: 시간 초과 익절 마진 비율 (기본 1.0% 이상 시 청산)
        self.timeout_profit_threshold = float(self.config.get('timeout_profit_threshold', 0.01))
        # 진입 조건: 최소 전일 거래량 (기본 100,000주)
        self.min_prev_volume = int(self.config.get('min_prev_volume', 100000))
        # 진입 조건: 최소 당일 거래량 비율 (기본 전일 거래량 대비 5%)
        self.min_volume_ratio = float(self.config.get('min_volume_ratio', 0.05))
        # 진입 조건: 최소 주가 제한 (기본 2,000원 이상)
        self.min_stock_price = int(self.config.get('min_stock_price', 2000))
        # 왕복 거래비용 추정치(매수/매도 수수료 + 거래세 + 슬리피지, 기본 0.5%)
        # 손익분기 가드에 사용 — '수익으로 보이지만 비용 차감 후 실제론 손실'인
        # 가격에 청산하는 것을 방지한다.
        self.round_trip_cost = float(self.config.get('round_trip_cost', 0.005))

        # 종목별 최근 가격 이력 (deque, 모멘텀 계산용)
        from collections import deque as _deque
        self._deque = _deque
        self.price_history = {}   # code -> deque[float]
        # 종목별 포지션 보유 이후 최고가 (트레일링 스탑 기준가)
        self.trailing_high = {}   # code -> float

        # 최대 동시 보유 종목 수. extreme_growth 하위가 아닌 trading 레벨 설정이므로
        # self.config(= trading.extreme_growth)가 아니라 전체 config에서 읽어야 한다.
        self.max_stocks = int(config.get('trading', {}).get('max_stocks', 1))

        # 단타 원칙: 장 마감 시 손익과 무관하게 전량 청산하여 오버나잇 갭 리스크를 제거한다.
        # false로 두면 수익 포지션만 마감 청산하고 손실 포지션은 익일로 넘기는 구버전 동작.
        self.force_daily_liquidation = self.config.get('force_daily_liquidation', True)

        # ─── 고도화(Enhanced) 비용·청산·리스크·진입품질 모듈 ────────────────────
        # 기존 전략을 유지하면서도 기본값으로 고도화 로직을 켠다.
        # EXTREME_GROWTH_ENHANCED_ENABLE=false 로 두면 기존 동작으로 되돌아간다.
        self.enhanced_enable = bool(self.config.get('enhanced_enable', True))
        self.costs = TradingCosts(
            commission_rate=float(self.config.get('commission_rate', 0.00015)),
            sell_tax_rate=float(self.config.get('sell_tax_rate', 0.0020)),
            slippage_rate=float(self.config.get('slippage_rate', 0.0010)),
        )
        time_stop_minutes = int(self.config.get('time_stop_minutes', 180))
        self.exit_policy = ExitPolicy(
            costs=self.costs,
            take_profit=self.take_profit,
            stop_loss=self.stop_loss,
            atr_stop_mult=float(self.config.get('atr_stop_mult', 0.45)),
            min_stop_pct=float(self.config.get('min_stop_loss', 0.008)),
            max_stop_pct=float(self.config.get('max_stop_loss', 0.03)),
            risk_reward_ratio=float(self.config.get('risk_reward_ratio', 1.5)),
            min_net_margin=float(self.config.get('min_net_margin', 0.005)),
            trail_activation_pct=self.trailing_stop_activation,
            trail_stop_pct=self.trailing_stop_pct,
            trail_activation_atr_mult=float(self.config.get('trail_activation_atr_mult', 0.5)),
            trail_atr_mult=float(self.config.get('trail_atr_mult', 0.25)),
            breakeven_after_r=float(self.config.get('breakeven_after_r', 1.0)),
            time_stop_seconds=(time_stop_minutes * 60) if time_stop_minutes > 0 else 0,
            timeout_profit_threshold=self.timeout_profit_threshold,
        )
        self.risk_guard = RiskGuard(
            max_consecutive_losses=int(self.config.get('max_consecutive_losses', 2)),
            daily_loss_limit_pct=float(self.config.get('daily_loss_limit', 0.03)),
            max_trades_per_day=int(self.config.get('max_trades_per_day', 3)),
            loss_cooldown_minutes=int(self.config.get('loss_cooldown_minutes', 60)),
            stop_loss_cooldown_minutes=int(self.config.get('stop_loss_cooldown_minutes', 1440)),
            volatility_target_atr=float(self.config.get('volatility_target_atr', 0.03)),
            volatility_scale_floor=float(self.config.get('volatility_scale_floor', 0.35)),
        )
        self.entry_filter = EnhancedEntryFilter(
            min_vwap_extension=self.config.get('min_vwap_extension', 0.008),
            max_vwap_extension=self.config.get('max_vwap_extension', 0.025),
            min_volume_surge=self.config.get('min_volume_surge', 0.8),
            max_volume_surge=self.config.get('max_volume_surge', 1.5),
            max_day_return=self.config.get('max_day_return', 0.05),
            min_bar_close_position=self.config.get('min_bar_close_position', 0.8),
            stock_trend_ma_window=int(self.config.get('stock_trend_ma_window', 20) or 0),
            max_open_extension_atr=self.config.get('max_open_extension_atr'),
        )
        self.regime_neutral_scale = float(self.config.get('regime_neutral_scale', 0.5))
        # 종목별 당일 시세 테이프(5분봉 조립·VWAP·거래량 급증비)와 일봉 컨텍스트 캐시
        self.tape = {}
        self._daily_context_cache = {}
        self._regime_exposure_scale = 1.0

        # ─── 시장 하락장(bear market) 필터 ────────────────────────────────────
        # 코스피/코스닥 등 시장 대표 지수가 하락 추세일 때는 개별 종목 모멘텀 신호가
        # 뜨더라도 신규 매수를 시도하지 않는다. (보유 포지션 청산은 항상 정상 동작)
        regime_cfg = config.get('trading', {}).get('market_regime', {})
        self.market_regime_enable = regime_cfg.get('enable', True)
        if self.market_regime_enable:
            self.market_regime = MarketRegimeFilter(
                indices=regime_cfg.get('indices') or ['^KS11', '^KQ11', '^GSPC', '^IXIC'],
                ma_window=int(regime_cfg.get('ma_window', 20)),
                crash_threshold=float(regime_cfg.get('crash_threshold', 0.015)),
                cache_ttl=int(regime_cfg.get('cache_ttl', 300)),
                aggregation=regime_cfg.get('aggregation', 'any'),
                country_policy=regime_cfg.get('country_policy', 'any'),
                entry_mode=regime_cfg.get('entry_mode', 'bull_only'),
            )
        else:
            self.market_regime = None
        # 하락장으로 인한 매수 중단 상태 로그 스팸 방지용 플래그
        self._bear_market_logged = False

        # ─── 재시작 안전장치 ──────────────────────────────────────────────────
        # 리스크 가드·당일 거래 종목을 파일에 저장해 재시작 후에도 이어간다.
        self._risk_state_path = default_state_path(bool(getattr(broker, 'is_virtual', True)))
        # 전송 결과를 알 수 없는(타임아웃 등) 매수 주문: code -> {qty, price, time}
        self._unknown_orders = {}
        # 메인 루프 생존 신호(멈춤 감지용)
        self.heartbeat = Heartbeat()
        # 주간 분석 리포트: 매주 월요일 08:00 KST 이후 지난주 리포트를 저장·Slack 전송(분석만)
        self.notifier = None  # main.py가 SlackNotifier를 넣어 준다
        self._weekly_check_at = 0.0

    def _maybe_weekly_report(self):
        """10분마다 한 번 확인한다. 실패해도 매매에는 영향이 없다."""
        now_t = time.time()
        if now_t - self._weekly_check_at < 600 or not self.db:
            return
        self._weekly_check_at = now_t
        maybe_generate_weekly_report(getattr(self.db, 'db_path', ''), "data/reports", self.notifier)

    # ── 재시작 안전장치: 리스크 상태 저장·복원 ───────────────────────────────
    def _save_risk_state(self):
        save_risk_state(self._risk_state_path, self.current_date, self.risk_guard,
                        self.traded_today, self._unknown_orders)

    def _restore_risk_state(self):
        """재시작 시 오늘(KST) 저장된 리스크 상태와 당일 거래 종목을 복원한다."""
        today = datetime.now(timezone(timedelta(hours=9))).strftime("%Y-%m-%d")
        restored, traded, unknown = load_risk_state(
            self._risk_state_path, today, self.risk_guard)
        self.current_date = today
        if restored:
            self.traded_today |= traded
            self._unknown_orders = unknown
            self.traded_today |= set(unknown)
            state = self.risk_guard.state()
            logging.warning(
                f"♻️ [리스크 상태 복원] 오늘 상태를 이어갑니다: 정지={state['halted']} "
                f"({state['halt_reason'] or '-'}), 연속손실={state['consecutive_losses']}, "
                f"당일손익={state['daily_pnl']:+,.0f}원, 청산 {state['trades_today']}회, "
                f"당일 거래 종목={sorted(self.traded_today) or '없음'}")
        else:
            self.risk_guard.start_day(today)
        self._save_risk_state()

    def get_real_cash_balance(self):
        """실제 계좌 예수금(현금) 조회 (30초 캐시 적용, 오류 시 기존 캐시 재사용 혹은 초기자본 반환)"""
        now = time.time()
        if self._cash_balance_cache['value'] is not None and now - self._cash_balance_cache['time'] < 30:
            return self._cash_balance_cache['value']
        try:
            # fetch_balance()는 output2에 계좌 종합 정보(예수금 포함)를 담아 반환
            res = self.broker.api.fetch_balance()
            if isinstance(res, dict) and res.get('rt_cd') == '0':
                output2 = res.get('output2', [])
                if output2 and len(output2) > 0:
                    cash = int(output2[0].get('dnca_tot_amt', 0))  # 예수금 총액
                    total_assets = int(output2[0].get('tot_evlu_amt', cash))
                    if cash > 0:
                        self._cash_balance_cache = {'value': cash, 'time': now}
                        logging.info(f"💳 [예수금 조회] 실제 계좌 예수금: {cash:,}원")
                        self.save_balance_to_file(cash, total_assets)
                        return cash
            
            # API 응답 오류 또는 빈 응답인 경우 경고 출력 후 캐시값 재사용 시도
            msg = res.get('msg1', '데이터가 비어 있습니다') if isinstance(res, dict) else '응답 오류'
            # 실패하더라도 다음 종목 루프에서 연쇄 호출되는 것을 방지하기 위해 캐시 시간만 갱신
            self._cash_balance_cache['time'] = now
            if self._cash_balance_cache['value'] is not None:
                logging.warning(f"⚠️ 계좌 예수금 조회 실패 ({msg}). 기존 캐시값({self._cash_balance_cache['value']:,}원)을 유지합니다.")
                return self._cash_balance_cache['value']
        except Exception as e:
            # 실패하더라도 다음 종목 루프에서 연쇄 호출되는 것을 방지하기 위해 캐시 시간만 갱신
            self._cash_balance_cache['time'] = now
            if self._cash_balance_cache['value'] is not None:
                logging.warning(f"⚠️ 계좌 예수금 조회 에러: {e}. 기존 캐시값({self._cash_balance_cache['value']:,}원)을 유지합니다.")
                return self._cash_balance_cache['value']
            logging.warning(f"⚠️ 계좌 예수금 조회 실패: {e}. 초기자본({self.initial_capital:,}원)으로 대체합니다.")
        
        # 폴백: initial_capital 사용
        return self.initial_capital

    def _build_positions_snapshot(self):
        """대시보드 표시용 보유 포지션 스냅샷을 만든다.

        실제 매매 상태(self.positions)는 건드리지 않는다. 봇이 아직 ATR 기반
        청산 계획을 계산하지 않은 포지션(주말/장외 잔고 동기화 직후)은 표시용으로만
        기본 손절·목표가를 계산해 함께 보여 준다.
        """
        snapshot = []
        meta_map = self._holdings_meta if isinstance(getattr(self, '_holdings_meta', None), dict) else {}
        for code, pos in (self.positions or {}).items():
            try:
                avg = float(pos.get('buy_price', 0) or 0)
                qty = int(pos.get('qty', 0) or 0)
                meta = meta_map.get(code, {}) or {}
                cur = meta.get('current_price')
                if cur is None:
                    cur = pos.get('current_price')
                eval_pnl = meta.get('eval_pnl')
                if eval_pnl is None and cur is not None:
                    eval_pnl = (cur - avg) * qty
                eval_amount = meta.get('eval_amount')
                if eval_amount is None:
                    eval_amount = (cur if cur is not None else avg) * qty

                target = pos.get('target_price')
                stop = pos.get('stop_price')
                plan_granularity = 'bot' if (target is not None or stop is not None) else 'default'
                if target is None or stop is None:
                    try:
                        plan = self.exit_policy.plan_entry(avg, None)
                        if target is None:
                            target = plan.get('target_price')
                        if stop is None:
                            stop = plan.get('stop_price')
                    except Exception:
                        pass

                snapshot.append({
                    'code': code,
                    'name': meta.get('name') or pos.get('name') or '',
                    'qty': qty,
                    'avg_price': int(round(avg)),
                    'current_price': int(round(cur)) if cur is not None else None,
                    'eval_pnl': int(round(eval_pnl)) if eval_pnl is not None else 0,
                    'eval_amount': int(round(eval_amount)) if eval_amount is not None else 0,
                    'target_price': int(round(target)) if target is not None else None,
                    'stop_price': int(round(stop)) if stop is not None else None,
                    'trail_stop': int(round(pos['trail_stop'])) if pos.get('trail_stop') is not None else None,
                    'plan_granularity': plan_granularity,
                })
            except Exception as e:  # 표시용 스냅샷 실패가 잔고 저장 전체를 막지 않게 한다
                logging.debug(f"[{code}] 포지션 스냅샷 생성 실패: {e}")
        return snapshot

    def save_balance_to_file(self, cash, total_assets, positions=None):
        """계좌 잔고·총자산·보유 포지션을 로컬 파일 캐시(data/balance_cache.json)에 저장 (대시보드와 공유)"""
        try:
            import json
            import os
            os.makedirs("data", exist_ok=True)
            if positions is None:
                positions = self._build_positions_snapshot()
            data = {
                "cash": cash,
                "total_assets": total_assets,
                "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "positions": positions,
            }
            with open("data/balance_cache.json", "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=4)
        except Exception as e:
            logging.warning(f"⚠️ balance_cache.json 저장 실패: {e}")

    # ─── 스마트 모멘텀 진입 신호 ──────────────────────────────────────────────
    def _record_price(self, code: str, price: float) -> None:
        """[신선한 시세일 때만 호출] 종목 가격 이력에 한 틱 기록.

        ⚠️ 핵심 수정: 과거에는 매 루프마다 '캐시된 동일 가격'을 모멘텀 이력에
        반복 누적하여 연속값이 같아져 상승 추세가 사실상 영원히 확정되지
        않았다. 이제 가격이 실제로 새로 조회된 경우(캐시 미스)에만 기록한다.
        """
        if code not in self.price_history:
            self.price_history[code] = self._deque(maxlen=self.momentum_ticks + 1)
        self.price_history[code].append(price)

    def _check_momentum(self, code: str) -> bool:
        """최근 momentum_ticks 개의 신선한 시세가 모두 직전보다 높고,
        전체 상승률이 momentum_min_pct 이상이면 True.
        """
        history = self.price_history.get(code)
        if not history or len(history) < self.momentum_ticks + 1:
            return False
        prices = list(history)[-(self.momentum_ticks + 1):]
        for i in range(1, len(prices)):
            if prices[i] <= prices[i - 1]:
                return False
        
        # 전체 상승률이 최소 임계값(momentum_min_pct)을 넘었는지 확인하여 미세한 호가 노이즈 필터링
        if (prices[-1] - prices[0]) / prices[0] < self.momentum_min_pct:
            return False
            
        return True

    def _update_and_check_momentum(self, code: str, current_price: float) -> bool:
        """(하위 호환 유지용) 기록 후 즉시 모멘텀을 확인한다.

        ⚠️ run()에서는 캐시 중복 누적을 막기 위해 _record_price(신선한 시세 한정)
        와 _check_momentum을 분리 호출한다. 이 메서드는 직접 호출하지 않는다.
        """
        self._record_price(code, current_price)
        return self._check_momentum(code)

    # ─── 고도화: 일봉 컨텍스트·시세 테이프·진입 품질 필터 ──────────────────────
    def _get_daily_context(self, code: str, today) -> dict:
        """종목 일봉 컨텍스트(일봉 ATR14%, 20일선)를 하루 1회 조회해 캐시한다.

        broker.get_daily_bars(code)가 없거나 실패하면 ATR/MA20은 None으로 두고
        호출부가 안전하게 폴백한다(일봉 조회 실패가 매매 자체를 막지는 않는다).
        """
        key = (code, str(today))
        if key in self._daily_context_cache:
            return self._daily_context_cache[key]
        ctx = {"atr_pct": None, "ma20": None}
        bars = None
        getter = getattr(self.broker, 'get_daily_bars', None)
        if callable(getter):
            try:
                bars = getter(code, days=40)
            except Exception as e:
                logging.warning(f"⚠️ [{code}] 일봉 조회 실패: {e}")
        if bars:
            today_str = str(today).replace('-', '')
            hist = []
            for b in bars:
                d = str(b.get('date', '')).replace('-', '')
                if d and d >= today_str:
                    continue  # 당일 미완성 봉은 제외(미래 정보 사용 방지)
                hist.append(b)
            hist = hist[-40:]
            if len(hist) >= 5:
                try:
                    highs = [float(b['high']) for b in hist]
                    lows = [float(b['low']) for b in hist]
                    closes = [float(b['close']) for b in hist]
                    ctx["atr_pct"] = daily_atr_pct(highs, lows, closes, period=14)
                    ctx["ma20"] = sma(closes, 20)
                except (KeyError, TypeError, ValueError):
                    pass
        self._daily_context_cache[key] = ctx
        return ctx

    def _fallback_atr_pct(self, quote) -> float:
        """일봉을 못 구했을 때 당일 고저·전일 종가로 추정하는 ATR% 대용값."""
        if not quote:
            return None
        try:
            price = float(quote.get('price') or 0)
            high = float(quote.get('high') or 0)
            low = float(quote.get('low') or 0)
            change_pct = float(quote.get('change_pct') or 0.0)
            if price <= 0:
                return None
            prev_close = price / (1 + change_pct / 100.0) if change_pct != -100 else price
            if high > 0 and low > 0:
                tr = max(high - low, abs(high - prev_close), abs(low - prev_close))
            else:
                tr = 0
            if tr <= 0 or prev_close <= 0:
                return None
            return tr / prev_close
        except (TypeError, ValueError):
            return None

    def _update_tape(self, code: str, quote: dict, now_dt):
        """신선한 시세 샘플을 종목별 IntradayTape에 반영한다."""
        tape = self.tape.get(code)
        if tape is None:
            tape = IntradayTape()
            self.tape[code] = tape
        tape.update(quote.get('price'), quote.get('volume'), now_dt,
                    trade_value=quote.get('trade_value'))
        return tape

    def _build_entry_snapshot(self, code: str, quote: dict, now_dt, ctx: dict) -> dict:
        """진입 품질 필터가 볼 스냅샷(가격·VWAP 괴리·거래량 급증비·종가 위치·추세 등)."""
        tape = self.tape.get(code)
        price = float(quote.get('price') or 0)
        vwap = tape.session_vwap(quote) if tape else None
        surge = tape.volume_surge_ratio(now_dt) if tape else None
        bar_pos = tape.last_bar_close_position(now_dt) if tape else None
        change_pct = float(quote.get('change_pct') or 0.0)
        prev_close = (price / (1 + change_pct / 100.0)) if (price > 0 and change_pct != -100) else None
        atr_pct = (ctx or {}).get('atr_pct') or self._fallback_atr_pct(quote)
        return {
            "price": price,
            "open": float(quote.get('open') or price),
            "high": float(quote.get('high') or price),
            "low": float(quote.get('low') or price),
            "prev_close": prev_close,
            "vwap": vwap,
            "volume_surge": surge,
            "bar_close_position": bar_pos,
            "ma20": (ctx or {}).get('ma20'),
            "atr_pct": atr_pct,
            "max_breakout_threshold": self.max_breakout_threshold,
        }

    def _compute_regime_exposure_scale(self, detail: dict) -> float:
        """국면 상세에서 동적 비중 배율을 계산: BULL=1.0, NEUTRAL=설정값, BEAR=0."""
        if not detail:
            return 1.0
        states = [v.get("state") for v in detail.values()
                  if isinstance(v, dict) and v.get("state")]
        if not states:
            return 1.0
        if any(s == "BEAR" for s in states):
            return 0.0
        if all(s == "BULL" for s in states):
            return 1.0
        return max(0.0, min(1.0, self.regime_neutral_scale))

    def apply_risk_scaling(self, qty: int, vol_scale: float = 1.0, regime_scale: float = 1.0) -> int:
        """기본 주문 수량에 변동성 역가중·국면 비중을 곱한다.

        - 국면 비중이 0(BEAR)이면 진입 금지(0주)
        - 정수 주 단위 반올림으로 0주가 되면 최소 1주는 유지(소액 계좌 보호)
        """
        if qty <= 0:
            return 0
        if regime_scale <= 0:
            return 0
        scale = max(0.0, min(1.0, vol_scale)) * max(0.0, min(1.0, regime_scale))
        if scale <= 0:
            return 0
        return max(1, int(qty * scale))

    def _estimate_account_equity(self):
        cash = self._cash_balance_cache.get('value')
        if cash is None:
            return None
        positions_cost = sum(p.get('qty', 0) * p.get('buy_price', 0) for p in self.positions.values())
        return cash + positions_cost

    def sync_positions_with_account(self):
        """실제 증권 계좌의 잔고(보유 종목)와 메모리 포지션(self.positions) 동기화 (고스트 포지션 방지)"""
        try:
            res = self.broker.api.fetch_balance()
            if isinstance(res, dict) and res.get('rt_cd') == '0':
                output1 = res.get('output1', [])
                actual_holdings = {}
                for item in output1:
                    code = item.get('pdno')  # 종목코드
                    qty = int(item.get('hldg_qty', 0))
                    buy_price = int(float(item.get('pchs_avg_pric', 0)))
                    if code and qty > 0:
                        actual_holdings[code] = {
                            'qty': qty,
                            'buy_price': buy_price,
                            'buy_time': time.time(),  # 실제 매수 시점은 알 수 없으므로 현재 시간으로 설정
                            'is_margin': False  # 실제 계좌 잔고 동기화 시에는 기본값 현금(False)으로 간주
                        }
                
                # 대시보드 표시용 메타(종목명·현재가·평가손익)를 KIS 응답에서 함께 보관
                parsed = parse_kis_balance_response(res)
                if parsed and parsed.get('positions') is not None:
                    self._holdings_meta = {
                        p['code']: p for p in parsed['positions'] if p.get('code')
                    }

                # 대시보드 및 봇 내부 캐시 동기화를 위해 예수금 정보도 함께 저장
                output2 = res.get('output2', [])
                if output2 and len(output2) > 0:
                    cash = int(output2[0].get('dnca_tot_amt', 0))
                    total_assets = int(output2[0].get('tot_evlu_amt', cash))
                    if cash > 0:
                        self._cash_balance_cache = {'value': cash, 'time': time.time()}
                        self.save_balance_to_file(cash, total_assets)

                # 메모리의 포지션을 실제 계좌 잔고와 비교하여 동기화
                # 1. 실제 계좌에는 없는데 메모리에 있는 종목 (고스트 포지션) 제거
                for code in list(self.positions.keys()):
                    if code not in actual_holdings:
                        logging.warning(f"⚠️ [잔고 동기화] 실제 계좌에 없는 고스트 포지션 제거: {code}")
                        del self.positions[code]
                
                # 2. 실제 계좌에 있는 종목을 메모리에 등록/업데이트
                for code, holding in actual_holdings.items():
                    if code not in self.positions:
                        logging.info(f"📥 [잔고 동기화] 실제 보유 종목 포지션 등록: {code} ({holding['qty']}주, 평단가: {holding['buy_price']}원)")
                        self.positions[code] = holding
                    else:
                        # 수량이나 평단가가 다를 경우 업데이트
                        if self.positions[code]['qty'] != holding['qty'] or abs(self.positions[code]['buy_price'] - holding['buy_price']) > 5:
                            logging.info(f"🔄 [잔고 동기화] 포지션 정보 업데이트: {code} ({self.positions[code]['qty']}주 -> {holding['qty']}주, {self.positions[code]['buy_price']}원 -> {holding['buy_price']}원)")
                            self.positions[code]['qty'] = holding['qty']
                            self.positions[code]['buy_price'] = holding['buy_price']
                            # 기존 포지션에 is_margin이 정의되지 않은 경우 유지
                            if 'is_margin' not in self.positions[code]:
                                self.positions[code]['is_margin'] = False
                
                logging.info(f"✅ [잔고 동기화] 계좌 실잔고 동기화 완료 (현재 보유: {len(self.positions)}종목)")
            else:
                # rt_cd가 '0'이 아닌 경우(네트워크 타임아웃, 토큰 만료 등) 조용히 넘어가면
                # 메모리 포지션이 빈 채로 운영되어 실제 보유 종목을 관리하지 못한다.
                # 로그가 전혀 남지 않아 원인 추적이 불가능했으므로 반드시 사유를 기록한다.
                if isinstance(res, dict):
                    detail = res.get('msg1') or f"rt_cd={res.get('rt_cd')}"
                else:
                    detail = f"비정상 응답 형식({type(res).__name__})"
                logging.error(
                    f"❌ [잔고 동기화] 계좌 잔고 조회 실패로 동기화를 건너뜁니다 "
                    f"(현재 메모리 포지션 {len(self.positions)}종목 유지): {detail}")
        except Exception as e:
            logging.error(f"❌ [잔고 동기화] 계좌 잔고 동기화 중 오류 발생: {e}")

    def check_signal(self, code, df):
        """BaseStrategy의 추상 메서드 구현. 해당 전략은 run()에서 자체 로직을 사용하므로 여기서는 사용하지 않음."""
        return False
        
    def smart_order_routing(self, code, target_qty, order_type="BUY", current_price=0, orderbook=None):
        """시장가(Taker) 대신 최적의 호가에 지정가(Maker)로 깔아 수수료 및 슬리피지 방어"""
        # [강건성 개선] 초단기 스캘핑 전략에서는 체결 신속성과 고스트 포지션 방지를 위해 항상 시장가 주문("01" / "02")을 전송합니다.
        # 지정가 주문은 미체결 상태에서 로컬 포지션만 먼저 등록되는 결함을 유발하므로 사용하지 않습니다.
        broker_order_type = "01" if order_type == "BUY" else "02"
        return self.broker.send_order(code, target_qty, order_type=broker_order_type, price=0)

    def scan_event_driven_news(self, current_news_feed):
        """DART 공시 및 뉴스 속보를 스크래핑하여 즉각 반응 (임상성공, 무상증자 등)"""
        if not hasattr(self, 'seen_news'):
            self.seen_news = set()
            
        keywords = ["무상증자", "임상 성공", "경영권 분쟁", "공급계약", "상한가"]
        for news in current_news_feed:
            if any(keyword in news['title'] for keyword in keywords):
                news_id = f"{news['code']}_{news['title']}"
                if news_id not in self.seen_news:
                    logging.info(f"🔥 [초강력 재료 포착] {news['code']} - {news['title']} (0.1초 내 진입 시도)")
                    self.seen_news.add(news_id)
                    return news['code']
        return None

    def analyze_micro_scalping_orderbook(self, code, orderbook_data):
        """호가창의 매도벽이 순식간에 허물어지는 스푸핑/체결강도 폭발 시점 감지"""
        if orderbook_data['trade_intensity'] > 200.0 and orderbook_data['ask_remains'] > orderbook_data['bid_remains'] * 3:
            return True
        return False

    def decide_limit_up_overnight(self, code, current_price, limit_up_price, orderbook_data):
        """상한가(+29.5% 이상)에 진입하고 상한가 매수잔량이 견고한 경우 오버나잇 (당일 매도 예외)"""
        if not self.config.get('limit_up_overnight', False):
            return False
        if self.force_daily_liquidation:
            # 단타 전략에서는 상한가 굳히기라도 오버나잇을 허용하지 않는다.
            return False
            
        is_near_limit_up = current_price >= limit_up_price * 0.995
        is_strong_bid_wall = orderbook_data['limit_bid_remains'] > orderbook_data['total_volume'] * 0.1
        
        if is_near_limit_up and is_strong_bid_wall:
            logging.info(f"🔒 [점상 오버나잇 모드] {code} 상한가 굳히기 포착. 당일 매도를 취소하고 명일 시초가까지 홀딩합니다.")
            return True
        return False

    def calculate_target_qty(self, current_price, real_cash, open_positions_cost):
        """매수 목표 수량을 산출한다. (목표 수량, 산출 예산, 가용 원금) 반환.

        자금 한도는 세 겹으로 적용된다.
          1) max_trading_limit — 이미 투자된 원금을 뺀 잔여 한도
          2) 실제 예수금(real_cash) — 한도가 남아도 현금이 없으면 못 산다
          3) 증거금 안전 마진 — KIS 실전 시장가 주문은 상한가(+30%) 기준으로
             증거금을 심사하므로 1.35배 여유를 두어 "주문가능금액 초과"를 예방한다
        """
        total_assets = real_cash + open_positions_cost

        # 최대 허용 한도에서 이미 투자된 금액을 뺀 가용 한도
        limit_based_available = (
            max(0.0, self.max_trading_limit - open_positions_cost)
            if self.max_trading_limit else real_cash
        )

        # 실제 가용 원금은 실제 예수금과 한도 중 작은 값
        available_capital = min(real_cash, limit_based_available)

        # 켈리 공식 및 미수 레버리지 자금 할당 (총 자산을 기준으로 베팅 비율 산출)
        use_margin = self.config.get('use_margin_leverage', True)
        budget = self.leverage_manager.get_optimal_budget(
            current_account_balance=total_assets,
            use_margin=use_margin,
        )

        # 실제 가용 원금(레버리지 고려)을 초과할 수 없도록 한도 적용
        max_allowed_budget = available_capital
        if use_margin and self.leverage_manager.calculate_kelly_fraction() > 0.3:
            max_allowed_budget = available_capital * self.leverage_manager.max_margin_rate

        budget = min(budget, max_allowed_budget)

        # 목표 수량 계산
        target_qty = int(budget / current_price) if current_price > 0 else 0

        # 켈리 베팅 비율이 과도하게 낮아져 발생하는 켈리 마비(Kelly Paralysis) 방지:
        # 1주를 살 수 있는 자금이 된다면 최소 1주 매수를 보장한다.
        # 단, available_capital을 넘어서면 안 된다. 이 조건이 없으면 한도를 모두
        # 소진한 뒤에도 예수금만 보고 1주씩 계속 매수하여 max_trading_limit이
        # 무력화된다. (실제로 한도 10,000원 상태에서 29,650원 종목을 보유 중이었다)
        if (target_qty == 0
                and real_cash >= current_price * 1.35
                and available_capital >= current_price):
            target_qty = 1

        # [결함 해결] 증거금 심사를 고려한 엄격한 자금 상한(Cap)
        max_possible_qty = int(real_cash / (current_price * 1.35)) if current_price > 0 else 0
        if target_qty > max_possible_qty:
            target_qty = max_possible_qty

        return target_qty, budget, available_capital

    def decide_close_liquidation(self, pos, current_price):
        """장 마감 시 해당 포지션을 청산할지 판단. (청산 여부, 사유) 반환.

        우선순위
          1) 미수 포지션 — 익일 동결을 피하기 위해 손익과 무관하게 무조건 당일 청산
          2) 단타 모드(force_daily_liquidation) — 현금 포지션도 손익과 무관하게 전량 청산
          3) 그 외(구버전 동작) — 왕복 비용 차감 후에도 순수익일 때만 익절 청산하고
             손실 포지션은 익일로 오버나잇
        """
        # 평단가/수량 정보가 없는 비정상 포지션은 안전하게 청산 대상으로 본다.
        is_margin = pos.get('is_margin', True)  # 기본값 미수(True)로 두어 강제 청산을 유도
        if is_margin:
            return True, "장 마감 미수 강제 청산"

        if self.force_daily_liquidation:
            # 오버나잇 갭하락 리스크를 제거하는 대신 손실을 당일 확정한다.
            return True, "장 마감 단타 전량 청산"

        if current_price >= pos['buy_price'] * (1 + self.round_trip_cost):
            return True, "장 마감 현금 익절 청산"

        return False, "현금 포지션 손실 상태이므로 오버나잇 허용"

    def monitor_position(self, code):
        """보유 포지션 실시간 익절/트레일링스탑 감시 (실시간 현재가 조회)

        [트레일링 스탑 전략]
        - 고점 갱신 시 trailing_high[code]를 끌어올림
        - 현재가가 고점 대비 trailing_stop_pct 이상 하락하면 청산
          → 수익이 쌓일수록 손절선이 올라가 수익을 보호
        - 익절(take_profit_price)에 도달하면 전량 즉시 익절
        """
        if code not in self.positions:
            return

        pos = self.positions[code]
        buy_price = pos['buy_price']
        qty = pos['qty']

        # 실시간 현재가 조회 (오류 시 이전 상태 보존 및 다음 기회로 미룸)
        try:
            current_price = self.broker.get_price(code)
            if not current_price or current_price <= 0:
                raise ValueError("현재가 조회 실패 또는 0원 이하")
            current_price = int(current_price)
        except Exception as e:
            logging.warning(f"⚠️ [{code}] 포지션 실시간 가격 조회 실패: {e}")
            return

        # ─── 고도화 경로: ATR 동적 손절·비용 인식 익절·트레일링·시간 손절 ───
        if self.enhanced_enable:
            self._monitor_position_enhanced(code, pos, current_price)
            return

        profit = (current_price - buy_price) * qty

        # ── 1. 익절 조건: 목표가 도달 시 즉시 청산 ──────────────────────────
        take_profit_price = int(buy_price * (1 + self.take_profit))
        if current_price >= take_profit_price:
            self.sell_position(code, current_price, profit, reason=f"익절 +{self.take_profit*100:.1f}% 달성")
            return

        # ── 2. 손절 조건: 손절가 도달 시 즉시 청산 ──────────────────────────
        stop_loss_price = int(buy_price * (1 - self.stop_loss))
        if current_price <= stop_loss_price:
            self.sell_position(code, current_price, profit, reason=f"손절 -{self.stop_loss*100:.1f}% 도달")
            return

        # ── 3. 트레일링 스탑: 고점 추적 후 되돌림 시 청산 ──────────────────
        # 진입 이후 최고가를 갱신하며 스탑 기준가를 자동으로 끌어올림
        if code not in self.trailing_high:
            self.trailing_high[code] = buy_price
        if current_price > self.trailing_high[code]:
            self.trailing_high[code] = current_price
            logging.info(f"📈 [{code}] 고점 갱신: {current_price:,}원 "
                         f"(스탑 기준가 → {int(current_price * (1 - self.trailing_stop_pct)):,}원)")

        # 트레일링 스탑은 고점이 '진입가 + 활성화 임계값' 이상 도달했을 때만 작동합니다.
        activation_price = buy_price * (1 + self.trailing_stop_activation)
        if self.trailing_high[code] >= activation_price:
            trailing_stop_price = int(self.trailing_high[code] * (1 - self.trailing_stop_pct))
            # 안전 가드: 트레일링 스탑 매도가격이 왕복 거래비용을 커버하는 손익분기점 이상인 경우에만 스탑 작동
            # (비용 차감 후 순손실이 되는 가격에서의 트레일링 청산을 방지)
            if current_price <= trailing_stop_price and trailing_stop_price >= buy_price * (1 + self.round_trip_cost):
                peak_gain_pct = (self.trailing_high[code] - buy_price) / buy_price * 100
                self.sell_position(
                    code, current_price, profit,
                    reason=f"트레일링 스탑 (고점 {self.trailing_high[code]:,}원에서 {self.trailing_stop_pct*100:.1f}% 하락, 최고 상승률 {peak_gain_pct:+.2f}%)"
                )
                return

        # ── 4. 시간 초과 청산 ────────────────────────────────────────────────
        if time.time() - pos['buy_time'] > self.holding_timeout:
            # 안전장치: 평단가 + 수수료/세금과 적정 마진을 고려한 수익(timeout_profit_threshold 이상) 구간일 때만 청산 진행
            # 만약 목표 수익률 미만 또는 손실 중이라면 손절선에 닿지 않는 한 청산을 보류하고 계속 들고 감
            target_limit_price = buy_price * (1 + self.timeout_profit_threshold)
            if current_price >= target_limit_price:
                self.sell_position(code, current_price, profit,
                                   reason=f"시간 경과 익절 청산 ({self.holding_timeout}초, 목표 수익률 {self.timeout_profit_threshold*100:.1f}% 충족)")
            else:
                if not pos.get('timeout_extended_logged', False):
                    logging.info(f"⏳ [{code}] 매수 후 {self.holding_timeout}초 경과하였으나 목표 수익률({self.timeout_profit_threshold*100:.1f}%) 미만(현재가 {current_price:,}원, 목표가 {int(target_limit_price):,}원)이므로 손절선 도달 전까지 보유를 연장합니다.")
                    pos['timeout_extended_logged'] = True

    def _monitor_position_enhanced(self, code, pos, current_price):
        """고도화 청산 정책으로 보유 포지션을 감시한다."""
        if 'stop_price' not in pos or 'target_price' not in pos or 'breakeven_price' not in pos:
            # DB/계좌 동기화로 복구된 포지션: 일봉 ATR(없으면 당일 폭)으로 청산 상태를 보완
            atr_pct = pos.get('atr_pct')
            if not atr_pct:
                quote = self.price_cache.get(code) if hasattr(self, 'price_cache') else None
                atr_pct = self._fallback_atr_pct(quote)
            self.exit_policy.ensure_state(pos, atr_pct)

        now_ts = time.time()
        should_exit, exit_code, reason = self.exit_policy.evaluate_price(pos, current_price, now_ts)
        if should_exit:
            profit = (current_price - pos['buy_price']) * pos['qty']
            self.sell_position(code, current_price, profit, reason=reason, exit_code=exit_code)
            return
        # 청산 조건이 없으면 고점을 갱신해 본전/트레일링 스탑을 끌어올린다
        prev_high = pos.get('trail_high', pos['buy_price'])
        self.exit_policy.update_trailing(pos, current_price)
        if pos.get('trail_high', prev_high) > prev_high:
            logging.info(
                f"📈 [{code}] 고점 갱신: {pos['trail_high']:,}원 "
                f"(트레일링 활성={pos.get('trail_active')}, 기준가={pos.get('trail_stop')})")

    def sell_position(self, code, current_price=50000, profit=0, reason="", exit_code=None):
        if code not in self.positions:
            return
            
        pos = self.positions[code]
        qty = pos['qty']

        # 고도화 모드에서는 비용(수수료·거래세·슬리피지)을 차감한 순손익으로
        # DB 기록·승률 집계·켈리 피드백을 한다(기존에는 총손익이라 비용 미반영).
        gross_profit = (current_price - pos['buy_price']) * qty
        if self.enhanced_enable:
            net_profit = self.costs.net_pnl(pos['buy_price'], current_price, qty)
        else:
            net_profit = profit
        
        logging.info(
            f"⚖️ [포지션 청산] {code} 매도 진행 ({reason}): 매도가 {current_price}원, "
            f"순손익 {net_profit:+,}원 (총손익 {gross_profit:+,}원)")
        # 실제 매도 주문 전송
        res = self.broker.send_sell_order(code, qty, current_price, order_type="01")
        
        # API 응답 확인: 실전/모의 API 응답 코드(rt_cd)가 '0'일 때만 DB 기록 및 포지션 제거
        if isinstance(res, dict) and res.get('rt_cd') == '0':
            # DB에 매도 기록
            if self.db:
                self.db.log_trade(code, "SELL", qty, current_price, profit=net_profit,
                                  reason=(exit_code or reason or "")[:60])
                
            # 레버리지 매니저 피드백 반영 (고도화 모드에서는 비용 차감 순손익 기준)
            profit_pct = net_profit / (pos['buy_price'] * qty) if (pos['buy_price'] * qty) else 0.0
            self.leverage_manager.update_trade_result(is_win=(net_profit > 0), profit_pct=profit_pct)

            # 리스크 가드 피드백(쿨다운·연속손실·일일손실 한도)
            if self.enhanced_enable:
                try:
                    self.risk_guard.record_trade(
                        code, net_profit, time.time(), exit_code or reason or "",
                        equity=self._estimate_account_equity())
                except Exception as e:
                    logging.warning(f"⚠️ [{code}] 리스크 가드 기록 실패: {e}")
            
            # 예수금 캐시 즉각 무효화 및 당일 매매 종목 추가
            self._cash_balance_cache = {'value': None, 'time': 0}
            self.traded_today.add(code)
            self._save_risk_state()

            # 트레일링 스탑 / 가격 이력 상태 정리
            self.trailing_high.pop(code, None)
            self.price_history.pop(code, None)
            self._holdings_meta.pop(code, None)

            # 포지션 삭제
            del self.positions[code]
            logging.info(f"✅ [{code}] 매도 청산 완료, 당일 재진입 제한(Traded Today) 및 DB 기록 성공!")
        else:
            msg = res.get('msg1', '알 수 없는 오류') if isinstance(res, dict) else '응답 없음'
            logging.error(f"❌ [{code}] 매도 청산 주문 실패 (API 오류): {msg}")
            
            # 계좌 잔고 불일치 등의 이유로 청산이 계속 실패하는 고스트 포지션은 목록에서 제거
            if isinstance(res, dict) and ('잔고' in msg or '수량' in msg or 'KIOK' in res.get('msg_cd', '')):
                logging.warning(f"⚠️ [{code}] 계좌 잔고 불일치 감지. 고스트 포지션을 강제로 목록에서 제거합니다.")
                del self.positions[code]

    def load_open_positions_from_db(self):
        """DB의 거래 이력을 바탕으로 미청산된 포지션을 로드하여 실시간 익절/손절 감시 대상에 등록"""
        if not self.db:
            return
            
        try:
            df = self.db.get_all_trades(limit=2000)  # 전체 로드 대신 최근 2000건만
            if df.empty:
                return

            holdings = {}
            df_sorted = df.copy()
            df_sorted['timestamp'] = pd.to_datetime(df_sorted['timestamp'])
            df_sorted = df_sorted.sort_values('timestamp')
            del df  # 원본 즉시 해제

            for _, row in df_sorted.iterrows():
                code = row['code']
                trade_type = row['type']
                qty = int(row['qty'])
                price = float(row['price'])
                timestamp_val = row['timestamp'].timestamp()

                if code not in holdings:
                    holdings[code] = {'qty': 0, 'total_cost': 0.0, 'buy_time': timestamp_val}

                if trade_type == 'BUY':
                    holdings[code]['qty'] += qty
                    holdings[code]['total_cost'] += qty * price
                    holdings[code]['buy_time'] = timestamp_val
                elif trade_type == 'SELL':
                    if holdings[code]['qty'] > 0:
                        avg_price = holdings[code]['total_cost'] / holdings[code]['qty']
                        holdings[code]['qty'] = max(0, holdings[code]['qty'] - qty)
                        holdings[code]['total_cost'] = holdings[code]['qty'] * avg_price

            del df_sorted  # 정렬 DataFrame 해제

            for code, h in holdings.items():
                if h['qty'] > 0:
                    buy_price = int(h['total_cost'] / h['qty'])
                    self.positions[code] = {
                        'qty': h['qty'],
                        'buy_price': buy_price,
                        'buy_time': h['buy_time'],
                        'is_margin': False  # DB에서 복구한 과거 포지션은 기본적으로 현금(오버나잇 가능)으로 간주
                    }
                    logging.info(f"📥 [포지션 복구] DB에서 미청산 포지션 복구 완료: {code} (수량: {h['qty']}주, 평단가: {buy_price}원)")
            gc.collect()
        except Exception as e:
            logging.error(f"Error loading open positions from DB: {e}")

    def run(self):
        logging.info("🚀 [Extreme Growth 1,000% 목표 모드] 엔진 가동. 미수 풀레버리지/스캘핑 시스템 시작.")
        # 0. 멈춤 감지 시작 + 재시작 전 리스크 상태 복원
        self.heartbeat.beat()
        Watchdog(self.heartbeat).start()
        self._restore_risk_state()
        # 1. DB로부터 미청산 포지션 동기화 및 복구
        self.load_open_positions_from_db()
        # 2. 실제 증권 계좌 잔고와 비교하여 동기화 (고스트 포지션 제거 및 누락 포지션 추가)
        self.sync_positions_with_account()
        self._last_sync_time = time.time()
        
        while True:
            self.heartbeat.beat()
            self._maybe_weekly_report()
            # KST 기준 현재 날짜 및 시간 정보를 확보하여 해외 서버에서도 동일 작동 보장
            kst = timezone(timedelta(hours=9))
            now_kst = datetime.now(kst)
            today_str = now_kst.strftime("%Y-%m-%d")
            current_time = now_kst.strftime("%H:%M:%S")

            # ── 한국 주식시장 영업일 및 거래 시간 검증 ───────────────────────
            # 대시보드와 같은 공용 판정 로직(요일·KRX 휴장일·08:50~15:35)을 사용한다.
            today_date = now_kst.date()
            market_status = get_market_status(now_kst)
            is_market_open = market_status['kr']['bot_active']

            if not is_market_open:
                # 장외 대기 중에는 같은 날 같은 사유(주말/공휴일/장외)로 로그를
                # 매분 반복하지 않는다. 상태가 바뀔 때만 한 번 기록한다.
                key = off_hours_key(market_status)
                if getattr(self, '_off_hours_log_key', None) != key:
                    reason = off_hours_reason(market_status)
                    logging.info(
                        f"📅 [장외 대기] 현재 시각 {now_kst.strftime('%Y-%m-%d %H:%M:%S')} KST는 "
                        f"{reason}입니다. 장외 대기 모드로 전환합니다. "
                        f"(같은 사유의 반복 로그는 생략합니다)")
                    self._off_hours_log_key = key
                time.sleep(60)
                continue
            self._off_hours_log_key = None

            # 0. 날짜가 변경되었을 때 일일 데이터 초기화 (다중 영업일 지원)
            if today_str != self.current_date:
                logging.info(f"📅 [날짜 변경] {self.current_date} -> {today_str}. 일일 상태값(시가, 당일 매매 이력)을 초기화합니다.")
                self.current_date = today_str
                self.daily_open_prices = {}
                self.traded_today = set()
                self.risk_guard.start_day(today_str)
                self._unknown_orders = {}
                self._save_risk_state()
                self._regime_exposure_scale = 1.0
                # 하루 전 일봉 컨텍스트 캐시는 날짜 키를 포함하므로 오래된 항목만 정리한다
                self._daily_context_cache = {
                    k: v for k, v in self._daily_context_cache.items() if k[1] == today_str}

            # 5분마다 실제 증권 계좌 잔고와 메모리 포지션 재동기화 (레이스 컨디션 및 체결 누락 보정)
            if time.time() - self._last_sync_time > 300:
                self.sync_positions_with_account()
                self._last_sync_time = time.time()

            is_after_market_close = current_time >= "15:15:00"
            
            # 1. 15:15 미수 동결 방지 강제 청산 체크
            if self.leverage_manager.enforce_margin_liquidation(current_time):
                if not getattr(self, 'liquidation_triggered', False):
                    logging.warning("⚠️ [리스크 관리] 장 마감 임박. 미체결 주문 취소 및 미수 포지션 강제 청산 진행")
                    self.liquidation_triggered = True
                    # 미체결 주문 취소 시도
                    try:
                        if hasattr(self.broker, 'cancel_all_orders'):
                            self.broker.cancel_all_orders()
                    except Exception as e:
                        logging.error(f"미체결 주문 취소 실패: {e}")
                    
                # 보유 포지션 중 청산 대상 선별
                if self.positions:
                    for code in list(self.positions.keys()):
                        try:
                            pos = self.positions[code]
                            is_margin = pos.get('is_margin', True) # 안전하게 기본값 미수(True)로 설정하여 강제 청산 유도
                            
                            cp = self.broker.get_price(code) if hasattr(self.broker, 'get_price') else None
                            current_price = int(cp) if cp and cp > 0 else pos['buy_price']
                            profit = (current_price - pos['buy_price']) * pos['qty']
                            
                            should_sell, reason = self.decide_close_liquidation(pos, current_price)
                            if should_sell:
                                logging.warning(f"⚠️ [{code}] 장 마감 청산 진행 ({reason}): 현재가 {current_price:,}원, 평단가 {pos['buy_price']:,}원, 손익 {profit:+,}원")
                                self.sell_position(code, current_price=current_price, profit=profit, reason=reason)
                            elif not pos.get('overnight_logged', False):
                                logging.info(f"💤 [{code}] {reason} — 강제 청산 스킵 (현재가: {current_price:,}원 < 평단가: {pos['buy_price']:,}원)")
                                pos['overnight_logged'] = True
                        except Exception as e:
                            logging.error(f"{code} 장 마감 청산 처리 실패: {e}")
            else:
                self.liquidation_triggered = False

            # 보유 포지션 실시간 익절/손절 감시
            # 한 종목 감시 중 발생한 예외가 메인 루프를 끝내면 봇 전체가 종료되어
            # 나머지 보유 포지션이 방치된다. (실제로 폐지된 hashkey API 때문에
            # 매도 경로에서 KeyError가 올라와 프로세스가 죽은 전례가 있다)
            # 종목 단위로 격리하여 한 종목의 실패가 다른 종목 감시를 막지 않게 한다.
            for code in list(self.positions.keys()):
                try:
                    self.monitor_position(code)
                except Exception as e:
                    logging.error(f"❌ [{code}] 포지션 감시 중 오류 (계속 진행): {e}")

            # ── 시장 하락장(bear market) 게이트 ──────────────────────────────
            # 시장 대표 지수가 하락 추세이면 신규 매수를 전면 중단한다.
            # (보유 포지션 청산은 위에서 이미 처리되므로 하락장에도 정상 동작한다.)
            if self.market_regime is not None:
                try:
                    is_bear, bear_reason, regime_detail = self.market_regime.evaluate_detail()
                    self._regime_exposure_scale = self._compute_regime_exposure_scale(regime_detail)
                except Exception as e:
                    logging.warning(f"⚠️ [MarketRegime] 하락장 판정 중 오류: {e}. 신규 매수를 계속 진행합니다.")
                    is_bear, bear_reason = False, ""
                    self._regime_exposure_scale = 1.0
                if is_bear:
                    self._regime_exposure_scale = 0.0
                    # 하락장 지속 중에도 5분마다 사유를 재로그하여 '왜 매수가 없는지' 추적 가능하게 함
                    now_t = time.time()
                    if not self._bear_market_logged or (now_t - getattr(self, '_bear_market_log_time', 0) > 300):
                        logging.warning(f"🐻 [하락장 감지] 시장 하락 추세로 신규 매수를 중단합니다. (사유: {bear_reason})")
                        self._bear_market_logged = True
                        self._bear_market_log_time = now_t
                    # 신규 매수 유니버스 루프를 건너뛰고 다음 주기로 (보유 포지션 감시는 계속 유지)
                    gc.collect()
                    time.sleep(2.0)
                    continue
                elif self._bear_market_logged:
                    # 하락장 → 정상장 복귀
                    logging.info(f"🟢 [시장 회복] 하락장에서 벗어나 신규 매수를 재개합니다. ({bear_reason})")
                    self._bear_market_logged = False

            # ── 최대 동시 보유 종목 수 게이트 ──────────────────────────────────
            # MAX_STOCKS에 도달하면 신규 매수 스캔 자체를 건너뛴다. 기존에는 이 검사가
            # 없어 '이미 보유한 종목만 스킵'할 뿐이었고, 동시 보유 종목 수를 제한하는
            # 장치가 예산 계산밖에 없었다.
            # (보유 포지션 감시·청산은 위에서 이미 처리되므로 이 continue에 영향받지 않는다)
            if len(self.positions) >= self.max_stocks:
                now_t = time.time()
                if now_t - getattr(self, '_max_stocks_log_time', 0) > 300:
                    held = ", ".join(sorted(self.positions)) or "없음"
                    logging.info(
                        f"📦 [보유 한도] 최대 동시 보유 종목 수({self.max_stocks}종목)에 도달하여 "
                        f"신규 매수를 중단합니다. (현재 보유: {held})")
                    self._max_stocks_log_time = now_t
                gc.collect()
                time.sleep(2.0)
                continue

            # ── 리스크 가드 서킷브레이커(연속손실·일일손실 한도) 게이트 ────────────
            # 발동 시 당일 신규 진입 스캔을 건너뛴다(보유 포지션 감시·청산은 계속).
            if self.enhanced_enable and self.risk_guard.halted:
                now_t = time.time()
                if now_t - getattr(self, '_risk_halt_log_time', 0) > 300:
                    logging.warning(
                        f"🛑 [리스크 가드] 당일 신규 진입 중단: {self.risk_guard.halt_reason}. "
                        f"보유 포지션 청산 감시는 계속합니다.")
                    self._risk_halt_log_time = now_t
                gc.collect()
                time.sleep(2.0)
                continue

            # ── 진입 스킵 사유 집계 (왜 매수 시도가 0건인지 진단용) ───────────────
            skip_counts = {}
            order_attempts = 0
            breakout_signals = 0
            def _skip(reason):
                skip_counts[reason] = skip_counts.get(reason, 0) + 1

            for code in self.universe:
                self.heartbeat.beat()
                # 이미 보유한 종목은 스킵
                if code in self.positions:
                    _skip("보유중")
                    continue

                # 당일 한번 거래 완료한 종목은 과도한 수수료 차감을 막기 위해 스킵 (1일 1회 매매 제한)
                if code in self.traded_today:
                    _skip("당일거래완료")
                    continue

                # 설정된 시작 시간 이전 또는 15:15 이후에는 신규 매수 금지
                if current_time < self.buy_start_time or is_after_market_close:
                    _skip(f"매매시간외(<{self.buy_start_time} 또는 ≥15:15)")
                    continue

                # 고도화 모드: 장 마감 전 청산할 시간을 남기기 위해 매수 마감 시각 이후 스캔 중단
                if self.enhanced_enable and self.buy_end_time and current_time >= self.buy_end_time:
                    _skip(f"매수마감(≥{self.buy_end_time})")
                    continue

                # 예수금 부족으로 '매수 불가' 판정된 종목은 쿨다운(5분) 동안 시세 조회
                # 자체를 생략한다. 경고 로그만 억제하고 API 호출을 계속하면, 예수금보다
                # 비싼 종목이 많은 유니버스에서 KIS rate limit(초당 거래건수 초과)의
                # 주원인이 되기 때문이다. 쿨다운이 끝나면 다시 시세를 조회해 재평가한다.
                if hasattr(self, '_unaffordable_logged'):
                    if time.time() - self._unaffordable_logged.get(code, 0) < 300:
                        _skip("예수금부족(쿨다운)")
                        continue

                # API를 통해 실시간 시세 수신 (price_cache_ttl초 캐시 적용)
                price_refreshed = False
                try:
                    if not hasattr(self, 'price_cache'):
                        self.price_cache = {}

                    if code not in self.price_cache or time.time() - self.price_cache[code]['time'] > self.price_cache_ttl:
                        quote = self.broker.get_quote(code)
                        if quote and quote.get('price', 0) > 0:
                            self.price_cache[code] = {
                                'price': int(quote['price']),
                                'open': int(quote.get('open') or quote['price']),
                                'high': int(quote.get('high') or quote['price']),
                                'low': int(quote.get('low') or quote['price']),
                                'volume': float(quote.get('volume') or 0.0),
                                'prev_volume': float(quote.get('prev_volume') or 0.0),
                                'change_pct': float(quote.get('change_pct', 0.0)),
                                'trade_value': float(quote.get('trade_value') or 0.0),
                                'time': time.time()
                            }
                            price_refreshed = True  # 신선한 시세 → 모멘텀 기록 대상
                            # 고도화: 신선한 시세를 종목별 5분봉 테이프(VWAP·거래량 급증비)에 반영
                            if self.enhanced_enable:
                                try:
                                    self._update_tape(code, self.price_cache[code], now_kst)
                                except Exception as _tape_err:
                                    logging.debug(f"[{code}] tape 업데이트 실패: {_tape_err}")
                        else:
                            # 조회 실패: 직전 캐시가 있으면 그대로 쓰되 모멘텀 기록은 하지 않음
                            if code not in self.price_cache:
                                logging.warning(f"⚠️ [{code}] KIS API 시세 조회 실패. 다음 주기로 미룹니다.")
                                _skip("시세조회실패")
                                continue
                    current_price = self.price_cache[code]['price']
                except Exception as e:
                    logging.warning(f"⚠️ [{code}] KIS API 시세 조회 에러: {e}. 해당 종목 매매를 건너뜁니다.")
                    _skip("시세조회에러")
                    continue
                
                # 실제 계좌 예수금 기반으로 1주도 살 수 없으면 스킵 (5분 쿨다운 캐시 적용)
                real_cash = self.get_real_cash_balance()
                if current_price > real_cash:
                    # 같은 종목에 대해 5분에 1회만 경고 (로그 스팸 및 API 과부하 방지)
                    if not hasattr(self, '_unaffordable_logged'):
                        self._unaffordable_logged = {}
                    last_warn = self._unaffordable_logged.get(code, 0)
                    if time.time() - last_warn > 300:  # 5분 쿨다운
                        logging.warning(
                            f"⚠️ [{code}] 현재가({current_price:,}원)가 실제 예수금({real_cash:,}원)보다 높아 "
                            f"매수 불가. (5분간 재확인 생략)"
                        )
                        self._unaffordable_logged[code] = time.time()
                    _skip("예수금부족(현재가>예수금)")
                    continue

                # ── 신규 필터: 최소 주가 제한 (스프레드 완화) ────────────────────
                if current_price < self.min_stock_price:
                    _skip(f"최소주가미만(<{self.min_stock_price:,}원)")
                    continue

                # ── 신규 필터: 거래량 및 유동성 검증 ────────────────────────────
                # ⚠️ 버그 수정(2026-08-17): KIS inquire-price(FHKST01010100) 응답에는
                # prdy_vol(전일거래량) 필드가 존재하지 않아 prev_volume이 항상 0으로 들어온다.
                # 그 결과 기존 조건(prev_volume < min_prev_volume)이 예수금으로 살 수 있는 전
                # 종목을 무조건 컷하여 07-29 이후 매수 0건이 되었다. 엔드포인트가 확실히 주는
                # 당일 누적거래량(acml_vol='volume')을 유동성 기준으로 사용하도록 교체한다.
                volume = self.price_cache[code].get('volume', 0.0)
                if volume < self.min_prev_volume:
                    _skip("거래량/유동성미달")
                    continue
                    
                limit_up_price = int(current_price * 1.3)

                # ── 당일 시가(Daily Open) 기준 설정 ──────────────────────────
                # ⚠️ 수정: 봇이 장중에 켜져도 API가 주는 실제 당일 시가(stck_oprc)를
                # 기준으로 삼는다. (과거에는 봇이 처음 관측한 가격을 시가로 오인하여
                # 늦게 켜질수록 상승률 기준선이 왜곡되었다.)
                if code not in self.daily_open_prices:
                    real_open = self.price_cache[code].get('open', current_price)
                    self.daily_open_prices[code] = real_open if real_open > 0 else current_price
                    logging.info(f"📋 [{code}] 당일 시가(기준가) 설정: {self.daily_open_prices[code]:,}원")

                open_price = self.daily_open_prices[code]
                price_change_from_open = (current_price - open_price) / open_price if open_price > 0 else 0

                # ── [스마트 진입 신호] 3중 필터 ────────────────────────────────
                # 조건 A: 시가 대비 breakout_threshold 이상 상승 및 max_breakout_threshold 이하 (과추격 꼭대기 물림 방지)
                is_above_threshold = self.breakout_threshold <= price_change_from_open <= self.max_breakout_threshold

                # 조건 B: 최근 momentum_ticks(기본 3번) '신선한' 시세가 연속 상승 중
                #   ⚠️ 수정: 캐시 중복이 아닌, 실제로 새로 조회된 시세일 때만 기록하여
                #   상승 추세를 정확히 판정한다.
                if price_refreshed:
                    self._record_price(code, current_price)
                is_rising_trend = self._check_momentum(code)

                # 조건 C: 당일 최고가(daily_high) 대비 과도한 하락(눌림목 하락) 상태가 아닌지 확인
                daily_high = self.price_cache[code]['high']
                is_near_high = current_price >= daily_high * (1 - self.breakout_high_buffer)

                # 모든 조건을 충족해야 매수 신호 확정
                is_breakout = is_above_threshold and is_rising_trend and is_near_high
                snapshot = None

                if is_breakout:
                    breakout_signals += 1
                    logging.info(
                        f"🚀 [{code}] 스마트 진입 신호 확정! "
                        f"시가 대비 +{price_change_from_open*100:.2f}% (진입범위: {self.breakout_threshold*100:.1f}% ~ {self.max_breakout_threshold*100:.1f}%), "
                        f"당일 고점({daily_high:,}원) 대비 버퍼 통과, "
                        f"{self.momentum_ticks}틱 연속 상승 및 모멘텀 필터 통과"
                    )
                    # ── 고도화 2차 관문: 리스크 가드 + 진입 품질 필터 ───────────────
                    if self.enhanced_enable:
                        allowed, guard_reason = self.risk_guard.can_enter(code, now_kst)
                        if not allowed:
                            logging.info(f"🛡️ [{code}] 진입 보류(리스크 가드): {guard_reason}")
                            _skip(f"리스크가드({guard_reason})")
                            is_breakout = False
                        else:
                            ctx = self._get_daily_context(code, today_date)
                            snapshot = self._build_entry_snapshot(
                                code, self.price_cache[code], now_kst, ctx)
                            filter_ok, filter_reason = self.entry_filter.evaluate(snapshot)
                            if not filter_ok:
                                logging.info(f"🧪 [{code}] 진입 품질 필터 탈락: {filter_reason}")
                                _skip(f"품질필터({filter_reason})")
                                is_breakout = False
                            else:
                                logging.info(
                                    f"✅ [{code}] 진입 품질 필터 통과: VWAP괴리="
                                    f"{(snapshot['price']/snapshot['vwap']-1)*100:+.2f}%, "
                                    f"거래량급증비={snapshot['volume_surge']:.2f}, "
                                    f"ATR={((snapshot.get('atr_pct') or 0)*100):.2f}%")
                else:
                    # 어떤 조건이 미충족인지 세분화하여 진단
                    if not is_above_threshold:
                        _skip("돌파율미충족(시가대비)")
                    elif not is_rising_trend:
                        _skip("연속상승모멘텀미충족")
                    else:
                        _skip("당일고점대비하락")

                # 뉴스는 실제 DART API 미연동 상태이므로 비활성화
                news_target = None

                # 2. 돌파 신호 확인 (뉴스 또는 스마트 모멘텀 돌파)
                if news_target == code or is_breakout:
                    # 실제 계좌 예수금 및 총 자산 산출
                    real_cash = self.get_real_cash_balance()

                    # 실제 메모리에 등록된 포지션들의 매수 원금 계산 (동기화된 상태가 가장 정확함)
                    open_positions_cost = sum(pos['qty'] * pos['buy_price'] for pos in self.positions.values())
                    if self.enhanced_enable:
                        self.risk_guard.set_day_start_equity(real_cash + open_positions_cost)

                    target_qty, budget, available_capital = self.calculate_target_qty(
                        current_price, real_cash, open_positions_cost)

                    # ── 고도화: 변동성 역가중 × 시장국면 동적 비중 ──────────────────
                    if self.enhanced_enable and target_qty > 0:
                        atr_pct = snapshot.get('atr_pct') if snapshot else None
                        if not atr_pct:
                            atr_pct = self._fallback_atr_pct(self.price_cache[code])
                        vol_scale = self.risk_guard.volatility_scale(atr_pct)
                        scaled_qty = self.apply_risk_scaling(
                            target_qty, vol_scale, self._regime_exposure_scale)
                        if scaled_qty != target_qty:
                            logging.info(
                                f"⚖️ [{code}] 리스크 비중 조정: {target_qty}주 → {scaled_qty}주 "
                                f"(변동성 배율 {vol_scale:.2f} [ATR {((atr_pct or 0)*100):.2f}%], "
                                f"국면 배율 {self._regime_exposure_scale:.2f})")
                        if scaled_qty <= 0:
                            _skip("리스크 비중 0")
                        target_qty = scaled_qty
                    
                    if target_qty > 0:
                        order_attempts += 1
                        expected_required_capital = target_qty * current_price
                        logging.info(f"💰 [자금관리] 켈리 베팅 기반 진입 시도: 목표 예산 {budget:,.0f}원 (주문: {target_qty}주, 예상 필요 자금: {expected_required_capital:,.0f}원, 가용 예수금: {real_cash:,.0f}원)")

                        # 스마트 주문 라우팅
                        res = self.smart_order_routing(code, target_qty, "BUY", current_price, orderbook=None)
                        
                        # API 응답 확인: 실전/모의 API 응답 코드(rt_cd)가 '0'일 때만 포지션 등록 및 DB 기록
                        if isinstance(res, dict) and res.get('rt_cd') == '0':
                            # 실제 예수금 한도 이상으로 매수했는지 판단하여 미수 여부 기록
                            is_margin = (target_qty * current_price) > real_cash
                            
                            # 포지션 등록 및 DB 기록
                            new_position = {
                                'qty': target_qty,
                                'buy_price': current_price,
                                'buy_time': time.time(),
                                'is_margin': is_margin
                            }
                            if self.enhanced_enable:
                                # ATR 동적 손절·비용 인식 목표가·트레일링 기준을 포지션에 박아둔다
                                atr_pct = snapshot.get('atr_pct') if snapshot else None
                                if not atr_pct:
                                    atr_pct = self._fallback_atr_pct(self.price_cache[code])
                                new_position.update(self.exit_policy.plan_entry(current_price, atr_pct))
                            self.positions[code] = new_position
                            # 대시보드 표시용 메타(다음 잔고 동기화 전까지 사용)
                            self._holdings_meta[code] = {
                                'code': code,
                                'name': (self._holdings_meta.get(code, {}) or {}).get('name', ''),
                                'qty': target_qty,
                                'avg_price': current_price,
                                'current_price': current_price,
                                'eval_pnl': 0,
                                'eval_amount': current_price * target_qty,
                            }
                            if self.db:
                                self.db.log_trade(code, "BUY", target_qty, current_price, profit=0)
                                
                            # [결함 해결] 예수금 변경으로 인한 캐시 강제 무효화
                            self._cash_balance_cache = {'value': None, 'time': 0}
                            
                            logging.info(f"✅ [{code}] 매수 주문 접수 및 포지션 등록 성공! (수량: {target_qty}주, 진입가: {current_price:,}원)")
                        else:
                            msg = res.get('msg1', '알 수 없는 오류') if isinstance(res, dict) else '응답 없음'
                            logging.error(f"❌ [{code}] 매수 주문 실패 (API 오류): {msg}")
                            if not isinstance(res, dict) or res.get('order_unknown'):
                                # 타임아웃 등으로 접수 여부를 알 수 없다. 실제로는 체결됐을 수 있으므로
                                # 오늘은 이 종목을 다시 사지 않고, 다음 주기에 계좌 잔고를 바로
                                # 동기화해 체결됐으면 포지션으로 등록(청산 감시)한다.
                                self._unknown_orders[code] = {
                                    'qty': int(target_qty), 'price': float(current_price),
                                    'time': time.time()}
                                self.traded_today.add(code)
                                self._last_sync_time = 0
                                self._save_risk_state()
                                logging.warning(
                                    f"⚠️ [{code}] 매수 주문 접수 여부 불명 → 오늘 재매수 금지, "
                                    f"다음 주기에 계좌 잔고로 체결 여부를 확인합니다.")
                    else:
                        _skip("돌파신호O_예산부족")
                        # 예산 부족 로그 (최초 1회만 출력되도록 처리)
                        if not hasattr(self, 'insufficient_budget_logged'):
                            self.insufficient_budget_logged = set()
                        if code not in self.insufficient_budget_logged:
                            expected_required_capital = current_price # 최소 1주 매수에 필요한 예상 자금
                            if self.max_trading_limit and self.max_trading_limit < current_price:
                                # 한도 자체가 1주 값보다 작으면 보유 종목과 무관하게 영구히 매수 불가.
                                # 설정 실수를 조용히 넘기지 않도록 구체적인 필요 금액을 함께 알린다.
                                logging.warning(
                                    f"⚠️ [자금관리] MAX_TRADING_LIMIT({self.max_trading_limit:,}원)이 "
                                    f"{code} 1주 가격({current_price:,}원)보다 작아 매수가 불가능합니다. "
                                    f"'.env'의 MAX_TRADING_LIMIT을 최소 {current_price:,}원 이상으로 올리세요.")
                            elif open_positions_cost > 0 and available_capital < current_price:
                                logging.info(f"⏸️ [자금관리] {code} 주문 대기: 현재 보유 종목으로 인해 가용 예산이 부족합니다 (현재가: {current_price}원, 가용 예산: {budget:,.0f}원).")
                            else:
                                logging.warning(f"⚠️ [자금관리] 예산 부족으로 {code} 주문 불가 (현재가: {current_price}원, 가용 예산: {budget:,.0f}원, 예상 필요 자금: {expected_required_capital:,.0f}원). '.env' 파일의 INVESTMENT_BUDGET을 늘려주세요.")
                            self.insufficient_budget_logged.add(code)

                # (루프 간 지연 방지용)
                time.sleep(0.1)

            # ── 이번 주기에 매수 시도가 0건이면 '왜 진입하지 않았는지' 사유 요약 로그 ──
            # (매 2초 루프마다 찍으면 스팸이므로, 요약 내용이 바뀌거나 5분마다 1회만 출력)
            if order_attempts == 0 and self.universe:
                summary = ", ".join(f"{k} {v}건" for k, v in sorted(skip_counts.items(), key=lambda x: -x[1]))
                summary = f"[진입 스킵 요약] 유니버스 {len(self.universe)}종목 중 매수 시도 0건 (돌파신호 {breakout_signals}건) → {summary or '사유 없음'}"
                # 유니버스 전 종목이 예수금 초과로 스킵되면(=1주도 못 삼) 실행 가능한 안내를 덧붙인다.
                unaffordable = skip_counts.get("예수금부족(현재가>예수금)", 0)
                if unaffordable >= len([c for c in self.universe if c not in self.positions and c not in self.traded_today]) and unaffordable > 0:
                    summary += (" | ⚠️ 모든 감시 종목이 예수금보다 비싸 1주도 매수할 수 없습니다. "
                                "'.env'의 UNIVERSE에 더 저렴한 종목을 추가하거나 예수금(INVESTMENT_BUDGET)을 늘리세요.")
                now_t = time.time()
                if summary != getattr(self, '_last_skip_summary', None) or (now_t - getattr(self, '_last_skip_summary_time', 0) > 300):
                    logging.info("🔎 " + summary)
                    self._last_skip_summary = summary
                    self._last_skip_summary_time = now_t

            # 유니버스 전체 순회 후 서버 부하 방지 및 가비지 컬렉션
            gc.collect()
            time.sleep(2.0)
