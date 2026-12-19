"""한국(KRX)·미국(NYSE) 시장 개장·휴장 판정 공용 유틸리티.

대시보드(`src/monitor/dashboard.py`)와 자동매매 봇(`extreme_growth_strategy.py`,
`main.py`)이 **같은 기준**으로 주말·공휴일·개장 시간을 판정하도록 한곳에 모은다.

과거 대시보드는 공휴일 여부만 확인하고 요일(주말)을 확인하지 않아, 토요일에도
"한국:평일, 미국:평일"로 표시하는 버그가 있었다. 또한 미국 동부 시간을 항상
UTC-4(EDT)로 고정해 표준시(EST, UTC-5) 기간에는 1시간 어긋났다.

이 모듈은 다음을 정확히 계산한다.
  - 한국 시장: KST 기준 요일 + KRX 휴장일(공휴일·시장 휴장일)
  - 미국 시장: 미국 동부 시간(서머타임 자동 적용) 기준 요일 + NYSE 휴장일
  - 봇 가동 시간: 한국 08:50~15:35 KST (기존 봇 루프와 동일)
"""

from datetime import date, datetime, time, timedelta, timezone

import holidays

KST = timezone(timedelta(hours=9))
UTC = timezone.utc

DAY_NAMES_KO = ("월", "화", "수", "목", "금", "토", "일")

# 한국 시장(봇) 시간 경계 — 분(minute of day)
KR_BOT_START_MIN = 8 * 60 + 50   # 08:50 개장 준비 시작
KR_OPEN_MIN = 9 * 60             # 09:00 정규장 시작
KR_CLOSE_MIN = 15 * 60 + 30      # 15:30 정규장 종료
KR_BOT_END_MIN = 15 * 60 + 35    # 15:35 봇 루프 종료(마감 정리 포함)

# 미국 정규장 시간 경계 (미국 동부 현지 시각 기준)
US_OPEN_MIN = 9 * 60 + 30       # 09:30 ET
US_CLOSE_MIN = 16 * 60           # 16:00 ET

# KRX(한국거래소)는 국가 공휴일 외에 자체 휴장일이 있다.
# holidays >= 0.30의 XKRX 달력이 있으면 그것을 쓰고, 구버전(0.28 등)에서는
# 국가 공휴일 달력에 아래 KRX 전용 휴장일을 보완한다. (2026년 XKRX 기준)
_KRX_SPECIAL_CLOSURES = {
    date(2026, 6, 3): "지방선거일",
    date(2026, 7, 17): "제헌절",
    date(2026, 12, 31): "연말 휴장일",
}

_KR_HOLIDAY_CACHE = {}
_US_HOLIDAY_CACHE = {}


def _as_aware(now):
    """now를 timezone-aware datetime으로 정규화한다. naive 값은 KST로 간주."""
    if now is None:
        return datetime.now(UTC)
    if now.tzinfo is None:
        return now.replace(tzinfo=KST)
    return now


def _minutes(dt):
    return dt.hour * 60 + dt.minute


