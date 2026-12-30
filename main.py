import sys
import os
import time
import pandas as pd

import logging

# src 디렉토리를 path에 추가하여 모듈 임포트 지원
sys.path.append(os.path.join(os.path.dirname(__file__), 'src'))

from broker.kis_api import KISBroker
from core.ensemble_engine import EnsembleEngine
from core.notifier import SlackNotifier
from core.database import TradeDatabase
from core.risk_manager import MarketRiskManager
from core.macro_collector import MacroCollector
from core.market_regime import MarketRegimeFilter
from core.market_session import get_market_status, off_hours_key, off_hours_reason
from core.runtime_state import Heartbeat
from core.build_info import read_git_commit, write_runtime_info
from strategies.volatility_breakout import VolatilityBreakout
from strategies.mean_reversion import MeanReversion
from strategies.trend_following import TrendFollowing
from strategies.extreme_growth_strategy import ExtremeGrowthStrategy

# 로깅 설정
os.makedirs("logs", exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler("logs/trading.log"),
        logging.StreamHandler()
    ]
)

from dotenv import load_dotenv

def load_config() -> dict:
    """Load all configuration from environment variables.
    This completely removes the need for `config.yaml`.
    Values default to the same ones used previously.
    """
    load_dotenv()
    # Auth section – already loaded via dotenv
    auth = {
        "kis_app_key": os.getenv('KIS_APP_KEY', ''),
        "kis_app_secret": os.getenv('KIS_APP_SECRET', ''),
        "kis_account_no": os.getenv('KIS_ACCOUNT_NO', ''),
        "kis_account_suffix": os.getenv('KIS_ACCOUNT_SUFFIX', '01'),
        "kis_virtual_trading": os.getenv('KIS_VIRTUAL_TRADING', 'true').lower() == 'true',
        "slack_bot_token": os.getenv('SLACK_BOT_TOKEN', ''),
        "slack_channel_id": os.getenv('SLACK_CHANNEL_ID', ''),
        "gemini_api_key": os.getenv('GEMINI_API_KEY', ''),
    }

    # Helper to split comma‑separated values
    def csv_to_list(val: str) -> list:
        return [s.strip() for s in val.split(',') if s.strip()]

    # Trading section – parse CSV env vars and numeric defaults
    trading = {
        "universe": csv_to_list(os.getenv('UNIVERSE', '005930,000660,035420,035720')),
        "us_universe": csv_to_list(os.getenv('US_UNIVERSE', 'AAPL.US,MSFT.US,GOOGL.US')),
        "investment_budget": int(os.getenv('INVESTMENT_BUDGET', '10000')),
        "max_trading_limit": int(os.getenv('MAX_TRADING_LIMIT', '100000')),
        "k_value": float(os.getenv('K_VALUE', '0.4')),
        "stop_loss": float(os.getenv('STOP_LOSS', '0.015')),
        "take_profit": float(os.getenv('TAKE_PROFIT', '0.03')),
        "max_stocks": int(os.getenv('MAX_STOCKS', '1')),
        "extreme_growth": {
            "enable": os.getenv('EXTREME_GROWTH_ENABLE', 'true').lower() == 'true',
            "use_margin_leverage": os.getenv('EXTREME_GROWTH_USE_MARGIN', 'true').lower() == 'true',
            "smart_order_routing": os.getenv('EXTREME_GROWTH_SMART_ORDER', 'true').lower() == 'true',
            "micro_scalping_ticks": int(os.getenv('EXTREME_GROWTH_MICRO_SCALPING', '3')),
            "limit_up_overnight": os.getenv('EXTREME_GROWTH_LIMIT_UP', 'true').lower() == 'true',
            "kelly_criterion": os.getenv('EXTREME_GROWTH_KELLY', 'true').lower() == 'true',
            # 스마트 모멘텀 진입 전략 파라미터
            # 고도화 기본값: 장초반 45분(09:00~10:00)의 가짜 돌파·휩쏘는 회피하고
            # 10:00~14:00 사이에만 신규 진입한다.
            "buy_start_time": os.getenv('EXTREME_GROWTH_BUY_START_TIME', '10:00:00'),
            "buy_end_time": os.getenv('EXTREME_GROWTH_BUY_END_TIME', '14:00:00'),
            "breakout_threshold": float(os.getenv('EXTREME_GROWTH_BREAKOUT_THRESHOLD', '0.015')),
            "max_breakout_threshold": float(os.getenv('EXTREME_GROWTH_MAX_BREAKOUT_THRESHOLD', '0.07')),
            "momentum_ticks": int(os.getenv('EXTREME_GROWTH_MOMENTUM_TICKS', '3')),
            "momentum_min_pct": float(os.getenv('EXTREME_GROWTH_MOMENTUM_MIN_PCT', '0.002')),
            "breakout_high_buffer": float(os.getenv('EXTREME_GROWTH_BREAKOUT_HIGH_BUFFER', '0.01')),
            "trailing_stop": float(os.getenv('EXTREME_GROWTH_TRAILING_STOP', '0.015')),
            "trailing_activation": float(os.getenv('EXTREME_GROWTH_TRAILING_ACTIVATION', '0.02')),
            # 안정성/반응성 파라미터
            "price_cache_ttl": int(os.getenv('EXTREME_GROWTH_PRICE_CACHE_TTL', '5')),
            "holding_timeout": int(os.getenv('EXTREME_GROWTH_HOLDING_TIMEOUT', '1800')),
            "timeout_profit_threshold": float(os.getenv('EXTREME_GROWTH_TIMEOUT_PROFIT_THRESHOLD', '0.01')),
            "min_prev_volume": int(os.getenv('EXTREME_GROWTH_MIN_PREV_VOLUME', '100000')),
            "min_volume_ratio": float(os.getenv('EXTREME_GROWTH_MIN_VOLUME_RATIO', '0.05')),
            "min_stock_price": int(os.getenv('EXTREME_GROWTH_MIN_STOCK_PRICE', '2000')),
            "round_trip_cost": float(os.getenv('EXTREME_GROWTH_ROUND_TRIP_COST', '0.005')),
            # 단타 원칙: 장 마감 시 손익과 무관하게 전량 청산 (오버나잇 갭 리스크 제거)
            "force_daily_liquidation": os.getenv('EXTREME_GROWTH_FORCE_DAILY_LIQUIDATION', 'true').lower() == 'true',
            # ── 단기 승률·수익률 고도화(Enhanced) 파라미터 ─────────────────────
            "enhanced_enable": os.getenv('EXTREME_GROWTH_ENHANCED_ENABLE', 'true').lower() == 'true',
            # 거래비용 모델 (2026 국내 주식: 수수료 0.015%, 매도 거래세 0.20%, 슬리피지 0.10%)
            "commission_rate": float(os.getenv('EXTREME_GROWTH_COMMISSION_RATE', '0.00015')),
            "sell_tax_rate": float(os.getenv('EXTREME_GROWTH_SELL_TAX_RATE', '0.0020')),
            "slippage_rate": float(os.getenv('EXTREME_GROWTH_SLIPPAGE_RATE', '0.0010')),
            # ATR 기반 동적 손절·목표 익절
            "atr_stop_mult": float(os.getenv('EXTREME_GROWTH_ATR_STOP_MULT', '0.45')),
            "min_stop_loss": float(os.getenv('EXTREME_GROWTH_MIN_STOP_LOSS', '0.008')),
            "max_stop_loss": float(os.getenv('EXTREME_GROWTH_MAX_STOP_LOSS', '0.03')),
            "risk_reward_ratio": float(os.getenv('EXTREME_GROWTH_RISK_REWARD_RATIO', '1.5')),
            "min_net_margin": float(os.getenv('EXTREME_GROWTH_MIN_NET_MARGIN', '0.005')),
            # ATR 연동 트레일링 스탑·본전 스탑
            "trail_activation_atr_mult": float(os.getenv('EXTREME_GROWTH_TRAIL_ACTIVATION_ATR_MULT', '0.5')),
            "trail_atr_mult": float(os.getenv('EXTREME_GROWTH_TRAIL_ATR_MULT', '0.25')),
            "breakeven_after_r": float(os.getenv('EXTREME_GROWTH_BREAKEVEN_AFTER_R', '1.0')),
            # 시간 손절(횡보 청산): 기본 180분
            "time_stop_minutes": int(os.getenv('EXTREME_GROWTH_TIME_STOP_MINUTES', '180')),
            # 진입 품질 필터
            "min_vwap_extension": float(os.getenv('EXTREME_GROWTH_MIN_VWAP_EXTENSION', '0.008')),
            "max_vwap_extension": float(os.getenv('EXTREME_GROWTH_MAX_VWAP_EXTENSION', '0.025')),
            "min_volume_surge": float(os.getenv('EXTREME_GROWTH_MIN_VOLUME_SURGE', '0.8')),
            "max_volume_surge": float(os.getenv('EXTREME_GROWTH_MAX_VOLUME_SURGE', '1.5')),
            "max_day_return": float(os.getenv('EXTREME_GROWTH_MAX_DAY_RETURN', '0.05')),
            "min_bar_close_position": float(os.getenv('EXTREME_GROWTH_MIN_BAR_CLOSE_POSITION', '0.8')),
            "stock_trend_ma_window": int(os.getenv('EXTREME_GROWTH_STOCK_TREND_MA_WINDOW', '20')),
            # 리스크 가드(쿨다운·서킷브레이커·변동성 역가중 사이징)
            "max_consecutive_losses": int(os.getenv('EXTREME_GROWTH_MAX_CONSECUTIVE_LOSSES', '2')),
            "daily_loss_limit": float(os.getenv('EXTREME_GROWTH_DAILY_LOSS_LIMIT', '0.03')),
            "max_trades_per_day": int(os.getenv('EXTREME_GROWTH_MAX_TRADES_PER_DAY', '3')),
            "loss_cooldown_minutes": int(os.getenv('EXTREME_GROWTH_LOSS_COOLDOWN_MINUTES', '60')),
            "stop_loss_cooldown_minutes": int(os.getenv('EXTREME_GROWTH_STOP_LOSS_COOLDOWN_MINUTES', '1440')),
            "volatility_target_atr": float(os.getenv('EXTREME_GROWTH_VOLATILITY_TARGET_ATR', '0.03')),
            "volatility_scale_floor": float(os.getenv('EXTREME_GROWTH_VOLATILITY_SCALE_FLOOR', '0.35')),
            "regime_neutral_scale": float(os.getenv('EXTREME_GROWTH_REGIME_NEUTRAL_SCALE', '0.5')),
        },
        # 시장 국면(상승/중립/하락) 필터 — 한국·미국 시장이 상승세일 때만 신규 매수 허용
        "market_regime": {
            "enable": os.getenv('MARKET_REGIME_FILTER_ENABLE', 'true').lower() == 'true',
            "indices": csv_to_list(os.getenv('MARKET_REGIME_INDICES', '^KS11,^KQ11,^GSPC,^IXIC')),
            "ma_window": int(os.getenv('MARKET_REGIME_MA_WINDOW', '20')),
            "crash_threshold": float(os.getenv('MARKET_REGIME_CRASH_THRESHOLD', '0.015')),
            "cache_ttl": int(os.getenv('MARKET_REGIME_CACHE_TTL', '300')),
            # 구버전 호환 키. country_policy가 비어 있을 때만 승계된다.
            "aggregation": os.getenv('MARKET_REGIME_AGGREGATION', 'any'),
            # 국가 간 종합: any = 한 나라라도 하락이면 매수 차단(자본 보존 우선)
            "country_policy": os.getenv('MARKET_REGIME_COUNTRY_POLICY', 'any'),
            # 진입 조건: bull_only = 양국 모두 상승세일 때만 매수
            "entry_mode": os.getenv('MARKET_REGIME_ENTRY_MODE', 'bull_only'),
        },
    }

    # Logging configuration (optional overrides via env)
    logging_cfg = {
        "level": os.getenv('LOG_LEVEL', 'INFO'),
        "file": os.getenv('LOG_FILE', 'logs/trading.log'),
    }

    return {
        "auth": auth,
        "trading": trading,
        "logging": logging_cfg,
    }

