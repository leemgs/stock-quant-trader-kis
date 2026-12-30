"""주간 자동매매 결과 분석.

봇의 거래 기록(trades 테이블)으로 한 주(월~일, KST) 매매를 분석해 앱 동작 로직을
개선할 근거를 정리한다. 분석만 하며 매매 설정은 절대 바꾸지 않는다.

- analyze_week(trades, week_start): 승률·실현손익·손익비·종목별·시간대별·청산 사유별·
  보유 시간 통계와 개선 힌트
- build_report_markdown(...): 파일 저장용 리포트(지난주와 비교 포함)
- maybe_generate_weekly_report(...): 매주 월요일 아침(기본 08:00 KST) 지난주 리포트를
  data/reports/에 저장하고 Slack으로 요약을 보낸다. 같은 주는 한 번만 만든다.
"""

import logging
import os
import sqlite3
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Dict, Iterable, List, Optional

KST = timezone(timedelta(hours=9))

# 청산 사유 코드 → 사람이 읽는 이름 (exit_policy·전략의 exit_code/사유 문구 기준)
EXIT_LABELS = {
    "stop_loss": "손절",
    "gap_stop": "갭 손절",
    "trailing_stop": "트레일링 스탑",
    "breakeven_stop": "본전 스탑",
    "take_profit": "목표가 익절",
    "time_stop": "시간 손절",
    "time_profit": "시간 경과 익절",
    "timeout_profit": "시간 경과 익절",
}
STOP_CODES = {"stop_loss", "gap_stop", "trailing_stop", "breakeven_stop"}


# ── 데이터 읽기 ───────────────────────────────────────────────────────────────
def _parse_ts(value) -> Optional[datetime]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    text = str(value).strip().replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(text[:26], fmt)
        except ValueError:
            continue
    return None


def load_trades(db_path: str, since: Optional[datetime] = None) -> List[dict]:
    """trades 테이블을 시간순 dict 목록으로 읽는다. 파일이 없거나 오류면 빈 목록."""
    if not os.path.exists(db_path):
        return []
    try:
        with sqlite3.connect(db_path) as conn:
            conn.row_factory = sqlite3.Row
            cols = {r[1] for r in conn.execute("PRAGMA table_info(trades)")}
            reason_col = ", reason" if "reason" in cols else ""
            rows = conn.execute(
                f"SELECT timestamp, code, type, qty, price, profit{reason_col} FROM trades "
                f"ORDER BY timestamp ASC").fetchall()
    except Exception as e:  # noqa: BLE001
        logging.warning(f"⚠️ [주간 분석] 거래 기록 읽기 실패: {e}")
        return []
    out = []
    for r in rows:
        ts = _parse_ts(r["timestamp"])
        if ts is None:
            continue
        if since is not None and ts < since:
            continue
        out.append({
            "timestamp": ts,
            "code": str(r["code"] or ""),
            "type": str(r["type"] or "").upper(),
            "qty": int(r["qty"] or 0),
            "price": float(r["price"] or 0),
            "profit": float(r["profit"] or 0),
            "reason": (r["reason"] if reason_col else None) or "",
        })
    return out


# ── 주 계산 ──────────────────────────────────────────────────────────────────
def week_start_of(day) -> datetime:
    """day가 속한 주의 월요일 00:00 (naive, KST 기준 시각)."""
    if isinstance(day, datetime):
        day = day.date()
    monday = day - timedelta(days=day.weekday())
    return datetime(monday.year, monday.month, monday.day)


def week_label(week_start: datetime) -> str:
    iso = week_start.isocalendar()
    end = week_start + timedelta(days=6)
    return f"{iso[0]}-W{iso[1]:02d} ({week_start:%m/%d}~{end:%m/%d})"


def week_key(week_start: datetime) -> str:
    iso = week_start.isocalendar()
    return f"{iso[0]}-W{iso[1]:02d}"


