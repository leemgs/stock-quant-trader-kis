import unittest
from datetime import datetime, timedelta, timezone

from src.core.market_session import (
    KST,
    format_market_status_title,
    get_market_status,
    is_us_dst,
    off_hours_key,
    off_hours_reason,
    us_eastern_time,
)


def _kst(year, month, day, hour, minute=0):
    return datetime(year, month, day, hour, minute, tzinfo=KST)


class WeekendDetectionTest(unittest.TestCase):
    """2026-12-19(토) 대시보드가 '평일'로 표시하던 버그 회귀 방지."""

    def test_saturday_is_reported_as_weekend_market_closed(self):
        status = get_market_status(_kst(2026, 12, 19, 13, 32))
        self.assertTrue(status["kr"]["is_weekend"])
        self.assertEqual(status["kr"]["status_label"], "주말 휴장")
        self.assertFalse(status["kr"]["bot_active"])
        self.assertFalse(status["kr"]["is_open"])
        # 2026-12-19 13:32 KST = 미국 동부 2026-12-18(금) 23:32 EST → 미국은 금요일 밤(장외)
        self.assertFalse(status["us"]["is_weekend"])
        self.assertEqual(status["us"]["status_label"], "장외")
        self.assertFalse(status["us"]["is_open"])
        self.assertFalse(status["any_trading"])

    def test_us_weekend_detected_in_eastern_time(self):
        # 2026-12-19 23:00 KST = 미국 동부 2026-12-19(토) 09:00 EST → 주말 휴장
        status = get_market_status(_kst(2026, 12, 19, 23, 0))
        self.assertTrue(status["us"]["is_weekend"])
        self.assertEqual(status["us"]["status_label"], "주말 휴장")
        self.assertFalse(status["us"]["is_open"])

    def test_title_shows_weekday_and_closed_reason(self):
        status = get_market_status(_kst(2026, 12, 19, 13, 32))
        title = format_market_status_title(status)
        self.assertIn("2026-12-19 13:32 (토)", title)
        self.assertIn("한국: 주말 휴장", title)
        self.assertIn("미국: 장외", title)
        self.assertNotIn("평일", title)

    def test_sunday_is_weekend(self):
        status = get_market_status(_kst(2026, 12, 20, 10, 0))
        self.assertEqual(status["kr"]["status_label"], "주말 휴장")
        self.assertEqual(status["kr"]["weekday_name"], "일")


class KoreaSessionTest(unittest.TestCase):
    def test_friday_regular_session_open(self):
        status = get_market_status(_kst(2026, 12, 18, 10, 0))
        self.assertTrue(status["kr"]["is_open"])
        self.assertTrue(status["kr"]["bot_active"])
        self.assertEqual(status["kr"]["status_label"], "정규장 운영")
        # 미국은 전날 20:00 EST — 장외
        self.assertFalse(status["us"]["is_open"])
        self.assertEqual(status["us"]["status_label"], "장외")
        self.assertTrue(status["any_trading"])

    def test_pre_open_and_closing_windows_match_bot(self):
        pre = get_market_status(_kst(2026, 12, 18, 8, 55))
        self.assertEqual(pre["kr"]["status_label"], "개장 준비")
        self.assertFalse(pre["kr"]["is_open"])
        self.assertTrue(pre["kr"]["bot_active"])

        closing = get_market_status(_kst(2026, 12, 18, 15, 32))
        self.assertEqual(closing["kr"]["status_label"], "마감 정리")
        self.assertTrue(closing["kr"]["bot_active"])

        after = get_market_status(_kst(2026, 12, 18, 15, 36))
        self.assertEqual(after["kr"]["status_label"], "장외")
        self.assertFalse(after["kr"]["bot_active"])

    def test_kr_holiday_closed_on_weekday(self):
        status = get_market_status(_kst(2026, 12, 25, 10, 0))
        self.assertTrue(status["kr"]["is_holiday"])
        self.assertEqual(status["kr"]["status_label"], "공휴일 휴장")
        self.assertFalse(status["kr"]["is_open"])
        self.assertFalse(status["kr"]["bot_active"])


