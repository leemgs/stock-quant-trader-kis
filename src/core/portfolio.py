"""계좌 잔고 응답 파싱·보유 포지션 요약·수익 도전 진행률 계산 (대시보드/봇 공용).

KIS `fetch_balance()` 응답(output1: 보유 종목, output2: 계좌 종합)을 대시보드와
봇이 같은 형태로 해석하도록 순수 함수로 분리한다.
"""


def _to_float(value, default=None):
    if value is None:
        return default
    try:
        if isinstance(value, str):
            value = value.strip().replace(",", "")
            if value == "":
                return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _to_int(value, default=0):
    num = _to_float(value, None)
    if num is None:
        return default
    return int(round(num))


def _clean_price(value):
    """KRW 가격을 정수(원 단위)로 정리한다. 소수점이 있으면 반올림."""
    if value is None:
        return None
    return int(round(float(value)))


def parse_kis_balance_response(res):
    """KIS `fetch_balance()` 응답에서 예수금·총자산·보유 포지션을 추출한다.

    반환::
        {
          'cash': int | None,
          'total_assets': int | None,
          'positions': [
            {'code', 'name', 'qty', 'avg_price', 'current_price',
             'eval_pnl', 'pnl_pct', 'eval_amount'}, ...
          ]
        }
    응답이 실패(rt_cd != '0' 등)면 None.
    """
    if not isinstance(res, dict):
        return None
    if res.get("rt_cd") not in (None, "0"):
        return None

    output2 = res.get("output2") or []
    cash = None
    total_assets = None
    if output2:
        first = output2[0] or {}
        cash = _to_int(first.get("dnca_tot_amt"), 0)
        total_assets = _to_int(first.get("tot_evlu_amt"), cash)

    positions = []
    seen = set()
    for item in res.get("output1") or []:
        if not isinstance(item, dict):
            continue
        code = str(item.get("pdno") or "").strip()
        qty = _to_int(item.get("hldg_qty"), 0)
        if not code or qty <= 0 or code in seen:
            continue
        seen.add(code)

        avg_raw = _to_float(item.get("pchs_avg_pric"), 0.0) or 0.0
        avg_price = _clean_price(avg_raw) if avg_raw else 0
        current_price = _clean_price(_to_float(item.get("prpr"), None))
        eval_amt = _to_float(item.get("evlu_amt"), None)
        eval_pnl = _to_float(item.get("evlu_pfls_amt"), None)

        if current_price is None and eval_amt is not None and qty > 0:
            current_price = _clean_price(eval_amt / qty)
        if eval_pnl is None and current_price is not None:
            eval_pnl = (current_price - avg_price) * qty
        if eval_amt is None:
            eval_amt = (current_price if current_price is not None else avg_price) * qty

        cost_basis = avg_price * qty
        if eval_pnl is not None and cost_basis > 0:
            pnl_pct = eval_pnl / cost_basis * 100.0
        else:
            pnl_pct = _to_float(item.get("evlu_pfls_rt"), 0.0) or 0.0

        positions.append({
            "code": code,
            "name": str(item.get("prdt_name") or "").strip(),
            "qty": qty,
            "avg_price": avg_price,
            "current_price": current_price,
            "eval_pnl": int(round(eval_pnl)) if eval_pnl is not None else 0,
            "pnl_pct": float(pnl_pct),
            "eval_amount": int(round(eval_amt)) if eval_amt is not None else 0,
        })

    return {"cash": cash, "total_assets": total_assets, "positions": positions}