def _round_trips(trades: Iterable[dict]) -> List[dict]:
    """매수→매도를 종목별 FIFO로 짝지어 청산 1건마다 보유 시간·진입 시각을 붙인다.

    매도 기록의 profit(봇이 기록한 비용 차감 순손익)을 손익으로 쓴다. 짝이 없는 매도
    (계좌 동기화로 들어온 종목 등)는 보유 시간·진입 시각 없이 포함한다.
    """
    open_buys: Dict[str, List[dict]] = defaultdict(list)
    trips = []
    for t in sorted(trades, key=lambda x: x["timestamp"]):
        if t["type"] == "BUY":
            open_buys[t["code"]].append(dict(t))
        elif t["type"] == "SELL":
            buy = open_buys[t["code"]].pop(0) if open_buys[t["code"]] else None
            hold_min = None
            if buy is not None:
                hold_min = (t["timestamp"] - buy["timestamp"]).total_seconds() / 60.0
            trips.append({
                "code": t["code"],
                "exit_time": t["timestamp"],
                "entry_time": buy["timestamp"] if buy else None,
                "entry_price": buy["price"] if buy else None,
                "exit_price": t["price"],
                "qty": t["qty"],
                "pnl": t["profit"],
                "hold_min": hold_min,
                "reason": t.get("reason") or "",
            })
    return trips


def _exit_bucket(reason: str) -> str:
    r = (reason or "").strip()
    if not r:
        return "기록 없음"
    if r in EXIT_LABELS:
        return EXIT_LABELS[r]
    for key, label in (("트레일링", "트레일링 스탑"), ("본전", "본전 스탑"), ("손절", "손절"),
                       ("익절", "익절"), ("장 마감", "장 마감 청산"), ("시간", "시간 청산")):
        if key in r:
            return label
    return r[:20]


def _group(trips: List[dict], keyfn) -> List[dict]:
    groups: Dict[str, List[dict]] = defaultdict(list)
    for t in trips:
        groups[keyfn(t)].append(t)
    rows = []
    for key, items in groups.items():
        wins = sum(1 for x in items if x["pnl"] > 0)
        rows.append({"key": key, "trades": len(items), "wins": wins,
                     "win_rate": wins / len(items) * 100 if items else 0.0,
                     "pnl": sum(x["pnl"] for x in items)})
    rows.sort(key=lambda r: r["pnl"])
    return rows


def analyze_week(trades: Iterable[dict], week_start: datetime) -> dict:
    """한 주(월 00:00 ~ 다음 월 00:00)에 청산된 매매를 분석한다."""
    week_end = week_start + timedelta(days=7)
    trades = list(trades)
    trips = [t for t in _round_trips(trades) if week_start <= t["exit_time"] < week_end]
    buys = [t for t in trades if t["type"] == "BUY" and week_start <= t["timestamp"] < week_end]
    wins = [t for t in trips if t["pnl"] > 0]
    losses = [t for t in trips if t["pnl"] <= 0]
    gross_win = sum(t["pnl"] for t in wins)
    gross_loss = -sum(t["pnl"] for t in losses)
    holds = [t["hold_min"] for t in trips if t["hold_min"] is not None]
    result = {
        "week_start": week_start,
        "label": week_label(week_start),
        "key": week_key(week_start),
        "buys": len(buys),
        "closed": len(trips),
        "wins": len(wins),
        "losses": len(losses),
        "win_rate": (len(wins) / len(trips) * 100) if trips else None,
        "pnl": sum(t["pnl"] for t in trips),
        "avg_win": (gross_win / len(wins)) if wins else None,
        "avg_loss": (-gross_loss / len(losses)) if losses else None,
        "profit_factor": (gross_win / gross_loss) if gross_loss > 0 else None,
        "avg_hold_min": (sum(holds) / len(holds)) if holds else None,
        "by_symbol": _group(trips, lambda t: t["code"]),
        "by_hour": _group([t for t in trips if t["entry_time"]],
                          lambda t: f"{t['entry_time'].hour:02d}시 진입"),
        "by_exit": _group(trips, lambda t: _exit_bucket(t["reason"])),
        "by_weekday": _group(trips, lambda t: "월화수목금토일"[t["exit_time"].weekday()]),
        "trips": trips,
    }
    result["hints"] = improvement_hints(result)
    return result