# ── 미국 서머타임(DST) 계산 ────────────────────────────────────────────────
def _nth_weekday_of_month(year, month, weekday, n):
    """year-month의 n번째 weekday(월=0)."""
    first = date(year, month, 1)
    offset = (weekday - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _us_dst_bounds_utc(year):
    """미국 DST 시작/종료 시각(UTC). 2007년 이후 규칙: 3월 둘째 일요일 ~ 11월 첫째 일요일."""
    start_local = datetime.combine(_nth_weekday_of_month(year, 3, 6, 2), time(2, 0))
    end_local = datetime.combine(_nth_weekday_of_month(year, 11, 6, 1), time(2, 0))
    # 시작은 표준시(UTC-5), 종료는 서머타임(UTC-4) 기준 현지 02:00
    start_utc = start_local.replace(tzinfo=UTC) + timedelta(hours=5)
    end_utc = end_local.replace(tzinfo=UTC) + timedelta(hours=4)
    return start_utc, end_utc


def is_us_dst(utc_dt):
    """UTC 시각이 미국 서머타임(EDT) 기간인지 반환."""
    if utc_dt.tzinfo is None:
        utc_dt = utc_dt.replace(tzinfo=UTC)
    utc_dt = utc_dt.astimezone(UTC)
    start_utc, end_utc = _us_dst_bounds_utc(utc_dt.year)
    return start_utc <= utc_dt < end_utc


def us_eastern_time(now=None):
    """미국 동부 현지 시각(EDT/EST 자동 적용)을 반환."""
    aware = _as_aware(now).astimezone(UTC)
    offset_hours = -4 if is_us_dst(aware) else -5
    return aware.astimezone(timezone(timedelta(hours=offset_hours)))


# ── 휴장일 달력 ─────────────────────────────────────────────────────────────
def _load_calendar(financial_code, country_code, years):
    """금융시장 전용 달력(있으면) → 없으면 국가 공휴일 달력."""
    fin_fn = getattr(holidays, "financial_holidays", None)
    if callable(fin_fn):
        try:
            return fin_fn(financial_code, years=years)
        except Exception:
            pass
    try:
        return holidays.country_holidays(country_code, years=years)
    except Exception:
        try:
            return holidays.CountryHoliday(country_code, years=years)
        except Exception:
            return None


def kr_holidays(year):
    """한국(KRX) 휴장일 달력. 연도별 캐시."""
    if year not in _KR_HOLIDAY_CACHE:
        _KR_HOLIDAY_CACHE[year] = _load_calendar("XKRX", "KR", [year])
    return _KR_HOLIDAY_CACHE[year]


def us_holidays(year):
    """미국(NYSE) 휴장일 달력. 연도별 캐시."""
    if year not in _US_HOLIDAY_CACHE:
        _US_HOLIDAY_CACHE[year] = _load_calendar("XNYS", "US", [year])
    return _US_HOLIDAY_CACHE[year]


def _easter_date(year):
    """그레고리력 부활절 날짜(알고리즘, 외부 의존성 없음)."""
    a = year % 19
    b = year // 100
    c = year % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return date(year, month, day)


def _us_fallback_holiday(d):
    """XNYS 달력이 없을 때 미국 연방 공휴일 달력에서 NYSE 휴장일을 근사한다."""
    cal = _load_calendar("__none__", "US", [d.year])
    name = None
    if cal is not None:
        try:
            name = cal.get(d)
        except Exception:
            name = None
    if d == _easter_date(d.year) - timedelta(days=2):
        return "Good Friday"
    if d.year >= 2022 and d.month == 6 and d.day == 19:
        return "Juneteenth"
    # 연방 공휴일이지만 NYSE는 정상 개장하는 날
    if name and any(key in str(name) for key in ("Columbus", "Veterans")):
        return None
    return name


def kr_holiday_name(d):
    """한국 휴장일이면 이름, 아니면 None."""
    cal = kr_holidays(d.year)
    name = None
    if cal is not None:
        try:
            name = cal.get(d)
        except Exception:
            name = None
    if not name:
        name = _KRX_SPECIAL_CLOSURES.get(d)
    return name or None


def us_holiday_name(d):
    """미국(NYSE) 휴장일이면 이름, 아니면 None."""
    cal = us_holidays(d.year)
    if cal is not None:
        try:
            return cal.get(d) or None
        except Exception:
            pass
    return _us_fallback_holiday(d)


def is_kr_holiday(d):
    return kr_holiday_name(d) is not None


def is_us_holiday(d):
    return us_holiday_name(d) is not None


# ── 시장 상태 ──────────────────────────────────────────────────────────────
def get_market_status(now=None):
    """주어진 시각(기본: 현재)의 한국·미국 시장 상태를 반환한다.

    반환 dict::

        {
          'now_kst': datetime(KST),
          'kr': {date, weekday, weekday_name, is_weekend, is_holiday,
                 holiday_name, is_open, bot_active, status_label, session},
          'us': {date, weekday, weekday_name, is_weekend, is_holiday,
                 holiday_name, is_open, status_label, session, eastern_now},
          'any_trading': bool,   # 한국 봇 가동 또는 미국 정규장 중 하나라도 열림
        }
    """
    aware = _as_aware(now)
    now_kst = aware.astimezone(KST)
    kr_date = now_kst.date()
    kr_weekday = kr_date.weekday()
    kr_weekend = kr_weekday >= 5
    kr_hol = kr_holiday_name(kr_date)
    kr_m = _minutes(now_kst)

    if kr_weekend:
        kr_session = "weekend"
        kr_label = "주말 휴장"
    elif kr_hol:
        kr_session = "holiday"
        kr_label = "공휴일 휴장"
    elif KR_OPEN_MIN <= kr_m < KR_CLOSE_MIN:
        kr_session = "open"
        kr_label = "정규장 운영"
    elif KR_BOT_START_MIN <= kr_m < KR_OPEN_MIN:
        kr_session = "pre_open"
        kr_label = "개장 준비"
    elif KR_CLOSE_MIN <= kr_m <= KR_BOT_END_MIN:
        kr_session = "closing"
        kr_label = "마감 정리"
    else:
        kr_session = "closed"
        kr_label = "장외"

    kr_is_open = kr_session == "open"
    kr_bot_active = (not kr_weekend and not kr_hol
                     and KR_BOT_START_MIN <= kr_m <= KR_BOT_END_MIN)

    eastern = us_eastern_time(aware)
    us_date = eastern.date()
    us_weekday = us_date.weekday()
    us_weekend = us_weekday >= 5
    us_hol = us_holiday_name(us_date)
    us_m = _minutes(eastern)

    if us_weekend:
        us_session = "weekend"
        us_label = "주말 휴장"
    elif us_hol:
        us_session = "holiday"
        us_label = "공휴일 휴장"
    elif US_OPEN_MIN <= us_m < US_CLOSE_MIN:
        us_session = "open"
        us_label = "정규장 운영"
    else:
        us_session = "closed"
        us_label = "장외"

    us_is_open = us_session == "open"

    return {
        "now_kst": now_kst,
        "kr": {
            "date": kr_date,
            "weekday": kr_weekday,
            "weekday_name": DAY_NAMES_KO[kr_weekday],
            "is_weekend": kr_weekend,
            "is_holiday": bool(kr_hol) and not kr_weekend,
            "holiday_name": kr_hol,
            "is_open": kr_is_open,
            "bot_active": kr_bot_active,
            "status_label": kr_label,
            "session": kr_session,
        },
        "us": {
            "date": us_date,
            "weekday": us_weekday,
            "weekday_name": DAY_NAMES_KO[us_weekday],
            "is_weekend": us_weekend,
            "is_holiday": bool(us_hol) and not us_weekend,
            "holiday_name": us_hol,
            "is_open": us_is_open,
            "status_label": us_label,
            "session": us_session,
            "eastern_now": eastern,
        },
        "any_trading": kr_bot_active or us_is_open,
    }


def format_market_status_title(status=None):
    """대시보드 거래 시간 안내(expander) 제목용 문자열.

    예) ``⏰ 2026-12-19 13:33 (토) · 한국: 주말 휴장 · 미국: 주말 휴장 ℹ️``
    """
    s = status or get_market_status()
    kr = s["kr"]
    us = s["us"]
    return (
        f"⏰ {s['now_kst'].strftime('%Y-%m-%d %H:%M')} ({kr['weekday_name']}) · "
        f"한국: {kr['status_label']} · 미국: {us['status_label']} ℹ️"
    )


def off_hours_reason(status=None):
    """한국 장외 대기 사유(사람이 읽는 짧은 문구)."""
    s = status or get_market_status()
    kr = s["kr"]
    if kr["is_weekend"]:
        return "주말"
    if kr["is_holiday"]:
        return "공휴일"
    return "장외 시간"


def off_hours_key(status=None):
    """장외 대기 로그 스팸을 막기 위한 상태 키(날짜+사유).

    같은 날 같은 사유로는 한 번만 로그를 남기게 한다. 날짜가 바뀌거나
    (주말→평일 등) 사유가 바뀌면 새 키가 되어 다시 한 번 기록된다.
    """
    s = status or get_market_status()
    kr = s["kr"]
    return f"{kr['date'].strftime('%Y-%m-%d')}:{off_hours_reason(s)}"
