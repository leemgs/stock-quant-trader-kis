import unittest

from src.core.market_regime import BEAR, BULL, NEUTRAL, MarketRegimeFilter


# ── 테스트용 일봉 종가 시리즈 ────────────────────────────────────────────────
# 20일 이평선과 당일 등락률만으로 국면이 결정되므로, 두 값을 의도대로 만드는
# 최소 길이(22개)의 시리즈를 사용한다.
BULL_SERIES = [100.0] * 20 + [105.0, 106.0]      # 이평선 위 + 당일 +0.95%
NEUTRAL_SERIES = [100.0] * 20 + [106.0, 105.0]   # 이평선 위 + 당일 -0.94% (급락 아님)
BEAR_BELOW_MA = [110.0] * 20 + [100.0, 99.0]     # 이평선 하회
BEAR_CRASH = [100.0] * 20 + [120.0, 117.0]       # 이평선 위이나 당일 -2.50% 급락


class _StubFilter(MarketRegimeFilter):
    """네트워크 호출 없이 지정한 종가 시리즈를 돌려주는 테스트용 필터."""

    def __init__(self, series_by_symbol, **kwargs):
        super().__init__(indices=list(series_by_symbol.keys()), **kwargs)
        self._series = series_by_symbol
        self.fetch_calls = 0

    def _fetch_closes(self, symbol):
        self.fetch_calls += 1
        return self._series.get(symbol)


def _make(kr=BULL_SERIES, us=BULL_SERIES, **kwargs):
    """한국(코스피·코스닥)과 미국(S&P500·나스닥)에 같은 시리즈를 주는 헬퍼."""
    return _StubFilter(
        {"^KS11": kr, "^KQ11": kr, "^GSPC": us, "^IXIC": us}, **kwargs
    )


class IndexStateTest(unittest.TestCase):
    """지수 단위 3상태 판정."""

    def test_above_ma_and_rising_is_bull(self):
        f = _make()
        self.assertEqual(f._evaluate_index("^KS11")[0], BULL)

    def test_above_ma_but_falling_is_neutral(self):
        f = _make(kr=NEUTRAL_SERIES)
        self.assertEqual(f._evaluate_index("^KS11")[0], NEUTRAL)

    def test_below_ma_is_bear(self):
        f = _make(kr=BEAR_BELOW_MA)
        self.assertEqual(f._evaluate_index("^KS11")[0], BEAR)

    def test_acute_crash_is_bear_even_above_ma(self):
        f = _make(kr=BEAR_CRASH)
        state, reason = f._evaluate_index("^KS11")
        self.assertEqual(state, BEAR)
        self.assertIn("급락", reason)

    def test_missing_data_returns_none(self):
        f = _StubFilter({"^KS11": None})
        self.assertIsNone(f._evaluate_index("^KS11")[0])


class CountryAggregationTest(unittest.TestCase):
    """한 국가 안의 여러 지수 종합 — 하나라도 하락이면 그 나라는 하락."""

    def test_one_bear_index_makes_country_bear(self):
        f = _StubFilter({
            "^KS11": BULL_SERIES,       # 코스피 상승
            "^KQ11": BEAR_BELOW_MA,     # 코스닥 하락
            "^GSPC": BULL_SERIES,
            "^IXIC": BULL_SERIES,
        })
        blocked, reason, detail = f.evaluate_detail()
        self.assertEqual(detail["KR"]["state"], BEAR)
        self.assertEqual(detail["US"]["state"], BULL)
        self.assertTrue(blocked)

    def test_mixed_bull_and_neutral_makes_country_neutral(self):
        f = _StubFilter({"^KS11": BULL_SERIES, "^KQ11": NEUTRAL_SERIES})
        _, _, detail = f.evaluate_detail()
        self.assertEqual(detail["KR"]["state"], NEUTRAL)