def improvement_hints(a: dict) -> List[str]:
    """분석 결과에서 로직 점검 포인트를 뽑는다(제안일 뿐, 자동 변경 없음)."""
    hints = []
    n = a["closed"]
    if n == 0:
        if a["buys"] == 0:
            hints.append("이번 주 신규 매수가 없었습니다. 시장 국면 필터(하락장 차단)나 진입 품질 필터가 "
                         "너무 엄격하지 않은지 로그의 '진입 스킵 요약'을 확인해 보세요.")
        return hints
    if n < 10:
        hints.append(f"청산 {n}건으로 표본이 적어 아래 판단은 참고용입니다. 최소 20~30건이 쌓인 뒤 판단하세요.")
    if a["avg_win"] is not None and a["avg_loss"] is not None and abs(a["avg_loss"]) > a["avg_win"]:
        hints.append(f"평균 손실({a['avg_loss']:+,.0f}원)이 평균 수익({a['avg_win']:+,.0f}원)보다 큽니다. "
                     "손절 폭(ATR 배수·최대 손절률)이나 익절 목표(손익비)를 점검하세요.")
    if a["win_rate"] is not None and a["win_rate"] < 40 and n >= 5:
        hints.append(f"승률 {a['win_rate']:.0f}%로 낮습니다. 진입 필터(VWAP 괴리·거래량 급증 밴드)와 "
                     "매수 시간대를 점검하세요.")
    quick_stops = [t for t in a["trips"] if t["hold_min"] is not None and t["hold_min"] <= 10
                   and t["pnl"] <= 0]
    if len(quick_stops) >= max(2, n // 3):
        hints.append(f"진입 10분 안에 손실 청산된 매매가 {len(quick_stops)}건입니다. 돌파 확인(연속 상승 틱 수, "
                     "돌파 임계값)을 강화하거나 장 초반 진입을 늦추는 것을 검토하세요.")
    exit_rows = {r["key"]: r for r in a["by_exit"]}
    if "장 마감 청산" in exit_rows and exit_rows["장 마감 청산"]["trades"] >= max(2, n // 2):
        hints.append("절반 이상이 장 마감 강제 청산으로 끝났습니다. 목표가가 너무 멀거나 매수 마감 시각이 "
                     "늦지 않은지 확인하세요.")
    worst = [r for r in a["by_symbol"] if r["pnl"] < 0 and r["trades"] >= 2]
    if worst:
        w = worst[0]
        hints.append(f"{w['key']} 종목에서 {w['trades']}건 {w['pnl']:+,.0f}원 손실이 났습니다. "
                     "유니버스에서 빼거나 쿨다운을 늘릴지 검토하세요.")
    bad_hours = [r for r in a["by_hour"] if r["trades"] >= 2 and r["win_rate"] == 0]
    if bad_hours:
        hints.append(f"{', '.join(r['key'] for r in bad_hours)} 매매가 모두 손실이었습니다. "
                     "해당 시간대 진입을 줄이는 것을 검토하세요.")
    if a["profit_factor"] is not None and a["profit_factor"] >= 1.5 and n >= 10:
        hints.append(f"손익비(Profit Factor) {a['profit_factor']:.2f}로 양호합니다. 현재 설정을 유지하며 "
                     "표본을 더 쌓아 보세요.")
    return hints


# ── 출력 ─────────────────────────────────────────────────────────────────────
def _fmt_won(v) -> str:
    return "—" if v is None else f"{v:+,.0f}원"


def _fmt_pct(v) -> str:
    return "—" if v is None else f"{v:.1f}%"


def _delta(cur, prev, unit="원") -> str:
    if cur is None or prev is None:
        return ""
    d = cur - prev
    return f" (지난주 대비 {d:+,.0f}{unit})" if unit == "원" else f" (지난주 대비 {d:+.1f}{unit})"


def build_report_markdown(cur: dict, prev: Optional[dict] = None, code_names: Optional[dict] = None) -> str:
    names = code_names or {}
    p = prev or {}
    pf = "—" if cur["profit_factor"] is None else f"{cur['profit_factor']:.2f}"
    hold = "—" if cur["avg_hold_min"] is None else f"{cur['avg_hold_min']:.0f}분"
    lines = [
        f"# 주간 자동매매 분석 · {cur['label']}",
        "",
        f"- 청산 {cur['closed']}건 (수익 {cur['wins']} / 손실 {cur['losses']}), 신규 매수 {cur['buys']}건",
        f"- 승률 {_fmt_pct(cur['win_rate'])}" + (_delta(cur['win_rate'], p.get('win_rate'), '%p') if prev else ""),
        f"- 실현 손익 {_fmt_won(cur['pnl'])}" + (_delta(cur['pnl'], p.get('pnl')) if prev else ""),
        f"- 평균 수익 {_fmt_won(cur['avg_win'])} · 평균 손실 {_fmt_won(cur['avg_loss'])} · 손익비 {pf}",
        f"- 평균 보유 {hold}",
        "",
        "## 개선 힌트",
    ]
    lines += [f"- {h}" for h in cur["hints"]] or ["- 특이사항 없음"]
    for title, key in (("종목별", "by_symbol"), ("진입 시간대별", "by_hour"), ("청산 사유별", "by_exit")):
        rows = cur[key]
        if not rows:
            continue
        lines += ["", f"## {title}", "", "| 구분 | 건수 | 승률 | 손익 |", "|---|---:|---:|---:|"]
        for r in rows:
            label = r["key"]
            if key == "by_symbol" and names.get(label):
                label = f"{names[label]}({label})"
            lines.append(f"| {label} | {r['trades']} | {r['win_rate']:.0f}% | {r['pnl']:+,.0f}원 |")
    lines += ["", "_분석 결과만 정리하며 매매 설정은 자동으로 바꾸지 않습니다._", ""]
    return "\n".join(lines)


def build_slack_summary(cur: dict, prev: Optional[dict] = None) -> str:
    msg = (f"📊 주간 자동매매 분석 {cur['label']}\n"
           f"청산 {cur['closed']}건 · 승률 {_fmt_pct(cur['win_rate'])} · 실현 손익 {_fmt_won(cur['pnl'])}")
    if prev is not None:
        msg += f"\n지난주: 청산 {prev['closed']}건 · 실현 손익 {_fmt_won(prev['pnl'])}"
    if cur["hints"]:
        msg += "\n개선 힌트:\n" + "\n".join(f"• {h}" for h in cur["hints"][:3])
    msg += "\n자세한 내용은 대시보드 '주간 분석' 메뉴에서 볼 수 있습니다."
    return msg


def report_path(out_dir: str, week_start: datetime) -> str:
    return os.path.join(out_dir, f"weekly_{week_key(week_start)}.md")


def maybe_generate_weekly_report(db_path: str, out_dir: str = "data/reports", notifier=None,
                                 now: Optional[datetime] = None, run_hour: int = 8) -> Optional[str]:
    """월요일 run_hour시(KST) 이후, 지난주 리포트가 아직 없으면 만들어 저장하고 Slack으로 보낸다.

    봇이 월요일 아침에 꺼져 있었으면 그 주 안에 다음으로 실행될 때 만든다.
    만든 파일 경로를 반환하고, 만들 필요가 없거나 실패하면 None.
    """
    try:
        now = now or datetime.now(KST).replace(tzinfo=None)
        this_week = week_start_of(now)
        if now.weekday() == 0 and now.hour < run_hour:
            return None
        last_week = this_week - timedelta(days=7)
        path = report_path(out_dir, last_week)
        if os.path.exists(path):
            return None
        trades = load_trades(db_path, since=last_week - timedelta(days=21))
        cur = analyze_week(trades, last_week)
        prev = analyze_week(trades, last_week - timedelta(days=7))
        os.makedirs(out_dir, exist_ok=True)
        tmp = f"{path}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(build_report_markdown(cur, prev))
        os.replace(tmp, path)
        logging.info(f"📊 [주간 분석] {cur['label']} 리포트를 저장했습니다: {path}")
        if notifier is not None:
            try:
                notifier.send_message(build_slack_summary(cur, prev))
            except Exception as e:  # noqa: BLE001
                logging.warning(f"⚠️ [주간 분석] Slack 전송 실패: {e}")
        return path
    except Exception as e:  # noqa: BLE001 — 리포트 실패가 매매를 멈추면 안 된다
        logging.error(f"❌ [주간 분석] 리포트 생성 실패: {e}")
        return None