class UsSessionTest(unittest.TestCase):
    def test_us_dst_boundaries_2026(self):
        # 2026 DST: 3/8 07:00 UTC 시작, 11/1 06:00 UTC 종료
        self.assertFalse(is_us_dst(datetime(2026, 3, 8, 6, 59, tzinfo=timezone.utc)))
        self.assertTrue(is_us_dst(datetime(2026, 3, 8, 7, 0, tzinfo=timezone.utc)))
        self.assertTrue(is_us_dst(datetime(2026, 11, 1, 5, 59, tzinfo=timezone.utc)))
        self.assertFalse(is_us_dst(datetime(2026, 11, 1, 6, 0, tzinfo=timezone.utc)))

    def test_us_summer_session_uses_edt(self):
        # 2026-07-15 23:00 KST = 10:00 EDT → 정규장
        status = get_market_status(_kst(2026, 7, 15, 23, 0))
        self.assertTrue(status["us"]["is_open"])
        self.assertEqual(status["us"]["eastern_now"].hour, 10)
        self.assertEqual(status["us"]["eastern_now"].utcoffset(), timedelta(hours=-4))
        # 한국은 금요일 아닌 수요일 밤 장외
        self.assertFalse(status["kr"]["is_open"])

    def test_us_winter_session_uses_est_not_fixed_utc_minus4(self):
        # 2026-12-18 00:30 KST = 2026-12-17 10:30 EST → 정규장
        status = get_market_status(_kst(2026, 12, 18, 0, 30))
        self.assertEqual(status["us"]["eastern_now"].utcoffset(), timedelta(hours=-5))
        self.assertEqual(status["us"]["eastern_now"].hour, 10)
        self.assertTrue(status["us"]["is_open"])

        # 2026-12-18 23:00 KST = 09:00 EST → 개장 전(장외)
        # (과거 UTC-4 고정 시절에는 10:00으로 잘못 계산되어 '장중'으로 표시됐다)
        pre = get_market_status(_kst(2026, 12, 18, 23, 0))
        self.assertEqual(pre["us"]["eastern_now"].hour, 9)
        self.assertFalse(pre["us"]["is_open"])
        self.assertEqual(pre["us"]["status_label"], "장외")

        # 2026-12-19 00:30 KST = 2026-12-18 10:30 EST → 정규장
        open_ = get_market_status(_kst(2026, 12, 19, 0, 30))
        self.assertTrue(open_["us"]["is_open"])
        self.assertEqual(open_["us"]["status_label"], "정규장 운영")

    def test_us_uses_eastern_date_for_holiday(self):
        # 2026-12-25 00:30 KST는 미국 현지 12-24(휴장 전일) 10:30 EST → 정상 개장
        christmas_eve_us = get_market_status(_kst(2026, 12, 25, 0, 30))
        self.assertFalse(christmas_eve_us["us"]["is_holiday"])
        self.assertTrue(christmas_eve_us["us"]["is_open"])

        # 2026-12-25 23:30 KST는 미국 현지 12-25(크리스마스) 09:30 EST → 휴장
        christmas_us = get_market_status(_kst(2026, 12, 25, 23, 30))
        self.assertTrue(christmas_us["us"]["is_holiday"])
        self.assertEqual(christmas_us["us"]["status_label"], "공휴일 휴장")
        self.assertFalse(christmas_us["us"]["is_open"])

    def test_good_friday_closed(self):
        # 2026-04-03(성금요일, NYSE 휴장) 23:30 KST = 09:30 EDT
        status = get_market_status(_kst(2026, 4, 3, 23, 30))
        self.assertTrue(status["us"]["is_holiday"])
        self.assertFalse(status["us"]["is_open"])

    def test_us_eastern_time_conversion(self):
        utc = datetime(2026, 12, 17, 15, 30, tzinfo=timezone.utc)  # 10:30 EST
        eastern = us_eastern_time(utc)
        self.assertEqual((eastern.hour, eastern.minute), (10, 30))
        self.assertEqual(eastern.utcoffset(), timedelta(hours=-5))


class OffHoursLogKeyTest(unittest.TestCase):
    def test_same_reason_same_day_has_same_key(self):
        s1 = get_market_status(_kst(2026, 12, 19, 13, 32))
        s2 = get_market_status(_kst(2026, 12, 19, 13, 33))
        self.assertEqual(off_hours_key(s1), off_hours_key(s2))
        self.assertEqual(off_hours_reason(s1), "주말")

    def test_key_changes_by_date_or_reason(self):
        sat = get_market_status(_kst(2026, 12, 19, 13, 32))
        sun = get_market_status(_kst(2026, 12, 20, 13, 32))
        holiday = get_market_status(_kst(2026, 12, 25, 10, 0))
        evening = get_market_status(_kst(2026, 12, 18, 18, 0))
        self.assertNotEqual(off_hours_key(sat), off_hours_key(sun))
        self.assertEqual(off_hours_reason(holiday), "공휴일")
        self.assertEqual(off_hours_reason(evening), "장외 시간")
        self.assertNotEqual(off_hours_key(holiday), off_hours_key(evening))


if __name__ == "__main__":
    unittest.main()
