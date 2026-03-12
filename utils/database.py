"""
╔══════════════════════════════════════════════════════════╗
║          utils/database.py — قاعدة البيانات             ║
║  • Connection Pool  4 اتصالات دائمة                     ║
║  • Async Executor   كل DB call في thread منفصل          ║
║  • Full Cache       إعدادات + كلمات (TTL 5 دق)          ║
║  • Batch Stats      تحديث الإحصائيات كل 30 ثانية        ║
║  • Game Scores      نظام نقاط + Leaderboard              ║
╚══════════════════════════════════════════════════════════╝
"""

from __future__ import annotations

import asyncio
import logging
import queue
import sqlite3
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from functools import partial
from typing import Any

from config import cfg

logger = logging.getLogger(__name__)


# ══════════════════════════════════════════════════════════
#  Connection Pool — اتصالات دائمة لا تُفتح/تُغلق
# ══════════════════════════════════════════════════════════

_pool: queue.Queue[sqlite3.Connection] = queue.Queue(maxsize=cfg.db_pool)
_pool_ready = False
_pool_lock  = threading.Lock()


def _make_connection() -> sqlite3.Connection:
    """اتصال SQLite محسَّن — PRAGMA تُضبط مرة واحدة فقط."""
    conn = sqlite3.connect(cfg.db_path, check_same_thread=False, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.executescript("""
        PRAGMA journal_mode   = WAL;
        PRAGMA synchronous    = NORMAL;
        PRAGMA cache_size     = -20000;
        PRAGMA foreign_keys   = ON;
        PRAGMA temp_store     = MEMORY;
        PRAGMA mmap_size      = 134217728;
        PRAGMA busy_timeout   = 5000;
    """)
    return conn


def _init_pool() -> None:
    global _pool_ready
    with _pool_lock:
        if _pool_ready:
            return
        for _ in range(cfg.db_pool):
            _pool.put(_make_connection())
        _pool_ready = True
        logger.info(f"✅ DB pool ready ({cfg.db_pool} connections) → {cfg.db_path}")


@contextmanager
def get_db():
    """
    استعارة اتصال من الـ pool.
    يُعاد تلقائياً بعد الانتهاء، حتى لو حدث exception.
    """
    conn = _pool.get(timeout=10)
    try:
        yield conn
        conn.commit()
    except Exception as exc:
        try:
            conn.rollback()
        except Exception:
            pass
        logger.error(f"DB error (rolled back): {exc}")
        # استبدل الاتصال التالف
        try:
            conn.close()
        except Exception:
            pass
        conn = _make_connection()
        raise
    finally:
        _pool.put(conn)


# ══════════════════════════════════════════════════════════
#  Async Executor — كل DB call في thread منفصل
# ══════════════════════════════════════════════════════════

_executor: ThreadPoolExecutor | None = None


def _get_executor() -> ThreadPoolExecutor:
    global _executor
    if _executor is None:
        _executor = ThreadPoolExecutor(
            max_workers = cfg.db_pool,
            thread_name_prefix = "db-worker",
        )
    return _executor


async def _run(fn, *args) -> Any:
    """تشغيل دالة synchronous في thread منفصل — لا يحجب event loop."""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(_get_executor(), partial(fn, *args))


# ══════════════════════════════════════════════════════════
#  Cache Layer — TTL-based, thread-safe
# ══════════════════════════════════════════════════════════

_CacheVal = tuple  # (value, timestamp)

_cache      : dict[str, _CacheVal] = {}
_cache_lock = threading.Lock()
_TTL        = cfg.cache_ttl


def _get(key: str) -> tuple[Any, bool]:
    with _cache_lock:
        entry = _cache.get(key)
        if entry and time.monotonic() - entry[1] < _TTL:
            return entry[0], True
    return None, False


def _set(key: str, value: Any) -> None:
    with _cache_lock:
        _cache[key] = (value, time.monotonic())


def _del(key: str) -> None:
    """مسح أي مفتاح يبدأ بـ key (prefix delete)."""
    with _cache_lock:
        stale = [k for k in _cache if k.startswith(key)]
        for k in stale:
            del _cache[k]


# ══════════════════════════════════════════════════════════
#  Batch Stats — تجميع عدادات الرسائل في الذاكرة
#  يُفلَّش لـ DB كل 30 ثانية بدلاً من كل رسالة
# ══════════════════════════════════════════════════════════

_stats_buffer : dict[tuple[int, int], int] = defaultdict(int)
_stats_lock   = threading.Lock()


def increment_message_count(user_id: int, chat_id: int) -> None:
    """Fire-and-forget — لا await، لا DB write فوري."""
    with _stats_lock:
        _stats_buffer[(user_id, chat_id)] += 1


def flush_stats() -> None:
    """
    كتابة كل العدادات المتراكمة لـ DB دفعة واحدة.
    يُستدعى من job كل 30 ثانية.
    """
    with _stats_lock:
        if not _stats_buffer:
            return
        snapshot = dict(_stats_buffer)
        _stats_buffer.clear()

    try:
        with get_db() as conn:
            conn.executemany("""
                INSERT INTO member_stats (user_id, chat_id, message_count, last_seen)
                VALUES (?, ?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(user_id, chat_id) DO UPDATE SET
                    message_count = message_count + excluded.message_count,
                    last_seen     = CURRENT_TIMESTAMP
            """, [(uid, cid, cnt) for (uid, cid), cnt in snapshot.items()])
        logger.debug(f"Stats flushed: {len(snapshot)} rows")
    except Exception as exc:
        logger.error(f"flush_stats error: {exc}")
        # أعِد البيانات للـ buffer لو فشل الـ flush
        with _stats_lock:
            for k, v in snapshot.items():
                _stats_buffer[k] += v


# ══════════════════════════════════════════════════════════
#  Init
# ══════════════════════════════════════════════════════════

def init_database() -> None:
    """يُستدعى مرة واحدة عند بدء التشغيل."""
    from utils.migrations import run_migrations
    _init_pool()
    run_migrations()


# ══════════════════════════════════════════════════════════
#  التحذيرات
# ══════════════════════════════════════════════════════════

def get_warnings(user_id: int, chat_id: int) -> int:
    with get_db() as conn:
        row = conn.execute(
            "SELECT count FROM warnings WHERE user_id=? AND chat_id=?",
            (user_id, chat_id),
        ).fetchone()
    return row["count"] if row else 0


def add_warning(user_id: int, chat_id: int, reason: str) -> int:
    with get_db() as conn:
        conn.execute("""
            INSERT INTO warnings (user_id, chat_id, count, reason)
            VALUES (?, ?, 1, ?)
            ON CONFLICT(user_id, chat_id) DO UPDATE
            SET count=count+1, reason=?, updated_at=CURRENT_TIMESTAMP
        """, (user_id, chat_id, reason, reason))
        row = conn.execute(
            "SELECT count FROM warnings WHERE user_id=? AND chat_id=?",
            (user_id, chat_id),
        ).fetchone()
    log_violation(user_id, chat_id, reason, "warning")
    return row["count"] if row else 1


def reset_warnings(user_id: int, chat_id: int) -> None:
    with get_db() as conn:
        conn.execute(
            "DELETE FROM warnings WHERE user_id=? AND chat_id=?",
            (user_id, chat_id),
        )


async def async_add_warning(user_id: int, chat_id: int, reason: str) -> int:
    return await _run(add_warning, user_id, chat_id, reason)


async def async_reset_warnings(user_id: int, chat_id: int) -> None:
    await _run(reset_warnings, user_id, chat_id)


# ══════════════════════════════════════════════════════════
#  إعدادات الجروب — قراءة bulk مع كاش
# ══════════════════════════════════════════════════════════

_VALID_SETTINGS = frozenset({
    "welcome_enabled", "antilink_enabled", "antispam_enabled",
    "antiword_enabled", "quran_enabled", "quran_chat_id",
    "chat_locked", "cas_enabled", "mediaflood_enabled",
    "captcha_enabled",
})

_DEFAULTS: dict[str, Any] = {
    "welcome_enabled":    True,
    "antilink_enabled":   True,
    "antispam_enabled":   True,
    "antiword_enabled":   True,
    "quran_enabled":      True,
    "chat_locked":        False,
    "cas_enabled":        True,
    "mediaflood_enabled": True,
    "captcha_enabled":    False,
    "quran_chat_id":      None,
}


def get_chat_settings(chat_id: int) -> dict[str, Any]:
    """قراءة واحدة تُعيد كل الإعدادات — نتيجتها في الكاش."""
    ck = f"bulk:{chat_id}"
    val, hit = _get(ck)
    if hit:
        return val

    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM group_settings WHERE chat_id=?", (chat_id,)
        ).fetchone()

    result = dict(_DEFAULTS)
    if row:
        for key in _VALID_SETTINGS:
            if key in row.keys():
                db_val = row[key]
                if db_val is not None:
                    result[key] = bool(db_val) if key != "quran_chat_id" else db_val

    _set(ck, result)
    return result


