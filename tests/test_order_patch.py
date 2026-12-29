import json
import unittest
from unittest import mock

from src.broker import kis_api


class _FakeApi:
    """mojito KoreaInvestment 인스턴스에서 create_order가 쓰는 속성만 흉내낸다."""

    def __init__(self, mock_mode=False):
        self.base_url = "https://openapi.koreainvestment.com:9443"
        self.mock = mock_mode
        self.acc_no_prefix = "73334504"
        self.acc_no_postfix = "01"
        self.access_token = "Bearer test-token"
        self.api_key = "key"
        self.api_secret = "secret"
        self.token_reissued = 0

    def issue_access_token(self):
        self.token_reissued += 1

    def issue_hashkey(self, data):  # pragma: no cover - 호출되면 테스트 실패
        raise AssertionError("폐지된 hashkey API를 호출하면 안 된다")


def _resp(payload):
    r = mock.Mock()
    r.json.return_value = payload
    return r


class HashkeyRemovalTest(unittest.TestCase):
    """KIS가 폐지한 hashkey(EGW00318)를 더 이상 쓰지 않는지."""

    def test_order_succeeds_without_hashkey(self):
        api = _FakeApi()
        with mock.patch.object(kis_api.requests, "post",
                               return_value=_resp({"rt_cd": "0", "msg1": "주문 전송 완료"})) as post:
            res = kis_api.patched_create_order(api, "buy", "035720", 0, 1, "01")

        self.assertEqual(res["rt_cd"], "0")
        headers = post.call_args.kwargs["headers"]
        self.assertNotIn("hashkey", headers, "폐지된 hashkey 헤더를 보내면 안 된다")
        self.assertEqual(headers["custtype"], "P")

    def test_issue_hashkey_is_never_called(self):
        api = _FakeApi()
        with mock.patch.object(kis_api.requests, "post", return_value=_resp({"rt_cd": "0"})):
            kis_api.patched_create_order(api, "sell", "035720", 0, 1, "01")
        # _FakeApi.issue_hashkey가 호출되면 AssertionError로 실패한다.

    def test_order_payload_fields(self):
        api = _FakeApi()
        with mock.patch.object(kis_api.requests, "post",
                               return_value=_resp({"rt_cd": "0"})) as post:
            kis_api.patched_create_order(api, "buy", "035720", 0, 3, "01")
        body = json.loads(post.call_args.kwargs["data"])
        self.assertEqual(body["PDNO"], "035720")
        self.assertEqual(body["ORD_QTY"], "3")
        self.assertEqual(body["ORD_DVSN"], "01")
        self.assertEqual(body["ORD_UNPR"], "0", "시장가 주문의 단가는 0")

    def test_limit_order_uses_price(self):
        api = _FakeApi()
        with mock.patch.object(kis_api.requests, "post",
                               return_value=_resp({"rt_cd": "0"})) as post:
            kis_api.patched_create_order(api, "buy", "035720", 29000, 1, "00")
        body = json.loads(post.call_args.kwargs["data"])
        self.assertEqual(body["ORD_UNPR"], "29000")


class TrIdTest(unittest.TestCase):
    """실전/모의 × 매수/매도 거래ID 매핑."""

    def _tr_id(self, side, mock_mode):
        api = _FakeApi(mock_mode=mock_mode)
        with mock.patch.object(kis_api.requests, "post",
                               return_value=_resp({"rt_cd": "0"})) as post:
            kis_api.patched_create_order(api, side, "035720", 0, 1, "01")
        return post.call_args.kwargs["headers"]["tr_id"]

    def test_real_buy(self):
        self.assertEqual(self._tr_id("buy", False), "TTTC0802U")

    def test_real_sell(self):
        self.assertEqual(self._tr_id("sell", False), "TTTC0801U")

    def test_mock_buy(self):
        self.assertEqual(self._tr_id("buy", True), "VTTC0802U")

    def test_mock_sell(self):
        self.assertEqual(self._tr_id("sell", True), "VTTC0801U")


