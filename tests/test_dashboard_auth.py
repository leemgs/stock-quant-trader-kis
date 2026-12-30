import hashlib
import unittest

from src.core.dashboard_auth import check_access_code, expected_digest


class DashboardAuthTest(unittest.TestCase):
    def test_gate_off_when_not_configured(self):
        self.assertIsNone(expected_digest("", ""))
        self.assertTrue(check_access_code("", "", ""))

    def test_plain_code(self):
        self.assertTrue(check_access_code("abc123", "abc123", ""))
        self.assertFalse(check_access_code("wrong", "abc123", ""))
        self.assertFalse(check_access_code("", "abc123", ""))

    def test_sha256_code_takes_priority(self):
        digest = hashlib.sha256("s3cret".encode()).hexdigest()
        self.assertTrue(check_access_code("s3cret", "other", digest.upper()))
        self.assertFalse(check_access_code("other", "other", digest))


if __name__ == "__main__":
    unittest.main()


class SessionTokenTest(unittest.TestCase):
    def test_token_roundtrip_and_change(self):
        from src.core.dashboard_auth import check_session_token, session_token
        tok = session_token("abc123", "")
        self.assertTrue(check_session_token(tok, "abc123", ""))
        self.assertFalse(check_session_token(tok, "other", ""))
        self.assertFalse(check_session_token("", "abc123", ""))
        self.assertNotIn("abc123", tok)
        self.assertTrue(check_session_token(None, "", ""))