async def async_get_chat_settings(chat_id: int) -> dict[str, Any]:
    ck = f"bulk:{chat_id}"
    val, hit = _get(ck)
    if hit:
        return val
    return await _run(get_chat_settings, chat_id)


def get_setting(chat_id: int, key: str) -> Any:
    return get_chat_settings(chat_id).get(key, _DEFAULTS.get(key))


def update_setting(chat_id: int, key: str, value: Any) -> None:
    if key not in _VALID_SETTINGS:
        logger.warning(f"Invalid setting key: {key}")
        return
    with get_db() as conn:
        conn.execute(f"""
            INSERT INTO group_settings (chat_id, {key})
            VALUES (?, ?)
            ON CONFLICT(chat_id) DO UPDATE
            SET {key}=?, updated_at=CURRENT_TIMESTAMP
        """, (chat_id, value, value))
    _del(f"bulk:{chat_id}")


def set_chat_lock(chat_id: int, locked: bool) -> None:
    update_setting(chat_id, "chat_locked", locked)


def is_chat_locked(chat_id: int) -> bool:
    return bool(get_setting(chat_id, "chat_locked"))


# ══════════════════════════════════════════════════════════
#  الكلمات المحظورة — مع كاش + Pattern Cache
# ══════════════════════════════════════════════════════════

