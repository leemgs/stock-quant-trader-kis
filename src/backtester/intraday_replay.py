"""5분봉 리플레이 백테스터 — 기존(Baseline) 전략 vs 고도화(Enhanced) 전략 정직 비교.

데이터: 야후 파이낸스 공개 차트 API에서 받은 국내 유니버스 5분봉(최대 60거래일) +
        1년 일봉(ATR14·20일선 산출용) + 대표 지수(코스피·코스닥·S&P500·나스닥).

핵심 원칙
  - 두 전략 모두 같은 데이터·같은 체결 가정(신호 봉 종가 판단 → 다음 봉 시가 진입,
    같은 봉 안에서 손절·목표 동시 도달 시 보수적으로 손절 우선)을 사용한다.
  - 미래 정보 사용 금지: 일봉 ATR/20일선은 해당 거래일 *이전* 일봉까지만 사용한다.
  - 비용은 동일한 TradingCosts(수수료 0.015%×2 + 매도 거래세 0.20% + 슬리피지 0.10%×2)로
    두 전략 모두에 적용한다.
  - 기존 전략(Baseline)은 현재 ExtremeGrowthStrategy.run()의 규칙을 5분봉 그리드로
    옮긴 것이고(틱 모멘텀 3연속 상승 → 5분봉 종가 3연속 상승으로 근사),
    고도화 전략(Enhanced)은 실전 코드가 쓰는 EnhancedEntryFilter/ExitPolicy/RiskGuard/
    TradingCosts 모듈을 그대로 호출한다.
"""

import datetime
import json
import math
import os
import statistics
from collections import defaultdict
from typing import Dict, List, Optional

from core.entry_filter import EnhancedEntryFilter
from core.exit_policy import ExitPolicy
from core.risk_guard import RiskGuard
from core.trading_costs import TradingCosts
from core.indicators import daily_atr_pct, sma

TZ_KST = datetime.timezone(datetime.timedelta(hours=9))

INDEX_KEYS = ("KS11", "KQ11", "GSPC", "IXIC")


# ─────────────────────────────────────────────────────────────────────────────
# 데이터 로딩
# ─────────────────────────────────────────────────────────────────────────────
def _load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _bars_by_day(data: dict) -> Dict[datetime.date, List[dict]]:
    days = defaultdict(list)
    for i, ts in enumerate(data.get("t") or []):
        c = (data.get("c") or [None])[i]
        o = (data.get("o") or [None])[i]
        if c is None or o is None:
            continue
        dt = datetime.datetime.fromtimestamp(ts, TZ_KST).astimezone(TZ_KST)
        days[dt.date()].append({
            "ts": dt,
            "o": float(o),
            "h": float(data["h"][i]) if data["h"][i] is not None else float(c),
            "l": float(data["l"][i]) if data["l"][i] is not None else float(c),
            "c": float(c),
            "v": float(data["v"][i] or 0.0) if (data.get("v") or [None])[i] is not None else 0.0,
        })
    return days


def _daily_series(data: dict) -> List[dict]:
    out = []
    for i, ts in enumerate(data.get("t") or []):
        c = (data.get("c") or [None])[i]
        if c is None:
            continue
        dt = datetime.datetime.fromtimestamp(ts, TZ_KST).astimezone(TZ_KST)
        out.append({
            "date": dt.date(),
            "o": float(data["o"][i]) if data["o"][i] is not None else float(c),
            "h": float(data["h"][i]) if data["h"][i] is not None else float(c),
            "l": float(data["l"][i]) if data["l"][i] is not None else float(c),
            "c": float(c),
            "v": float(data["v"][i] or 0.0) if (data.get("v") or [None])[i] is not None else 0.0,
        })
    return out


def _country_state(states: List[str]) -> str:
    if any(s == "BEAR" for s in states):
        return "BEAR"
    if states and all(s == "BULL" for s in states):
        return "BULL"
    return "NEUTRAL"


def _index_state(closes_hist: List[float], current: float, prev_close: float,
                 ma_window: int = 20, crash_threshold: float = 0.015) -> str:
    window = (closes_hist[-ma_window + 1:] + [current]) if len(closes_hist) >= ma_window - 1 else closes_hist + [current]
    ma = sum(window) / len(window) if window else current
    change = (current - prev_close) / prev_close if prev_close else 0.0
    if current < ma or change <= -crash_threshold:
        return "BEAR"
    if change >= 0:
        return "BULL"
    return "NEUTRAL"


