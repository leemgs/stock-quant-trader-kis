#!/usr/bin/env python3
"""Baseline vs Enhanced 5분봉 리플레이 비교 실행·보고서 생성 스크립트.

사용법:
    PYTHONPATH=src python3 scripts/run_backtest_comparison.py
    PYTHONPATH=src python3 scripts/run_backtest_comparison.py --refresh
    PYTHONPATH=src python3 scripts/run_backtest_comparison.py --cache data/backtest_cache \
        --out documents/backtest_results.json

데이터: 야후 파이낸스 공개 차트 API (인증/비밀키 불필요)
  - 5분봉: range=60d  (약 60거래일)
  - 일봉:  range=1y   (ATR14·20일선 산출, 해당 거래일 이전 봉만 사용)
  - 지수:  ^KS11, ^KQ11, ^GSPC, ^IXIC

ⓘ data/ 폴더는 .gitignore 대상이므로 원시 데이터 캐시는 커밋되지 않는다.
   결과 요약(JSON)만 documents/backtest_results.json 으로 저장한다.
"""

import argparse
import datetime
import json
import os
import sys
import time
from collections import OrderedDict

import requests

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(REPO_ROOT, "src"))

from backtester.intraday_replay import (  # noqa: E402
    DEFAULT_ENHANCED_PARAMS,
    MarketData,
    run_replay,
    split_folds,
)

KST = datetime.timezone(datetime.timedelta(hours=9))
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
INDEX_SYMBOLS = OrderedDict([
    ("KS11", "^KS11"), ("KQ11", "^KQ11"), ("GSPC", "^GSPC"), ("IXIC", "^IXIC"),
])


def read_universe_from_sample() -> list:
    sample = os.path.join(REPO_ROOT, ".env.sample")
    if os.path.exists(sample):
        with open(sample, "r", encoding="utf-8") as f:
            for line in f:
                if line.startswith("UNIVERSE="):
                    val = line.split("=", 1)[1].split("#", 1)[0].strip()
                    return [x.strip() for x in val.split(",") if x.strip()]
    return ["005930", "000660", "035420", "035720"]


def _fetch_chart(symbol: str, range_: str, interval: str):
    for host in ("query1.finance.yahoo.com", "query2.finance.yahoo.com"):
        url = f"https://{host}/v8/finance/chart/{symbol}?range={range_}&interval={interval}"
        try:
            r = requests.get(url, headers=HEADERS, timeout=20)
            r.raise_for_status()
            d = r.json()
            res = (d.get("chart", {}).get("result") or [None])[0]
            if not res or not res.get("timestamp"):
                continue
            meta = res.get("meta", {})
            quote = res["indicators"]["quote"][0]
            return {
                "meta": {
                    "symbol": meta.get("symbol"), "currency": meta.get("currency"),
                    "exchangeName": meta.get("exchangeName"), "gmtoffset": meta.get("gmtoffset"),
                    "regularMarketPrice": meta.get("regularMarketPrice"),
                },
                "t": res["timestamp"],
                "o": quote.get("open"), "h": quote.get("high"),
                "l": quote.get("low"), "c": quote.get("close"), "v": quote.get("volume"),
            }
        except Exception:  # noqa: BLE001
            continue
    return None


def resolve_domestic_symbol(code: str):
    """국내 종목코드 → 야후 심볼. .KS/.KQ 둘 다 조회해 5분봉이 풍부한 쪽을 고른다.

    (야후에 KOSDAQ 종목이 .KS 접미사로도 잡히며, 그쪽은 데이터가 며칠 치만 있는
     경우가 있어 단순 첫 일치 선택은 조용히 오래된 가격을 쓰게 된다.)
    """
    best = None
    for suffix in (".KS", ".KQ"):
        sym = code + suffix
        data = _fetch_chart(sym, "5d", "5m")
        if not data:
            continue
        n = len(data["t"])
        if best is None or n > best[1]:
            best = (sym, n, data)
    if best is None or best[1] < 100:
        return None
    return best[0]