_pattern_cache: dict[int, tuple] = {}   # chat_id → (pattern, words_hash)


def get_banned_words(chat_id: int) -> list[str]:
    ck = f"bw:{chat_id}"
    val, hit = _get(ck)
    if hit:
        return val
    with get_db() as conn:
        rows = conn.execute(
            "SELECT word FROM banned_words WHERE chat_id=? ORDER BY word",
            (chat_id,),
        ).fetchall()
    words = [r["word"] for r in rows]
    _set(ck, words)
    return words


async def async_get_banned_words(chat_id: int) -> list[str]:
    ck = f"bw:{chat_id}"
    val, hit = _get(ck)
    if hit:
        return val
    return await _run(get_banned_words, chat_id)


def add_banned_word(chat_id: int, word: str) -> bool:
    try:
        with get_db() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO banned_words (chat_id, word) VALUES (?, ?)",
                (chat_id, word.lower().strip()),
            )
        _del(f"bw:{chat_id}")
        _pattern_cache.pop(chat_id, None)
        return True
    except Exception:
        return False


def remove_banned_word(chat_id: int, word: str) -> bool:
    with get_db() as conn:
        c = conn.execute(
            "DELETE FROM banned_words WHERE chat_id=? AND word=?",
            (chat_id, word.lower().strip()),
        )
        ok = c.rowcount > 0
    if ok:
        _del(f"bw:{chat_id}")
        _pattern_cache.pop(chat_id, None)
    return ok


# ══════════════════════════════════════════════════════════
#  القرآن
# ══════════════════════════════════════════════════════════

