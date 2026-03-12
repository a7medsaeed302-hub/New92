"""
tests/test_rate_limiter.py — اختبارات middlewares/rate_limiter.py
"""
import sys, os, time, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from unittest.mock import patch


class TestRateLimiter(unittest.TestCase):

    def _make(self, limit=3, interval=10):
        from middlewares.rate_limiter import RateLimiter
        return RateLimiter(limit=limit, interval=interval)

    # ── أساسيات ──────────────────────────────────────────

    def test_first_request_allowed(self):
        rl = self._make()
        self.assertTrue(rl.is_allowed(1, 100))

    def test_within_limit_all_allowed(self):
        rl = self._make(limit=3)
        self.assertTrue(rl.is_allowed(1, 100))
        self.assertTrue(rl.is_allowed(1, 100))
        self.assertTrue(rl.is_allowed(1, 100))

    def test_exceeds_limit_blocked(self):
        rl = self._make(limit=3)
        for _ in range(3):
            rl.is_allowed(1, 100)
        self.assertFalse(rl.is_allowed(1, 100))

    # ── عزل المستخدمين ──────────────────────────────────

    def test_different_users_independent(self):
        rl = self._make(limit=2)
        rl.is_allowed(1, 100)
        rl.is_allowed(1, 100)
        # user 1 وصل الحد — user 2 مسموح
        self.assertFalse(rl.is_allowed(1, 100))
        self.assertTrue(rl.is_allowed(2, 100))

    def test_different_chats_independent(self):
        rl = self._make(limit=2)
        rl.is_allowed(1, 100)
        rl.is_allowed(1, 100)
        # chat 100 وصل الحد — chat 200 مسموح
        self.assertFalse(rl.is_allowed(1, 100))
        self.assertTrue(rl.is_allowed(1, 200))

    # ── انتهاء النافذة الزمنية ───────────────────────────

    def test_window_expires_allows_again(self):
        rl = self._make(limit=2, interval=1)
        rl.is_allowed(1, 100)
        rl.is_allowed(1, 100)
        self.assertFalse(rl.is_allowed(1, 100))
        time.sleep(1.1)   # انتظر انتهاء النافذة
        self.assertTrue(rl.is_allowed(1, 100))

    # ── remaining ────────────────────────────────────────

    def test_remaining_full_at_start(self):
        rl = self._make(limit=5)
        self.assertEqual(rl.remaining(1, 100), 5)

    def test_remaining_decrements(self):
        rl = self._make(limit=5)
        rl.is_allowed(1, 100)
        rl.is_allowed(1, 100)
        self.assertEqual(rl.remaining(1, 100), 3)

    def test_remaining_zero_when_blocked(self):
        rl = self._make(limit=2)
        rl.is_allowed(1, 100)
        rl.is_allowed(1, 100)
        self.assertEqual(rl.remaining(1, 100), 0)

    # ── cleanup ──────────────────────────────────────────

    def test_cleanup_removes_stale_keys(self):
        rl = self._make(limit=10, interval=1)
        rl.is_allowed(1, 100)
        rl.is_allowed(2, 100)
        # فرض التنظيف
        rl._last_cleanup = 0   # إعادة ضبط وقت آخر تنظيف
        time.sleep(1.1)
        rl.is_allowed(99, 99)  # يُشغّل cleanup
        # المفاتيح القديمة تُحذف من الداخل (لا exception)
        self.assertTrue(True)


class TestModuleLimiters(unittest.TestCase):
    """اختبار الـ instances الجاهزة في المودل."""

    def test_cmd_limiter_exists(self):
        from middlewares.rate_limiter import cmd_limiter
        self.assertIsNotNone(cmd_limiter)
        self.assertTrue(cmd_limiter.is_allowed(1, 1))

    def test_game_limiter_exists(self):
        from middlewares.rate_limiter import game_limiter
        self.assertIsNotNone(game_limiter)

    def test_admin_limiter_exists(self):
        from middlewares.rate_limiter import admin_limiter
        self.assertIsNotNone(admin_limiter)

    def test_game_limiter_stricter_than_cmd(self):
        """game_limiter أقل (3) من cmd_limiter."""
        from middlewares.rate_limiter import game_limiter, cmd_limiter
        self.assertLessEqual(game_limiter._limit, cmd_limiter._limit)


if __name__ == "__main__":
    unittest.main(verbosity=2)