class CountryPolicyTest(unittest.TestCase):
    """국가 간 종합 정책 — 기본은 '한 나라라도 하락이면 차단'."""

    def test_both_bull_allows_buy(self):
        blocked, reason = _make().evaluate()
        self.assertFalse(blocked)
        self.assertIn("매수 허용", reason)

    def test_korea_bear_blocks_buy(self):
        blocked, reason = _make(kr=BEAR_BELOW_MA).evaluate()
        self.assertTrue(blocked)
        self.assertIn("한국", reason)

    def test_us_bear_blocks_buy(self):
        """미국 지수가 실제로 게이트에 반영되는지 — 이번 재정비의 핵심."""
        blocked, reason = _make(us=BEAR_BELOW_MA).evaluate()
        self.assertTrue(blocked)
        self.assertIn("미국", reason)

    def test_both_bear_blocks_buy(self):
        blocked, _ = _make(kr=BEAR_BELOW_MA, us=BEAR_CRASH).evaluate()
        self.assertTrue(blocked)

    def test_all_policy_needs_every_country_bear(self):
        # policy=all + not_bear: 한국만 하락이면 아직 차단하지 않는다.
        f = _make(kr=BEAR_BELOW_MA, country_policy="all", entry_mode="not_bear")
        self.assertFalse(f.evaluate()[0])

        f2 = _make(kr=BEAR_BELOW_MA, us=BEAR_BELOW_MA,
                   country_policy="all", entry_mode="not_bear")
        self.assertTrue(f2.evaluate()[0])


class EntryModeTest(unittest.TestCase):
    """진입 조건 — bull_only는 중립장에서도 매수를 막는다."""

    def test_bull_only_blocks_neutral_market(self):
        blocked, reason = _make(kr=NEUTRAL_SERIES).evaluate()
        self.assertTrue(blocked)
        self.assertIn("상승세 미확인", reason)

    def test_not_bear_allows_neutral_market(self):
        blocked, _ = _make(kr=NEUTRAL_SERIES, entry_mode="not_bear").evaluate()
        self.assertFalse(blocked)

    def test_not_bear_still_blocks_bear_market(self):
        blocked, _ = _make(kr=BEAR_BELOW_MA, entry_mode="not_bear").evaluate()
        self.assertTrue(blocked)

    def test_invalid_entry_mode_falls_back_to_bull_only(self):
        f = _make(entry_mode="nonsense")
        self.assertEqual(f.entry_mode, "bull_only")


class FailOpenAndCacheTest(unittest.TestCase):
    def test_fail_open_when_no_index_data(self):
        """지수를 하나도 못 읽으면 매매를 전면 중단하지 않고 통과시킨다."""
        f = _StubFilter({"^KS11": None, "^GSPC": None})
        blocked, reason = f.evaluate()
        self.assertFalse(blocked)
        self.assertIn("fail-open", reason)

    def test_reuses_last_good_result_when_data_disappears(self):
        f = _make(kr=BEAR_BELOW_MA)
        self.assertTrue(f.evaluate()[0])
        # 이후 조회가 전부 실패해도 직전 판정(차단)을 유지한다.
        f._series = {k: None for k in f._series}
        self.assertTrue(f.evaluate(force=True)[0])

    def test_result_is_cached_within_ttl(self):
        f = _make(cache_ttl=300)
        f.evaluate()
        calls_after_first = f.fetch_calls
        f.evaluate()
        self.assertEqual(f.fetch_calls, calls_after_first)

    def test_force_bypasses_cache(self):
        f = _make(cache_ttl=300)
        f.evaluate()
        calls_after_first = f.fetch_calls
        f.evaluate(force=True)
        self.assertGreater(f.fetch_calls, calls_after_first)


class BackwardCompatTest(unittest.TestCase):
    def test_aggregation_is_inherited_when_country_policy_absent(self):
        f = _make(aggregation="all", country_policy=None)
        self.assertEqual(f.country_policy, "all")

    def test_country_policy_overrides_legacy_aggregation(self):
        f = _make(aggregation="all", country_policy="any")
        self.assertEqual(f.country_policy, "any")

    def test_is_bear_market_alias_matches_evaluate(self):
        f = _make(kr=BEAR_BELOW_MA)
        self.assertEqual(f.is_bear_market(), f.evaluate()[0])


if __name__ == "__main__":
    unittest.main()