def set_quran_chat(chat_id: int) -> None:
    with get_db() as conn:
        conn.execute("""
            INSERT INTO group_settings (chat_id, quran_chat_id, quran_enabled)
            VALUES (?, ?, 1)
            ON CONFLICT(chat_id) DO UPDATE
            SET quran_chat_id=?, quran_enabled=1
        """, (chat_id, chat_id, chat_id))
    _del(f"bulk:{chat_id}")


def get_quran_chats() -> list[int]:
    with get_db() as conn:
        rows = conn.execute(
            "SELECT chat_id FROM group_settings "
            "WHERE quran_enabled=1 AND quran_chat_id IS NOT NULL"
        ).fetchall()
    return [r["chat_id"] for r in rows]


# ══════════════════════════════════════════════════════════
#  الألعاب — active game في DB
# ══════════════════════════════════════════════════════════

def set_active_game(chat_id: int, game_type: str,
                    question: str, answer: str) -> None:
    with get_db() as conn:
        conn.execute("""
            INSERT INTO active_games (chat_id, game_type, question, answer)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(chat_id) DO UPDATE SET
                game_type=?, question=?, answer=?,
                started_at=CURRENT_TIMESTAMP
        """, (chat_id, game_type, question, answer,
              game_type, question, answer))


def get_active_game(chat_id: int) -> dict | None:
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM active_games WHERE chat_id=?", (chat_id,)
        ).fetchone()
    return dict(row) if row else None


def clear_active_game(chat_id: int) -> None:
    with get_db() as conn:
        conn.execute("DELETE FROM active_games WHERE chat_id=?", (chat_id,))


# ══════════════════════════════════════════════════════════
#  Game Scores — نظام نقاط + Leaderboard
# ══════════════════════════════════════════════════════════

def add_game_win(user_id: int, chat_id: int, username: str) -> int:
    """يُضيف فوز ويُعيد إجمالي الانتصارات."""
    with get_db() as conn:
        conn.execute("""
            INSERT INTO game_scores (user_id, chat_id, username, wins, last_win)
            VALUES (?, ?, ?, 1, CURRENT_TIMESTAMP)
            ON CONFLICT(user_id, chat_id) DO UPDATE SET
                wins     = wins + 1,
                username = excluded.username,
                last_win = CURRENT_TIMESTAMP
        """, (user_id, chat_id, username))
        row = conn.execute(
            "SELECT wins FROM game_scores WHERE user_id=? AND chat_id=?",
            (user_id, chat_id),
        ).fetchone()
    return row["wins"] if row else 1


def get_top_players(chat_id: int, limit: int = 5) -> list[dict]:
    with get_db() as conn:
        rows = conn.execute("""
            SELECT user_id, username, wins, last_win
            FROM game_scores
            WHERE chat_id=?
            ORDER BY wins DESC
            LIMIT ?
        """, (chat_id, limit)).fetchall()
    return [dict(r) for r in rows]


def get_player_rank(user_id: int, chat_id: int) -> tuple[int, int]:
    """(rank, wins) — rank=0 يعني لم يلعب بعد."""
    with get_db() as conn:
        row = conn.execute(
            "SELECT wins FROM game_scores WHERE user_id=? AND chat_id=?",
            (user_id, chat_id),
        ).fetchone()
        if not row:
            return 0, 0
        rank_row = conn.execute("""
            SELECT COUNT(*)+1 AS rank
            FROM game_scores
            WHERE chat_id=? AND wins > ?
        """, (chat_id, row["wins"])).fetchone()
    return (rank_row["rank"] if rank_row else 0), row["wins"]


# ══════════════════════════════════════════════════════════
#  إحصائيات الأعضاء
# ══════════════════════════════════════════════════════════

def get_top_members(chat_id: int, limit: int = 5) -> list[dict]:
    with get_db() as conn:
        rows = conn.execute("""
            SELECT user_id, message_count
            FROM member_stats
            WHERE chat_id=?
            ORDER BY message_count DESC
            LIMIT ?
        """, (chat_id, limit)).fetchall()
    return [dict(r) for r in rows]