class MarketData:
    """백테스트용 시장 데이터 묶음."""

    def __init__(self, dates, symbols, regime):
        self.dates = dates
        self.symbols = symbols
        self.regime = regime

    @classmethod
    def from_cache(cls, cache_dir: str, universe: List[str], reference: str = None):
        reference = reference or universe[0]
        ref_days = _bars_by_day(_load_json(os.path.join(cache_dir, f"{reference}_5m.json")))
        dates = sorted(ref_days.keys())

        # 지수 일봉/5분봉
        idx_daily = {}
        idx_5m = {}
        for key in INDEX_KEYS:
            p1 = os.path.join(cache_dir, f"{key}_1d.json")
            p5 = os.path.join(cache_dir, f"{key}_5m.json")
            if os.path.exists(p1) and os.path.exists(p5):
                idx_daily[key] = _daily_series(_load_json(p1))
                idx_5m[key] = _bars_by_day(_load_json(p5))

        # 종목별 데이터
        symbols = {}
        for code in universe:
            p5 = os.path.join(cache_dir, f"{code}_5m.json")
            p1 = os.path.join(cache_dir, f"{code}_1d.json")
            if not (os.path.exists(p5) and os.path.exists(p1)):
                continue
            bars = _bars_by_day(_load_json(p5))
            daily = _daily_series(_load_json(p1))
            ddates = [r["date"] for r in daily]
            closes = [r["c"] for r in daily]
            highs = [r["h"] for r in daily]
            lows = [r["l"] for r in daily]
            atr_by_date, ma20_by_date, prev_close_by_date = {}, {}, {}
            for r in daily:
                d = r["date"]
                idx = ddates.index(d) if d in ddates else None
                if idx is None or idx < 1:
                    continue
                prev_close_by_date[d] = closes[idx - 1]
                # 미래 정보 차단: d 이전 일봉(0..idx-1)만으로 ATR/MA 계산
                atr_by_date[d] = daily_atr_pct(highs[:idx], lows[:idx], closes[:idx], 14)
                ma20_by_date[d] = sma(closes[:idx], 20)
            # 거래일이 일봉에 없는 경우(지수/공휴일 차) 가장 가까운 이전 일봉 기준으로 보완
            symbols[code] = {
                "bars": bars,
                "atr_by_date": atr_by_date,
                "ma20_by_date": ma20_by_date,
                "prev_close_by_date": prev_close_by_date,
                "daily_dates": ddates,
                "daily_closes": closes,
            }

        # 시장 국면: 각 결정 시점(참조 종목 5분봉 ts)마다 계산
        regime = {}
        for date in dates:
            ref_bars = ref_days.get(date, [])
            kr_hist_closes = {}
            kr_prev_close = {}
            for key in ("KS11", "KQ11"):
                if key not in idx_daily:
                    continue
                hist = [r["c"] for r in idx_daily[key] if r["date"] < date]
                if hist:
                    kr_hist_closes[key] = hist
                    kr_prev_close[key] = hist[-1]
            us_states = {}
            for key in ("GSPC", "IXIC"):
                if key not in idx_daily:
                    continue
                hist_rows = [r for r in idx_daily[key] if r["date"] < date]
                if len(hist_rows) >= 2:
                    closes = [r["c"] for r in hist_rows]
                    us_states[key] = _index_state(closes[:-1], closes[-1], closes[-2])
            for bar in ref_bars:
                ts = bar["ts"]
                kr_states = []
                for key, hist in kr_hist_closes.items():
                    ib = idx_5m.get(key, {}).get(date, [])
                    cands = [x for x in ib if x["ts"] <= ts]
                    current = cands[-1]["c"] if cands else kr_prev_close[key]
                    kr_states.append(_index_state(hist, current, kr_prev_close[key]))
                states = []
                if kr_states:
                    states.append(_country_state(kr_states))
                if us_states:
                    states.append(_country_state(list(us_states.values())))
                if not states:
                    regime[(date, ts)] = {"bull_only": True, "not_bear": True, "scale": 1.0}
                    continue
                bear_block = "BEAR" in states
                regime[(date, ts)] = {
                    "bull_only": (not bear_block) and all(s == "BULL" for s in states) and len(states) == 2,
                    "not_bear": not bear_block,
                    "scale": 1.0 if all(s == "BULL" for s in states) else 0.5,
                }
        return cls(dates, symbols, regime)