def normalize_position(raw):
    """캐시 파일 등에 저장된 포지션 항목을 대시보드 표시용으로 정규화한다."""
    if not isinstance(raw, dict):
        return None
    code = str(raw.get("code") or raw.get("pdno") or "").strip()
    qty = _to_int(raw.get("qty", raw.get("hldg_qty")), 0)
    if not code or qty <= 0:
        return None
    avg_price = _clean_price(_to_float(raw.get("avg_price", raw.get("buy_price")), 0.0)) or 0
    current_price = _clean_price(_to_float(raw.get("current_price", raw.get("prpr")), None))
    eval_pnl = _to_float(raw.get("eval_pnl"), None)
    eval_amount = _to_float(raw.get("eval_amount"), None)
    if eval_pnl is None and current_price is not None:
        eval_pnl = (current_price - avg_price) * qty
    if eval_amount is None:
        eval_amount = (current_price if current_price is not None else avg_price) * qty
    cost_basis = avg_price * qty
    if eval_pnl is not None and cost_basis > 0:
        pnl_pct = eval_pnl / cost_basis * 100.0
    else:
        pnl_pct = _to_float(raw.get("pnl_pct"), 0.0) or 0.0

    target_price = _clean_price(_to_float(raw.get("target_price"), None))
    stop_price = _clean_price(_to_float(raw.get("stop_price"), None))
    return {
        "code": code,
        "name": str(raw.get("name") or "").strip(),
        "qty": qty,
        "avg_price": avg_price,
        "current_price": current_price,
        "eval_pnl": int(round(eval_pnl)) if eval_pnl is not None else 0,
        "pnl_pct": float(pnl_pct),
        "eval_amount": int(round(eval_amount)) if eval_amount is not None else 0,
        "target_price": target_price,
        "stop_price": stop_price,
        "trail_stop": _clean_price(_to_float(raw.get("trail_stop"), None)),
        "plan_granularity": raw.get("plan_granularity") or (
            "bot" if raw.get("target_price") or raw.get("stop_price") else None),
    }


def normalize_positions(raw_positions):
    """포지션 목록을 정규화. None(알 수 없음)은 빈 리스트로 바꾸지 않고 None 유지."""
    if raw_positions is None:
        return None
    result = []
    for raw in raw_positions:
        item = normalize_position(raw)
        if item:
            result.append(item)
    return result


def summarize_positions(positions):
    """보유 포지션 목록의 합계 요약을 계산한다."""
    items = [p for p in (positions or []) if isinstance(p, dict)]
    cost_basis = sum(p.get("avg_price", 0) * p.get("qty", 0) for p in items)
    market_value = sum(
        p.get("eval_amount") if p.get("eval_amount") is not None
        else (p.get("current_price") or p.get("avg_price", 0)) * p.get("qty", 0)
        for p in items
    )
    eval_pnl = sum(p.get("eval_pnl", 0) or 0 for p in items)
    pnl_pct = (eval_pnl / cost_basis * 100.0) if cost_basis else 0.0
    return {
        "count": len(items),
        "cost_basis": int(round(cost_basis)),
        "market_value": int(round(market_value)),
        "eval_pnl": int(round(eval_pnl)),
        "pnl_pct": pnl_pct,
    }


def compute_goal_progress(current_assets, initial_seed, profit_goal):
    """수익 도전 진행률을 일관된 기준으로 계산한다.

    기준:
      - 운영 원금(initial_seed) → 목표 자산 = 운영 원금 + 목표 수익금(profit_goal)
      - 진행률 = (현재 총자산 - 운영 원금) / 목표 수익금 × 100
        (즉, 목표 수익금 중 현재까지 쌓인 자산 증가분의 비율)
      - 진행 바는 0~100%로 잘라(clamp) 표시하되, 진행률 원값은 음수도 그대로 둔다.
    """
    seed = float(initial_seed or 0)
    goal = float(profit_goal or 0)
    assets = float(current_assets or 0)
    target_assets = seed + goal
    asset_gain = assets - seed

    if goal > 0:
        progress_pct = asset_gain / goal * 100.0
    else:
        progress_pct = 100.0 if assets >= target_assets else 0.0
    bar_fraction = max(0.0, min(1.0, progress_pct / 100.0))
    asset_achievement_pct = (assets / target_assets * 100.0) if target_assets > 0 else 0.0
    achieved = target_assets > 0 and assets >= target_assets

    return {
        "initial_seed": seed,
        "profit_goal": goal,
        "target_assets": target_assets,
        "current_assets": assets,
        "asset_gain": asset_gain,
        "progress_pct": progress_pct,
        "bar_fraction": bar_fraction,
        "asset_achievement_pct": asset_achievement_pct,
        "remaining_profit": max(0.0, goal - asset_gain),
        "remaining_to_target_assets": max(0.0, target_assets - assets),
        "achieved": achieved,
    }