def get_member_stats(user_id: int, chat_id: int) -> dict | None:
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM member_stats WHERE user_id=? AND chat_id=?",
            (user_id, chat_id),
        ).fetchone()
    return dict(row) if row else None


# ══════════════════════════════════════════════════════════
#  سجل المخالفات
# ══════════════════════════════════════════════════════════

def log_violation(user_id: int, chat_id: int,
                  reason: str, action: str) -> None:
    try:
        with get_db() as conn:
            conn.execute(
                "INSERT INTO violation_log (user_id, chat_id, reason, action) "
                "VALUES (?, ?, ?, ?)",
                (user_id, chat_id, reason, action),
            )
    except Exception as exc:
        logger.debug(f"log_violation: {exc}")


def get_violation_history(user_id: int, chat_id: int,
                          limit: int = 10) -> list[dict]:
    with get_db() as conn:
        rows = conn.execute("""
            SELECT reason, action, created_at
            FROM violation_log
            WHERE user_id=? AND chat_id=?
            ORDER BY created_at DESC
            LIMIT ?
        """, (user_id, chat_id, limit)).fetchall()
    return [dict(r) for r in rows]


def get_chat_violations_today(chat_id: int) -> int:
    with get_db() as conn:
        row = conn.execute("""
            SELECT COUNT(*) AS cnt
            FROM violation_log
            WHERE chat_id=? AND DATE(created_at)=DATE('now')
        """, (chat_id,)).fetchone()
    return row["cnt"] if row else 0


# ══════════════════════════════════════════════════════════
#  Backup
# ══════════════════════════════════════════════════════════

def backup_database() -> str | None:
    import shutil
    from datetime import datetime
    try:
        name = f"bot_backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.db"
        shutil.copy2(cfg.db_path, name)
        logger.info(f"✅ Backup saved: {name}")
        return name
    except Exception as exc:
        logger.error(f"Backup failed: {exc}")
        return None


# ══════════════════════════════════════════════════════════════════════
#  Cache Warmup — تحميل settings كل الجروبات عند البدء
# ══════════════════════════════════════════════════════════════════════

def warmup_cache() -> int:
    """
    تحميل settings كل الجروبات في الكاش دفعة واحدة.
    يُستدعى مرة واحدة عند بدء البوت.
    أول رسالة في كل جروب ستجد الكاش جاهز — بدون DB hit.
    يُعيد عدد الجروبات المُحمَّلة.
    """
    with get_db() as conn:
        rows = conn.execute("SELECT chat_id FROM group_settings").fetchall()

    chat_ids = [r["chat_id"] for r in rows]
    for cid in chat_ids:
        get_chat_settings(cid)   # يخزّن في الكاش

    logger.info(f"🔥 Cache warmed: {len(chat_ids)} chats pre-loaded")
    return len(chat_ids)


async def async_get_active_game(chat_id: int) -> dict | None:
    """
    async wrapper للـ get_active_game.
    لا تحجب event loop — تشتغل في thread منفصل.
    """
    ck = f"game:{chat_id}"
    val, hit = _get(ck)
    if hit:
        return val
    return await _run(get_active_game, chat_id)


# ── Aliases ────────────────────────────────────────────
_flush_stats = flush_stats


# ══════════════════════════════════════════════════════════
#  الختمة القرآنية
# ══════════════════════════════════════════════════════════

import json as _json


def khatma_start(user_id: int, chat_id: int, username: str) -> None:
    """بدء أو إعادة ختمة جديدة."""
    with get_db() as conn:
        conn.execute("""
            INSERT INTO khatma (user_id, chat_id, username, read_surahs, done_count, start_date)
            VALUES (?, ?, ?, '[]', 0, CURRENT_TIMESTAMP)
            ON CONFLICT(user_id, chat_id) DO UPDATE SET
                read_surahs = '[]',
                done_count  = 0,
                username    = excluded.username,
                start_date  = CURRENT_TIMESTAMP,
                updated_at  = CURRENT_TIMESTAMP
        """, (user_id, chat_id, username))
    _del(f"khatma:{user_id}:{chat_id}")