def ensure_data(cache_dir: str, universe: list, refresh: bool = False) -> dict:
    """캐시에 없거나 refresh면 야후에서 받아온다. 반환: 메타 정보."""
    os.makedirs(cache_dir, exist_ok=True)
    meta = {"symbols": {}, "errors": []}

    def fetch_and_save(key: str, symbol: str, range_: str, interval: str, label: str):
        path = os.path.join(cache_dir, f"{key}_{label}.json")
        if os.path.exists(path) and not refresh:
            return True
        data = _fetch_chart(symbol, range_, interval)
        if not data:
            meta["errors"].append(f"{key} {label} fetch failed ({symbol})")
            return False
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f)
        time.sleep(0.25)
        return True

    for code in universe:
        m5_path = os.path.join(cache_dir, f"{code}_5m.json")
        m1_path = os.path.join(cache_dir, f"{code}_1d.json")
        if os.path.exists(m5_path) and os.path.exists(m1_path) and not refresh:
            meta["symbols"][code] = {"source": "cache"}
            continue
        sym = resolve_domestic_symbol(code)
        if not sym:
            meta["errors"].append(f"{code}: no domestic symbol found")
            continue
        ok5 = fetch_and_save(code, sym, "60d", "5m", "5m")
        ok1 = fetch_and_save(code, sym, "1y", "1d", "1d")
        if ok5 and ok1:
            meta["symbols"][code] = {"source": "yahoo", "yahoo_symbol": sym}
        else:
            meta["errors"].append(f"{code}: incomplete data ({sym})")

    for key, sym in INDEX_SYMBOLS.items():
        fetch_and_save(key, sym, "60d", "5m", "5m")
        fetch_and_save(key, sym, "1y", "1d", "1d")
    return meta


def _fmt(m: dict) -> str:
    payoff = "inf" if m["payoff"] is None else f"{m['payoff']:.2f}"
    pf = "inf" if m["profit_factor"] is None else f"{m['profit_factor']:.2f}"
    return (f"n={m['trades']:3d} 승률={m['win_rate']:5.1f}% 손익비={payoff:>5} PF={pf:>5} "
            f"MDD={m['mdd_pct']:5.2f}% 순수익={m['net_return_pct']:+6.2f}% "
            f"건당평균={m['avg_ret_pct']:+.2f}%(총 {m['avg_gross_pct']:+.2f}%) 일평균보유={m['avg_hold_min']:.0f}분")


# 사전에 정한 민감도 점검용 변형(과최적화 여부 확인용 — 결과를 보고 고르지 않는다)
SENSITIVITY_VARIANTS = [
    ("base(기본값)", {}),
    ("atr_stop_mult 0.35", {"atr_stop_mult": 0.35}),
    ("atr_stop_mult 0.55", {"atr_stop_mult": 0.55}),
    ("risk_reward_ratio 1.2", {"risk_reward_ratio": 1.2}),
    ("risk_reward_ratio 2.0", {"risk_reward_ratio": 2.0}),
    ("trail_atr_mult 0.35", {"trail_atr_mult": 0.35}),
    ("time_stop_minutes 120", {"time_stop_minutes": 120}),
    ("time_stop_minutes 240", {"time_stop_minutes": 240}),
    ("buy_start 09:45", {"buy_start": "09:45"}),
    ("buy_end 14:30", {"buy_end": "14:30"}),
    ("VWAP min 필터 해제", {"min_vwap_extension": None}),
    ("거래량 밴드 해제", {"min_volume_surge": None, "max_volume_surge": None}),
    ("당일 상승률 상한 해제", {"max_day_return": None}),
    ("종가 위치 필터 해제", {"min_bar_close_position": None}),
    ("종목 MA20 추세 필터 해제", {"stock_trend_ma_window": 0}),
    ("변동성 역가중 해제", {"volatility_target_atr": 0}),
]