# ─────────────────────────────────────────────────────────────────────────────
# 시뮬레이션
# ─────────────────────────────────────────────────────────────────────────────
DEFAULT_ENHANCED_PARAMS = dict(
    atr_stop_mult=0.45,
    min_stop_pct=0.008,
    max_stop_pct=0.03,
    risk_reward_ratio=1.5,
    min_net_margin=0.005,
    trail_activation_atr_mult=0.5,
    trail_atr_mult=0.25,
    breakeven_after_r=1.0,
    time_stop_minutes=180,
    timeout_profit_threshold=0.01,
    buy_start="10:00",
    buy_end="14:00",
    min_vwap_extension=0.008,
    max_vwap_extension=0.025,
    min_volume_surge=0.8,
    max_volume_surge=1.5,
    max_day_return=0.05,
    min_bar_close_position=0.8,
    stock_trend_ma_window=20,
    max_consecutive_losses=2,
    daily_loss_limit=0.03,
    max_trades_per_day=3,
    loss_cooldown_minutes=60,
    stop_loss_cooldown_minutes=1440,
    volatility_target_atr=0.03,
    volatility_scale_floor=0.35,
)


def _build_symbol_snapshots(data: MarketData, code: str):
    """종목·거래일·봉 인덱스별 진입 판단용 스냅샷(사전 계산)."""
    sym = data.symbols[code]
    snaps = {}
    for date in data.dates:
        bars = sym["bars"].get(date) or []
        if not bars:
            continue
        day_open = bars[0]["o"]
        run_high, run_low = 0.0, float("inf")
        cumv, turnover = 0.0, 0.0
        close_hist, vol_hist = [], []
        prev_close = sym["prev_close_by_date"].get(date)
        ma20 = sym["ma20_by_date"].get(date)
        atr_pct = sym["atr_by_date"].get(date)
        # 거래일이 일봉에 없는 경우(데이터 누락) 가장 가까운 이전 일봉으로 보완
        if prev_close is None:
            prior = [d for d in sym["daily_dates"] if d < date]
            if prior:
                i = sym["daily_dates"].index(prior[-1])
                prev_close = sym["daily_closes"][i]
                ma20 = sym["ma20_by_date"].get(prior[-1])
                atr_pct = sym["atr_by_date"].get(prior[-1])
        for i, b in enumerate(bars):
            run_high = max(run_high, b["h"])
            run_low = min(run_low, b["l"])
            cumv += b["v"]
            turnover += b["c"] * b["v"]
            close_hist.append(b["c"])
            vol_hist.append(b["v"])
            vwap = turnover / cumv if cumv > 0 else b["c"]
            surge = None
            if len(vol_hist) >= 3:
                prior = vol_hist[:-1][-10:]
                avg = sum(prior) / len(prior)
                if avg > 0:
                    surge = vol_hist[-1] / avg
            bar_pos = (b["c"] - b["l"]) / (b["h"] - b["l"]) if b["h"] > b["l"] else 0.5
            snaps[(date, i)] = {
                "open": day_open, "high": run_high, "low": run_low, "close": b["c"],
                "cumv": cumv, "vwap": vwap, "surge": surge, "atr_pct": atr_pct,
                "closes": close_hist[:], "prev_close": prev_close, "ma20": ma20,
                "bar_pos": bar_pos, "ts": b["ts"], "o": b["o"], "h": b["h"], "l": b["l"],
                "v": b["v"], "i": i, "n": len(bars),
            }
    return snaps