class RetrySafetyTest(unittest.TestCase):
    """주문은 이중 체결 위험이 있으므로 모호한 실패에 재시도하지 않는다."""

    def test_network_error_is_not_retried(self):
        api = _FakeApi()
        with mock.patch.object(kis_api.requests, "post",
                               side_effect=OSError("timed out")) as post:
            res = kis_api.patched_create_order(api, "buy", "035720", 0, 1, "01")
        self.assertEqual(res["rt_cd"], "9")
        self.assertEqual(post.call_count, 1, "타임아웃은 주문 접수 여부가 불확실하므로 재시도 금지")
        self.assertTrue(res.get("order_unknown"), "호출부가 재매수하지 않도록 접수 불명을 표시해야 한다")

    def test_business_error_is_not_marked_unknown(self):
        api = _FakeApi()
        err = {"rt_cd": "1", "msg_cd": "APBK0013", "msg1": "주문가능금액을 초과 했습니다"}
        with mock.patch.object(kis_api.requests, "post", return_value=_resp(err)):
            res = kis_api.patched_create_order(api, "buy", "035720", 0, 1, "01")
        self.assertFalse(res.get("order_unknown", False))

    def test_retry_after_token_refresh_timeout_is_unknown(self):
        api = _FakeApi()
        side = [_resp({"rt_cd": "1", "msg_cd": "EGW00123", "msg1": "만료된 token 입니다"}),
                OSError("timed out")]
        with mock.patch.object(kis_api.requests, "post", side_effect=side):
            with mock.patch.object(kis_api.os.path, "exists", return_value=False):
                res = kis_api.patched_create_order(api, "buy", "035720", 0, 1, "01")
        self.assertEqual(res["rt_cd"], "9")
        self.assertTrue(res.get("order_unknown"))

    def test_business_error_is_not_retried(self):
        api = _FakeApi()
        err = {"rt_cd": "1", "msg_cd": "APBK0013", "msg1": "주문가능금액을 초과 했습니다"}
        with mock.patch.object(kis_api.requests, "post", return_value=_resp(err)) as post:
            res = kis_api.patched_create_order(api, "buy", "035720", 0, 1, "01")
        self.assertEqual(res["msg_cd"], "APBK0013")
        self.assertEqual(post.call_count, 1)

    def test_expired_token_is_retried_exactly_once(self):
        api = _FakeApi()
        responses = [_resp({"rt_cd": "1", "msg_cd": "EGW00123", "msg1": "만료된 token 입니다"}),
                     _resp({"rt_cd": "0", "msg1": "주문 전송 완료"})]
        with mock.patch.object(kis_api.requests, "post", side_effect=responses) as post:
            with mock.patch.object(kis_api.os.path, "exists", return_value=False):
                res = kis_api.patched_create_order(api, "buy", "035720", 0, 1, "01")
        self.assertEqual(res["rt_cd"], "0")
        self.assertEqual(post.call_count, 2)
        self.assertEqual(api.token_reissued, 1)

    def test_non_dict_response_is_reported_as_failure(self):
        api = _FakeApi()
        with mock.patch.object(kis_api.requests, "post", return_value=_resp("<html>503</html>")):
            res = kis_api.patched_create_order(api, "buy", "035720", 0, 1, "01")
        self.assertEqual(res["rt_cd"], "9")
        self.assertTrue(res.get("order_unknown"))


class IssueTokenTest(unittest.TestCase):
    """토큰 발급: 타임아웃 지정, 발급 제한 응답에서 KeyError 대신 명확한 오류."""

    def _run_in_tmp(self, fn):
        import os
        import tempfile
        cwd = os.getcwd()
        with tempfile.TemporaryDirectory() as d:
            os.chdir(d)
            try:
                return fn(d)
            finally:
                os.chdir(cwd)

    def test_success_sets_token_and_writes_file_with_timeout(self):
        import os
        import pickle
        api = _FakeApi()

        def run(d):
            payload = {"access_token": "abc", "expires_in": 86400, "token_type": "Bearer"}
            with mock.patch.object(kis_api.requests, "post", return_value=_resp(payload)) as post:
                kis_api.patched_issue_access_token(api)
            self.assertIsNotNone(post.call_args.kwargs.get("timeout"))
            with open(os.path.join(d, "token.dat"), "rb") as f:
                saved = pickle.load(f)
            self.assertEqual(saved["access_token"], "abc")
            self.assertIn("timestamp", saved)
            self.assertFalse(os.path.exists(os.path.join(d, "token.dat.tmp")))

        self._run_in_tmp(run)
        self.assertEqual(api.access_token, "Bearer abc")

    def test_rate_limited_response_raises_runtime_error(self):
        api = _FakeApi()
        err = {"error_code": "EGW00133", "error_description": "접근토큰 발급 잠시 후 다시 시도하세요(1분당 1회)"}

        def run(d):
            with mock.patch.object(kis_api.requests, "post", return_value=_resp(err)):
                with self.assertRaises(RuntimeError):
                    kis_api.patched_issue_access_token(api)

        self._run_in_tmp(run)
        self.assertEqual(api.access_token, "Bearer test-token")


class PatchRegistrationTest(unittest.TestCase):
    def test_mojito_create_order_is_patched(self):
        import mojito
        self.assertIs(mojito.KoreaInvestment.create_order, kis_api.patched_create_order)
        self.assertIs(mojito.KoreaInvestment.issue_access_token, kis_api.patched_issue_access_token)


if __name__ == "__main__":
    unittest.main()