def main():
    ap = argparse.ArgumentParser(description="Baseline vs Enhanced 5분봉 리플레이 비교")
    ap.add_argument("--cache", default=os.path.join(REPO_ROOT, "data", "backtest_cache"))
    ap.add_argument("--out", default=os.path.join(REPO_ROOT, "documents", "backtest_results.json"))
    ap.add_argument("--refresh", action="store_true", help="캐시를 무시하고 야후에서 다시 받는다")
    ap.add_argument("--initial-capital", type=float, default=10_000_000)
    args = ap.parse_args()

    universe = read_universe_from_sample()
    fetch_meta = ensure_data(args.cache, universe, refresh=args.refresh)

    data = MarketData.from_cache(args.cache, universe)
    dates = data.dates
    if not dates:
        print("❌ 거래일 데이터를 찾지 못했습니다.", file=sys.stderr)
        sys.exit(1)

    results = {
        "generated_at_kst": datetime.datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S KST"),
        "data_window": {"first": str(dates[0]), "last": str(dates[-1]), "trading_days": len(dates)},
        "symbols_used": sorted(data.symbols.keys()),
        "symbols_requested": universe,
        "fetch": fetch_meta,
        "assumptions": {
            "timeframe": "5분봉(09:00~15:00, 야후 제공 구간). 신호 봉 종가 판단 → 다음 봉 시가 진입(미래정보 차단)",
            "baseline_mapping": "실전 틱 모멘텀(3연속 상승 틱, 약 15~30초)을 5분봉 3연속 상승 종가로 근사",
            "initial_capital_krw": args.initial_capital,
            "position_sizing": "콜드스타트 켈리 20% × 최대 1종목 × 무레버리지(정수 주)",
            "costs": {"commission_rate": 0.00015, "sell_tax_rate": 0.0020, "slippage_rate_per_side": 0.0010,
                       "round_trip_pct": round((1.00015 + 0.001) / (1 - 0.00015 - 0.002 - 0.001) * 100 - 100, 3)},
            "daily_liquidation": "마지막 5분봉(15:00) 종가로 전량 청산(실전은 15:15)",
            "regime_primary": "기본 비교는 시장국면 하드게이트 OFF (60거래일 중 bull_only 통과일이 3일뿐이어 표본 확보 목적). 국면 ON 결과는 regime_modes에 별도 수록",
        },
        "enhanced_defaults": dict(DEFAULT_ENHANCED_PARAMS),
    }

    print(f"데이터 구간: {dates[0]} ~ {dates[-1]} ({len(dates)}거래일), 종목 {len(data.symbols)}개")
    folds = split_folds(dates, 3)

    # 1) 기본 비교(시장국면 하드게이트 OFF) — 전체 + walk-forward 3구간
    sections = {"full": set(dates)}
    for name, subset in folds:
        sections[name] = set(subset)
    half = len(dates) // 2
    sections["H1"] = set(dates[:half])
    sections["H2"] = set(dates[half:])

    results["head_to_head"] = {}
    print("\n=== 기본 비교 (시장국면 하드게이트 OFF) ===")
    for name, subset in sections.items():
        base = run_replay(data, mode="baseline", regime_mode="off", date_subset=subset,
                          initial_capital=args.initial_capital)
        enh = run_replay(data, mode="enhanced", regime_mode="off", date_subset=subset,
                         initial_capital=args.initial_capital)
        results["head_to_head"][name] = {"baseline": base, "enhanced": enh}
        print(f"[{name:6s}] Baseline: {_fmt(base)}")
        print(f"[{name:6s}] Enhanced: {_fmt(enh)}")

    # 2) 시장국면 게이트 모드별 비교(기본 설정 그대로)
    results["regime_modes"] = {}
    print("\n=== 시장국면 게이트 모드별 (전체 구간) ===")
    for regime_mode in ("bull_only", "not_bear"):
        base = run_replay(data, mode="baseline", regime_mode=regime_mode,
                          date_subset=set(dates), initial_capital=args.initial_capital)
        enh = run_replay(data, mode="enhanced", regime_mode=regime_mode,
                         date_subset=set(dates), initial_capital=args.initial_capital)
        results["regime_modes"][regime_mode] = {"baseline": base, "enhanced": enh}
        print(f"[{regime_mode:8s}] Baseline: {_fmt(base)}")
        print(f"[{regime_mode:8s}] Enhanced: {_fmt(enh)}")

    # 3) 민감도 점검(전체 구간, 시장국면 OFF)
    results["sensitivity"] = {}
    print("\n=== 민감도 점검 (Enhanced, 전체 구간, 국면 OFF) ===")
    for label, override in SENSITIVITY_VARIANTS:
        m = run_replay(data, mode="enhanced", regime_mode="off", params=override,
                       date_subset=set(dates), initial_capital=args.initial_capital)
        results["sensitivity"][label] = m
        print(f"{label:24s}: {_fmt(m)}")

    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    print(f"\n저장: {args.out}")


if __name__ == "__main__":
    main()