def main():
    config = load_config()
    
    # 1. 시스템 초기화
    print("🚀 Antigravity Quant Trader (KIS Edition) 시스템 시동 중...")
    is_virtual = config['auth']['kis_virtual_trading']
    # 대시보드가 '지금 실행 중인 커밋'을 표시할 수 있도록 시작 시점의 커밋을 기록한다.
    _commit = read_git_commit(os.path.dirname(os.path.abspath(__file__)))
    write_runtime_info("data/bot_runtime.json", _commit, "mock" if is_virtual else "real")
    logging.info(f"🧾 실행 커밋: {_commit[:7] if _commit else '알 수 없음'}")
    db_path = "data/trading_history_mock.db" if is_virtual else "data/trading_history_real.db"
    db = TradeDatabase(db_path=db_path)
    notifier = SlackNotifier(config['auth']['slack_bot_token'], config['auth']['slack_channel_id'])
    
    # 2. KIS API 브로커 초기화 (Ubuntu 호환)
    broker = KISBroker(config)
    print("✅ KIS API 연결 및 계좌 정보 확인 완료")
    
    # 3. 전략 구성 및 분기
    universe = config['trading']['universe']
    
    # ⚡ 1,000% 달성을 위한 Extreme Growth 모드 확인
    if config.get('trading', {}).get('extreme_growth', {}).get('enable', False):
        budget = config.get('trading', {}).get('investment_budget', 20000)
        period = int(os.getenv('INVESTMENT_PERIOD_MONTH', '1'))
        goal = float(os.getenv('INVESTMENT_INCOME_GOAL', '100000'))
        print(f"⚡ [Extreme Growth] {budget:,}원으로 {period}개월 운영 후 {goal:,}원의 수익을 목표로 하는 특화 모드로 진입합니다!")
        extreme_strategy = ExtremeGrowthStrategy(broker, universe, config, db=db)
        extreme_strategy.notifier = notifier  # 주간 분석 리포트 Slack 전송용
        # 시작(재시작 포함) 알림: 봇이 죽었다가 다시 뜬 것을 알 수 있도록 한다.
        notifier.send_message(
            f"KIS 자동매매 봇이 시작되었습니다 ({'모의' if is_virtual else '실전'}). "
            f"예상하지 않은 시작이라면 logs/trading.log를 확인하세요.")
        extreme_strategy.run()
        return # 해당 모드는 자체 무한 루프를 가지므로 메인 함수 종료
        
    strategies = {
        "Breakout": VolatilityBreakout(broker, universe),
        "MeanReversion": MeanReversion(broker, universe),
        "TrendFollowing": TrendFollowing(broker, universe)
    }
    ensemble = EnsembleEngine(strategies)
    
    # 4. 리스크 매니저 초기화
    risk_manager = MarketRiskManager(
        MacroCollector(),
        investment_budget=config['trading']['investment_budget'],
        max_trading_limit=config['trading']['max_trading_limit'],
        db=db
    )

    # 4-1. 시장 하락장(bear market) 필터 초기화
    regime_cfg = config['trading'].get('market_regime', {})
    market_regime = None
    if regime_cfg.get('enable', True):
        market_regime = MarketRegimeFilter(
            indices=regime_cfg.get('indices') or ['^KS11', '^KQ11', '^GSPC', '^IXIC'],
            ma_window=int(regime_cfg.get('ma_window', 20)),
            crash_threshold=float(regime_cfg.get('crash_threshold', 0.015)),
            cache_ttl=int(regime_cfg.get('cache_ttl', 300)),
            aggregation=regime_cfg.get('aggregation', 'any'),
            country_policy=regime_cfg.get('country_policy', 'any'),
            entry_mode=regime_cfg.get('entry_mode', 'bull_only'),
        )
    bear_market_notified = False
    off_hours_log_key = None
    heartbeat = Heartbeat()

    # 5. 자동매매 메인 루프
    print("🔍 실시간 시장 감시 모드 진입 (Ubuntu Environment)")
    notifier.send_message("KIS 자동매매 시스템이 시작되었습니다.")
    
    try:
        while True:
            heartbeat.beat()
            # 대시보드와 같은 공용 판정 로직으로 한국(요일·KRX 휴장일·08:50~15:35 KST)과
            # 미국(NYSE 휴장일·09:30~16:00 ET, 서머타임 자동 적용) 거래 가능 여부를 확인한다.
            market_status = get_market_status()
            is_kor_trading = market_status['kr']['bot_active']
            is_us_trading = market_status['us']['is_open']
            # 어느 시장도 열려 있지 않다면 자동 매매 일시 정지
            if not (is_kor_trading or is_us_trading):
                key = off_hours_key(market_status)
                if off_hours_log_key != key:
                    reason = off_hours_reason(market_status)
                    logging.info(f"📅 [장외 대기] 현재 시각 {market_status['now_kst'].strftime('%Y-%m-%d %H:%M:%S')} KST는 {reason}입니다. 자동매매를 일시 정지합니다.")
                    off_hours_log_key = key
                time.sleep(300)
                continue
            off_hours_log_key = None
            # 활성화된 시장에 맞는 티커 리스트 구성
            active_universe = []
            if is_kor_trading:
                active_universe.extend(universe)  # KR 티커
            if is_us_trading:
                us_universe = config.get('trading', {}).get('us_universe', ['AAPL.US', 'MSFT.US', 'GOOGL.US'])
                active_universe.extend(us_universe)
            # 시장 하락장(bear market) 확인 — 시장 전체가 하락 추세이면 신규 매수 중단
            if market_regime is not None:
                try:
                    is_bear, bear_reason = market_regime.evaluate()
                except Exception as e:
                    logging.warning(f"⚠️ [MarketRegime] 하락장 판정 중 오류: {e}. 매매를 계속 진행합니다.")
                    is_bear, bear_reason = False, ""
                if is_bear:
                    if not bear_market_notified:
                        logging.warning(f"🐻 [하락장 감지] 시장 전체가 하락 추세이므로 자동매매를 중단합니다. ({bear_reason})")
                        notifier.send_message(f"🐻 시장 하락장 감지로 신규 매수를 중단합니다.\n{bear_reason}")
                        bear_market_notified = True
                    time.sleep(60)
                    continue
                elif bear_market_notified:
                    logging.info(f"🟢 [시장 회복] 하락장에서 벗어나 자동매매를 재개합니다. ({bear_reason})")
                    notifier.send_message(f"🟢 시장이 하락장에서 회복되어 자동매매를 재개합니다.\n{bear_reason}")
                    bear_market_notified = False

            # 글로벌 리스크 확인
            multiplier = risk_manager.get_trading_multiplier()
            if multiplier > 0:
                for code in active_universe:
                    price = broker.get_price(code)
                    df = pd.DataFrame()  # 실제 데이터 수집 로직은 추후 구현
                    if ensemble.get_signals(code, df):
                        print(f"🎯 [{code}] 매수 조건 충족! 현재가: {price}")
                        # 주문 로직 (주석 처리)
                        # qty = int((config['trading']['max_trading_limit'] * multiplier) / price)
                        # broker.send_order(code, qty, price, order_type="01")
                        # db.log_trade(...)
                        # notifier.notify_order(...)
            else:
                logging.warning("⚠️ 글로벌 리스크 과다로 매매 일시 정지")
            # 한국 장 종료 후 대기 처리
            _now_kst = market_status['now_kst']
            if _now_kst.hour == 15 and _now_kst.minute > 30:
                print("💤 장 종료. 시스템을 대기 모드로 전환합니다.")
                # healthcheck가 멈춤으로 오인하지 않도록 heartbeat를 갱신하며 대기한다
                for _ in range(60):
                    heartbeat.beat()
                    time.sleep(60)
            time.sleep(10)  # API 호출 제한을 고려하여 주기 조정
    except KeyboardInterrupt:
        print("\n🛑 사용자에 의해 시스템이 중단되었습니다.")
    except Exception as e:
        logging.error(f"❌ 예기치 못한 오류 발생: {e}")
        notifier.send_message(f"🚨 시스템 오류 발생: {e}")

if __name__ == "__main__":
    main()