def _make_components(params: dict):
    costs = TradingCosts(
        commission_rate=params.get("commission_rate", 0.00015),
        sell_tax_rate=params.get("sell_tax_rate", 0.0020),
        slippage_rate=params.get("slippage_rate", 0.0010),
    )
    exit_policy = ExitPolicy(
        costs=costs,
        take_profit=params.get("take_profit", 0.05),
        stop_loss=params.get("stop_loss", 0.015),
        atr_stop_mult=params.get("atr_stop_mult", 0.45),
        min_stop_pct=params.get("min_stop_pct", 0.008),
        max_stop_pct=params.get("max_stop_pct", 0.03),
        risk_reward_ratio=params.get("risk_reward_ratio", 1.5),
        min_net_margin=params.get("min_net_margin", 0.005),
        trail_activation_atr_mult=params.get("trail_activation_atr_mult", 0.5),
        trail_atr_mult=params.get("trail_atr_mult", 0.25),
        breakeven_after_r=params.get("breakeven_after_r", 1.0),
        time_stop_seconds=int(params.get("time_stop_minutes", 180)) * 60,
        timeout_profit_threshold=params.get("timeout_profit_threshold", 0.01),
    )
    risk_guard = RiskGuard(
        max_consecutive_losses=params.get("max_consecutive_losses", 2),
        daily_loss_limit_pct=params.get("daily_loss_limit", 0.03),
        max_trades_per_day=params.get("max_trades_per_day", 3),
        loss_cooldown_minutes=params.get("loss_cooldown_minutes", 60),
        stop_loss_cooldown_minutes=params.get("stop_loss_cooldown_minutes", 1440),
        volatility_target_atr=params.get("volatility_target_atr", 0.03),
        volatility_scale_floor=params.get("volatility_scale_floor", 0.35),
    )
    entry_filter = EnhancedEntryFilter(
        min_vwap_extension=params.get("min_vwap_extension", 0.008),
        max_vwap_extension=params.get("max_vwap_extension", 0.025),
        min_volume_surge=params.get("min_volume_surge", 0.8),
        max_volume_surge=params.get("max_volume_surge", 1.5),
        max_day_return=params.get("max_day_return", 0.05),
        min_bar_close_position=params.get("min_bar_close_position", 0.8),
        stock_trend_ma_window=params.get("stock_trend_ma_window", 20),
        max_open_extension_atr=params.get("max_open_extension_atr"),
    )
    return costs, exit_policy, risk_guard, entry_filter


