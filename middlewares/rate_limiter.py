"""
╔══════════════════════════════════════════════════════════╗
║         middlewares/rate_limiter.py                      ║
║  حماية الأوامر من السبام — Token Bucket Algorithm       ║
║  • O(1) per check using deque + monotonic clock          ║
║  • Thread-safe بدون global lock على مستوى البوت         ║
║  • Auto-cleanup كل 5 دقائق للـ keys القديمة             ║
╚══════════════════════════════════════════════════════════╝
"""

from __future__ import annotations

import time
from collections import defaultdict, deque
from threading import Lock
from typing import NamedTuple

from config import cfg

# ══════════════════════════════════════════════════════════
#  Types
# ══════════════════════════════════════════════════════════

class RateKey(NamedTuple):
    user_id: int
    chat_id: int


# ══════════════════════════════════════════════════════════
#  RateLimiter — قابل للإعادة للأوامر المختلفة
# ══════════════════════════════════════════════════════════

class RateLimiter:
    """
    Sliding-window rate limiter.
    limit=5, interval=10 → مسموح بـ 5 أوامر كل 10 ثواني.
    """

    __slots__ = ("_limit", "_interval", "_buckets", "_lock", "_last_cleanup")

    def __init__(self, limit: int, interval: int) -> None:
        self._limit    = limit
        self._interval = interval
        self._buckets: dict[RateKey, deque[float]] = defaultdict(deque)
        self._lock     = Lock()
        self._last_cleanup = time.monotonic()

    def is_allowed(self, user_id: int, chat_id: int) -> bool:
        """
        True  → الطلب مسموح
        False → تجاوز الحد — يجب رفض الطلب
        """
        key = RateKey(user_id, chat_id)
        now = time.monotonic()

        with self._lock:
            self._maybe_cleanup(now)

            dq    = self._buckets[key]
            cutoff = now - self._interval

            # حذف الطوابع المنتهية من اليسار (الأقدم)
            while dq and dq[0] < cutoff:
                dq.popleft()

            if len(dq) >= self._limit:
                return False   # تجاوز الحد

            dq.append(now)
            return True

    def remaining(self, user_id: int, chat_id: int) -> int:
        """كم طلب متبقي في النافذة الحالية."""
        key = RateKey(user_id, chat_id)
        now = time.monotonic()
        with self._lock:
            dq     = self._buckets.get(key)
            if not dq:
                return self._limit
            cutoff = now - self._interval
            active = sum(1 for t in dq if t >= cutoff)
            return max(0, self._limit - active)

    def _maybe_cleanup(self, now: float) -> None:
        """تنظيف الـ keys الخاملة كل 5 دقائق (يُستدعى تحت الـ lock)."""
        if now - self._last_cleanup < 300:
            return
        self._last_cleanup = now
        cutoff = now - self._interval
        stale  = [k for k, dq in self._buckets.items() if not dq or dq[-1] < cutoff]
        for k in stale:
            del self._buckets[k]


# ══════════════════════════════════════════════════════════
#  Instances — واحد لكل نوع استخدام
# ══════════════════════════════════════════════════════════

# أوامر المستخدمين العامة
cmd_limiter = RateLimiter(
    limit    = cfg.cmd_rate_limit,
    interval = cfg.cmd_rate_interval,
)

# أوامر الألعاب (أكثر تساهلاً)
game_limiter = RateLimiter(limit=3, interval=15)

# أوامر الإدارة (أكثر صرامة)
admin_limiter = RateLimiter(limit=10, interval=30)
