import threading
import time
import unittest

from src.core.bg_cache import BackgroundCache, singleton


class BackgroundCacheTest(unittest.TestCase):
    def test_returns_old_value_immediately_while_refreshing(self):
        bg = BackgroundCache()
        bg.get("k", lambda: 1, ttl=60, wait=1.0)
        self.assertEqual(bg.peek("k"), 1)
        gate = threading.Event()

        def slow():
            gate.wait(2)
            return 2

        start = time.time()
        value, _ = bg.get("k", slow, ttl=0, wait=5.0)  # 오래된 값 → 기다리지 않음
        self.assertEqual(value, 1)
        self.assertLess(time.time() - start, 0.5)
        gate.set()
        for _ in range(50):
            if bg.peek("k") == 2:
                break
            time.sleep(0.02)
        self.assertEqual(bg.peek("k"), 2)

    def test_first_call_waits_at_most_wait_seconds(self):
        bg = BackgroundCache()
        start = time.time()
        value, _ = bg.get("slow", lambda: time.sleep(1.0) or "x", ttl=60, wait=0.2)
        self.assertIsNone(value)
        self.assertLess(time.time() - start, 0.6)

    def test_failure_is_not_retried_immediately(self):
        bg = BackgroundCache()
        calls = []

        def boom():
            calls.append(1)
            raise RuntimeError("down")

        bg.get("e", boom, ttl=60, wait=1.0, retry_after=60)
        bg.get("e", boom, ttl=60, wait=1.0, retry_after=60)
        self.assertEqual(len(calls), 1)
        self.assertIn("down", bg.last_error("e"))

    def test_singleton_skips_none(self):
        made = []
        self.assertIsNone(singleton(("t", 1), lambda: made.append(1)))
        self.assertEqual(singleton(("t", 1), lambda: "obj"), "obj")
        self.assertEqual(singleton(("t", 1), lambda: "other"), "obj")


if __name__ == "__main__":
    unittest.main()