def run_replay(
    data: MarketData,
    mode: str = "baseline",
    regime_mode: str = "off",
    params: Optional[dict] = None,
    date_subset=None,
    initial_capital: float = 10_000_000.0,
    cold_start_fraction: float = 0.20,
    max_stocks: int = 1,
):
    """5분봉 리플레이. mode: 'baseline' | 'enhanced'."""
    enhanced = mode == "enhanced"
    p = dict(DEFAULT_ENHANCED_PARAMS)
    if params:
        p.update(params)
    # 기존 전략 기본 파라미터(현재 ExtremeGrowthStrategy 기본값과 동일)
    base_breakout = p.get("breakout_threshold", 0.015)
    base_max_breakout = p.get("max_breakout_threshold", 0.07)
    base_momentum_ticks = p.get("momentum_ticks", 3)
    base_momentum_min = p.get("momentum_min_pct", 0.002)
    base_high_buffer = p.get("breakout_high_buffer", 0.01)
    base_min_volume = p.get("min_prev_volume", 100000)
    base_min_price = p.get("min_stock_price", 2000)
    base_stop = p.get("stop_loss", 0.015)
    base_tp = p.get("take_profit", 0.05)
    base_trail_stop = p.get("trailing_stop", 0.015)
    base_trail_act = p.get("trailing_activation", 0.02)
    base_round_trip = p.get("round_trip_cost", 0.005)
    base_timeout_sec = p.get("holding_timeout", 1800)
    base_timeout_thr = p.get("timeout_profit_threshold", 0.01)

    costs, exit_policy, risk_guard, entry_filter = _make_components(p)
    dates = [d for d in data.dates if (date_subset is None or d in date_subset)]

    # 스냅샷 사전 계산(모드 무관)
    snapshots = {code: _build_symbol_snapshots(data, code) for code in data.symbols}

    equity = float(initial_capital)
    equity_curve = []
    trades = []
    pos = None
    cur_date = None
    traded_today = set()

    def record_exit(code, exit_ts, fill_ref, exit_code, text):
        nonlocal equity, pos
        buy_ref = pos["buy_price"]
        qty = pos["qty"]
        proceeds = costs.sell_proceeds(fill_ref, qty)
        equity += proceeds
        net_pnl = proceeds - pos["cost_total"]
        ret_net = net_pnl / pos["cost_total"] if pos["cost_total"] else 0.0
        gross_ret = fill_ref / buy_ref - 1.0 if buy_ref else 0.0
        trades.append({
            "date": str(cur_date), "code": code,
            "entry_ts": pos["entry_ts"].strftime("%H:%M"),
            "exit_ts": exit_ts.strftime("%H:%M"),
            "buy": round(buy_ref, 2), "sell": round(fill_ref, 2), "qty": qty,
            "reason": exit_code, "reason_text": text,
            "net_pnl": round(net_pnl, 2),
            "ret_pct": round(ret_net * 100, 4),
            "gross_pct": round(gross_ret * 100, 4),
            "hold_min": round((exit_ts - pos["entry_ts"]).total_seconds() / 60.0, 1),
            "atr_pct": round((pos.get("atr_pct") or 0) * 100, 2),
        })
        if enhanced:
            risk_guard.record_trade(code, net_pnl, exit_ts.timestamp(), exit_code, equity=equity)
        traded_today.add(code)
        pos = None
        equity_curve.append({"date": str(cur_date), "ts": exit_ts.isoformat(), "equity": round(equity, 2)})

    for date in dates:
        if date != cur_date:
            cur_date = date
            traded_today = set()
            if enhanced:
                risk_guard.start_day(str(date), equity=equity)
        # 당일 기준 봉 수는 참조 종목(유니버스 첫 종목) 기준
        ref_code = next(iter(data.symbols))
        ref_bars = data.symbols[ref_code]["bars"].get(date) or []
        nbars = len(ref_bars)
        if nbars == 0:
            continue

        for i in range(nbars):
            ts_label = ref_bars[i]["ts"]
            ts_end = ts_label + datetime.timedelta(minutes=5)
            now_epoch = ts_end.timestamp()

            # ── 1) 보유 포지션 청산 판정 ─────────────────────────────────────
            if pos is not None and pos["date"] == date and pos["entry_index"] <= i:
                code = pos["code"]
                bars = data.symbols[code]["bars"].get(date) or []
                if i < len(bars):
                    b = bars[i]
                    if enhanced:
                        exited, exit_code, text, fill_ref = exit_policy.check_bar(
                            pos, b["o"], b["h"], b["l"], b["c"], now_epoch)
                        if exited:
                            record_exit(code, ts_end, fill_ref, exit_code, text)
                    else:
                        buy = pos["buy_price"]
                        exited = False
                        stop_px = pos["stop_px"]
                        # 1) 고정 손절 (갭 시가 우선)
                        if b["o"] <= stop_px:
                            record_exit(code, ts_end, b["o"], "gap_stop", "갭 하락 손절"); exited = True
                        elif b["l"] <= stop_px:
                            record_exit(code, ts_end, stop_px, "stop_loss", "고정 손절"); exited = True
                        # 2) 트레일링 스탑(직전 봉까지의 고점 기준)
                        if (not exited and pos.get("trail_active")
                                and pos.get("trail_stop") is not None and b["l"] <= pos["trail_stop"]):
                            tstop = pos["trail_stop"]
                            fill = tstop if b["o"] > tstop else b["o"]
                            record_exit(code, ts_end, fill, "trailing_stop", "트레일링 스탑"); exited = True
                        # 3) 고정 익절
                        if not exited and b["h"] >= pos["target_px"]:
                            record_exit(code, ts_end, max(pos["target_px"], b["o"]), "take_profit", "고정 익절"); exited = True
                        # 4) 시간 초과 시 +1% 이상이면 익절 청산
                        if not exited:
                            holding_sec = (ts_end - pos["entry_ts"]).total_seconds()
                            if holding_sec > base_timeout_sec and b["c"] >= buy * (1 + base_timeout_thr):
                                record_exit(code, ts_end, b["c"], "timeout_profit", "시간 경과 익절"); exited = True
                        if not exited:
                            hi = b["h"]
                            if hi > pos["trail_high"]:
                                pos["trail_high"] = hi
                            if pos["trail_high"] >= buy * (1 + base_trail_act):
                                tsp = int(pos["trail_high"] * (1 - base_trail_stop))
                                if tsp >= buy * (1 + base_round_trip):
                                    pos["trail_active"] = True
                                    pos["trail_stop"] = tsp
            # ── 2) 장 마감(마지막 봉 종료) 전량 청산 ─────────────────────────
            if i == nbars - 1:
                if pos is not None and pos["date"] == date:
                    code = pos["code"]
                    bars = data.symbols[code]["bars"].get(date) or []
                    if bars:
                        last_bar = bars[min(i, len(bars) - 1)]
                        fill_price = last_bar["c"]
                    else:
                        fill_price = pos["buy_price"]
                    record_exit(code, ts_end, fill_price, "daily_liquidation", "장 마감 단타 전량 청산")
                continue

            # ── 3) 신규 진입 판정 ────────────────────────────────────────────
            if pos is not None:
                continue
            rg = data.regime.get((date, ts_label))
            if rg is not None:
                if regime_mode == "bull_only" and not rg["bull_only"]:
                    continue
                if regime_mode == "not_bear" and not rg["not_bear"]:
                    continue
            tm = ts_end.strftime("%H:%M")
            buy_start = p.get("buy_start", "10:00") if enhanced else "09:15"
            buy_end = p.get("buy_end", "14:00") if enhanced else "15:15"
            if tm < buy_start or tm >= buy_end or tm >= "15:15":
                continue
            if enhanced:
                if risk_guard.halted:
                    continue
                if risk_guard.max_trades_per_day and risk_guard.trades_today >= risk_guard.max_trades_per_day:
                    continue

            chosen = None
            for code in data.symbols:
                if code in traded_today:
                    continue
                if enhanced:
                    allowed, _ = risk_guard.can_enter(code, now_epoch)
                    if not allowed:
                        continue
                s = snapshots[code].get((date, i))
                if s is None or s["i"] >= s["n"] - 1:
                    continue
                price = s["close"]
                if price < base_min_price or s["cumv"] < base_min_volume:
                    continue
                pct_open = (price - s["open"]) / s["open"]
                if not (base_breakout <= pct_open <= base_max_breakout):
                    continue
                k = base_momentum_ticks
                if i < k:
                    continue
                cl = s["closes"][-(k + 1):]
                if not all(cl[j] > cl[j - 1] for j in range(1, len(cl))):
                    continue
                if (cl[-1] - cl[0]) / cl[0] < base_momentum_min:
                    continue
                if price < s["high"] * (1 - base_high_buffer):
                    continue
                if enhanced:
                    snapshot = {
                        "price": price, "open": s["open"], "high": s["high"], "low": s["low"],
                        "prev_close": s["prev_close"], "vwap": s["vwap"],
                        "volume_surge": s["surge"], "bar_close_position": s["bar_pos"],
                        "ma20": s["ma20"], "atr_pct": s["atr_pct"],
                        "max_breakout_threshold": base_max_breakout,
                    }
                    ok, _reason = entry_filter.evaluate(snapshot)
                    if not ok:
                        continue
                chosen = (code, s)
                break
            if chosen is None:
                continue

            code, s = chosen
            bars = data.symbols[code]["bars"].get(date) or []
            if i + 1 >= len(bars):
                continue
            b_next = bars[i + 1]
            buy_ref = b_next["o"]
            atr_pct = s["atr_pct"]

            # 사이징: 두 전략 모두 콜드스타트 켈리 비율(기본 20%)·최대 1종목·무레버리지
            base_budget = equity * cold_start_fraction
            base_qty = int(base_budget / buy_ref) if buy_ref > 0 else 0
            if base_qty < 1:
                if base_budget < buy_ref:
                    continue
                base_qty = 1
            if enhanced:
                vol_scale = risk_guard.volatility_scale(atr_pct)
                regime_scale = rg["scale"] if (rg is not None and regime_mode == "not_bear") else 1.0
                # 실전 apply_risk_scaling과 동일한 규칙
                if regime_scale <= 0:
                    continue
                qty = max(1, int(base_qty * vol_scale * regime_scale))
            else:
                qty = base_qty
            cost_total = costs.buy_total(buy_ref, qty)
            if cost_total > equity:
                qty = max(0, int(equity / (buy_ref * (1 + costs.buy_cost_rate))))
                if qty < 1:
                    continue
                cost_total = costs.buy_total(buy_ref, qty)
            equity -= cost_total

            pos = {
                "code": code, "date": date, "entry_index": i + 1, "entry_ts": b_next["ts"],
                "buy_time": b_next["ts"].timestamp(),
                "buy_price": buy_ref, "qty": qty, "cost_total": cost_total,
                "atr_pct": atr_pct, "trail_high": buy_ref, "trail_active": False, "trail_stop": None,
            }
            if enhanced:
                pos.update(exit_policy.plan_entry(buy_ref, atr_pct))
                pos["trail_high"] = buy_ref
            else:
                pos["stop_px"] = int(buy_ref * (1 - base_stop))
                pos["target_px"] = int(buy_ref * (1 + base_tp))

    return compute_metrics(trades, initial_capital, equity_curve, equity_final=equity)


