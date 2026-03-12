"""
╔══════════════════════════════════════════════════════════╗
║         utils/profiler.py — قياس الأداء                  ║
║                                                          ║
║  استخدام:                                                ║
║    @profile                                              ║
║    async def check_message(update, context): ...         ║
║                                                          ║
║  ثم اطلب التقرير:                                        ║
║    /بروفايل  (أمر للمالك فقط)                           ║
╚══════════════════════════════════════════════════════════╝
"""

from __future__ import annotations

import functools
import logging
import time
from collections import defaultdict
from dataclasses import dataclass, field

logger = logging.getLogger("profiler")


# ══════════════════════════════════════════════════════════
#  Data
# ══════════════════════════════════════════════════════════

@dataclass
class _Stats:
    calls   : int   = 0
    total_ms: float = 0.0
    max_ms  : float = 0.0
    slow    : int   = 0       # عدد المرات أبطأ من SLOW_THRESHOLD

    @property
    def avg_ms(self) -> float:
        return self.total_ms / self.calls if self.calls else 0.0


_registry: dict[str, _Stats] = defaultdict(_Stats)
SLOW_THRESHOLD_MS = 100   # لوج تحذير لو أبطأ من 100ms
ENABLED = True            # يمكن تعطيله في production


# ══════════════════════════════════════════════════════════
#  Decorator
# ══════════════════════════════════════════════════════════

def profile(fn):
    """
    Decorator يقيس وقت تنفيذ أي async function.
    لا يؤثر على السلوك — فقط يجمع إحصائيات.
    """
    if not ENABLED:
        return fn   # zero overhead لو معطّل

    @functools.wraps(fn)
    async def wrapper(*args, **kwargs):
        start   = time.perf_counter()
        result  = await fn(*args, **kwargs)
        elapsed = (time.perf_counter() - start) * 1000   # ms

        # تحديث الإحصائيات
        stats          = _registry[fn.__qualname__]
        stats.calls   += 1
        stats.total_ms += elapsed
        stats.max_ms   = max(stats.max_ms, elapsed)

        if elapsed > SLOW_THRESHOLD_MS:
            stats.slow += 1
            logger.warning(f"🐢 SLOW [{fn.__qualname__}] {elapsed:.0f}ms")

        return result

    return wrapper


# ══════════════════════════════════════════════════════════
#  تقرير
# ══════════════════════════════════════════════════════════

def get_report() -> str:
    """تقرير نصي مرتب حسب متوسط الوقت تنازلياً."""
    if not _registry:
        return "📊 لا توجد بيانات بعد."

    lines = ["📊 *تقرير الأداء*\n━━━━━━━━━━━━━━━━━━"]
    sorted_stats = sorted(
        _registry.items(),
        key=lambda x: x[1].avg_ms,
        reverse=True,
    )
    for name, s in sorted_stats:
        slow_tag = f" ⚠️ ({s.slow} بطيء)" if s.slow else ""
        lines.append(
            f"`{name}`\n"
            f"  avg={s.avg_ms:.0f}ms  max={s.max_ms:.0f}ms  calls={s.calls}{slow_tag}"
        )
    return "\n".join(lines)


def reset() -> None:
    """مسح كل الإحصائيات."""
    _registry.clear()