def khatma_mark_surah(user_id: int, chat_id: int, surah_num: int) -> str:
    """
    تسجيل سورة كمقروءة.
    يُعيد: 'marked' أو 'already' أو 'no_khatma'
    """
    with get_db() as conn:
        row = conn.execute(
            "SELECT read_surahs FROM khatma WHERE user_id=? AND chat_id=?",
            (user_id, chat_id),
        ).fetchone()

        if not row:
            return "no_khatma"

        read = set(_json.loads(row["read_surahs"] or "[]"))
        if surah_num in read:
            return "already"

        read.add(surah_num)
        conn.execute("""
            UPDATE khatma
            SET read_surahs=?, done_count=?, updated_at=CURRENT_TIMESTAMP
            WHERE user_id=? AND chat_id=?
        """, (_json.dumps(sorted(read)), len(read), user_id, chat_id))

    _del(f"khatma:{user_id}:{chat_id}")
    return "marked"


def khatma_get_progress(user_id: int, chat_id: int) -> dict | None:
    """استرجاع تقدم الختمة."""
    ck = f"khatma:{user_id}:{chat_id}"
    val, hit = _get(ck)
    if hit:
        return val

    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM khatma WHERE user_id=? AND chat_id=?",
            (user_id, chat_id),
        ).fetchone()

    if not row:
        return None

    result = {
        "done":        row["done_count"],
        "read_surahs": _json.loads(row["read_surahs"] or "[]"),
        "start_date":  row["start_date"],
        "updated_at":  row["updated_at"],
    }
    _set(ck, result)
    return result


def khatma_get_leaderboard(chat_id: int, limit: int = 8) -> list[dict]:
    """أعلى المنجزين في الجروب."""
    with get_db() as conn:
        rows = conn.execute("""
            SELECT user_id, username, done_count
            FROM khatma
            WHERE chat_id=? AND done_count > 0
            ORDER BY done_count DESC
            LIMIT ?
        """, (chat_id, limit)).fetchall()
    return [{"user_id": r["user_id"], "username": r["username"], "done": r["done_count"]}
            for r in rows]


def khatma_get_stats(user_id: int, chat_id: int) -> dict:
    """إحصائيات موسعة."""
    progress = khatma_get_progress(user_id, chat_id)
    if not progress:
        return {}
    return progress


def khatma_reset(user_id: int, chat_id: int) -> None:
    """إعادة تعيين الختمة."""
    with get_db() as conn:
        conn.execute(
            "DELETE FROM khatma WHERE user_id=? AND chat_id=?",
            (user_id, chat_id),
        )
    _del(f"khatma:{user_id}:{chat_id}")


# ══════════════════════════════════════════════════════════
#  القوانين المخصصة
# ══════════════════════════════════════════════════════════

def get_custom_rules(chat_id: int) -> str:
    """استرجاع القوانين المخصصة لجروب. يُعيد '' لو ما في."""
    ck = f"rules:{chat_id}"
    val, hit = _get(ck)
    if hit:
        return val

    with get_db() as conn:
        row = conn.execute(
            "SELECT rules_text FROM custom_rules WHERE chat_id=?",
            (chat_id,),
        ).fetchone()

    result = row["rules_text"] if row else ""
    _set(ck, result)
    return result


def set_custom_rules(chat_id: int, rules_text: str) -> None:
    """حفظ قوانين مخصصة لجروب."""
    with get_db() as conn:
        conn.execute("""
            INSERT INTO custom_rules (chat_id, rules_text)
            VALUES (?, ?)
            ON CONFLICT(chat_id) DO UPDATE SET
                rules_text=excluded.rules_text,
                updated_at=CURRENT_TIMESTAMP
        """, (chat_id, rules_text))
    _del(f"rules:{chat_id}")