def compute_metrics(trades: List[dict], equity0: float, curve: List[dict], equity_final: float = None) -> dict:
    n = len(trades)
    if n == 0:
        return {
            "trades": 0, "wins": 0, "losses": 0, "win_rate": 0.0, "avg_win": 0.0, "avg_loss": 0.0,
            "payoff": None, "profit_factor": None, "mdd_pct": 0.0, "net_return_pct": 0.0,
            "avg_ret_pct": 0.0, "avg_gross_pct": 0.0, "avg_cost_drag_pct": 0.0,
            "expectancy": 0.0, "max_consec_loss": 0, "avg_hold_min": 0.0,
            "final_equity": round(equity_final if equity_final is not None else equity0, 0),
            "reasons": {},
        }
    wins = [t for t in trades if t["net_pnl"] > 0]
    losses = [t for t in trades if t["net_pnl"] <= 0]
    win_rate = len(wins) / n
    avg_win = statistics.mean(t["net_pnl"] for t in wins) if wins else 0.0
    avg_loss = statistics.mean(t["net_pnl"] for t in losses) if losses else 0.0
    gross_profit = sum(t["net_pnl"] for t in wins)
    gross_loss = -sum(t["net_pnl"] for t in losses)
    payoff = abs(avg_win / avg_loss) if avg_loss else None
    profit_factor = (gross_profit / gross_loss) if gross_loss > 0 else None
    peak = equity0
    mdd = 0.0
    for pt in curve:
        peak = max(peak, pt["equity"])
        if peak > 0:
            mdd = max(mdd, (peak - pt["equity"]) / peak)
    max_consec = 0
    consec = 0
    for t in trades:
        if t["net_pnl"] <= 0:
            consec += 1
            max_consec = max(max_consec, consec)
        else:
            consec = 0
    avg_ret = statistics.mean(t["ret_pct"] for t in trades)
    avg_gross = statistics.mean(t["gross_pct"] for t in trades)
    reasons = defaultdict(int)
    for t in trades:
        reasons[t["reason"]] += 1
    final_eq = equity_final if equity_final is not None else (curve[-1]["equity"] if curve else equity0)
    return {
        "trades": n, "wins": len(wins), "losses": len(losses),
        "win_rate": round(win_rate * 100, 2),
        "avg_win": round(avg_win, 0), "avg_loss": round(avg_loss, 0),
        "payoff": round(payoff, 3) if payoff is not None else None,
        "profit_factor": round(profit_factor, 3) if profit_factor is not None else None,
        "mdd_pct": round(mdd * 100, 2),
        "net_return_pct": round((final_eq / equity0 - 1) * 100, 2),
        "avg_ret_pct": round(avg_ret, 3),
        "avg_gross_pct": round(avg_gross, 3),
        "avg_cost_drag_pct": round(avg_gross - avg_ret, 3),
        "expectancy": round(statistics.mean(t["net_pnl"] for t in trades), 0),
        "max_consec_loss": max_consec,
        "avg_hold_min": round(statistics.mean(t["hold_min"] for t in trades), 1),
        "final_equity": round(final_eq, 0),
        "reasons": dict(reasons),
    }


def split_folds(dates: List[datetime.date], folds: int = 3):
    """거래일을 순서대로 균등 분할(walk-forward 순차 검증 구간)."""
    n = len(dates)
    out = []
    for k in range(folds):
        start = (n * k) // folds
        end = (n * (k + 1)) // folds
        out.append((f"fold{k + 1}", dates[start:end]))
    return out
