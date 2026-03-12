"""
╔══════════════════════════════════════════════════════════╗
║         utils/migrations.py — ترقية قاعدة البيانات      ║
║  • كل migration له رقم فريد + وصف + SQL                 ║
║  • آمن تماماً على DBs موجودة — لا يمسح أي بيانات        ║
║  • Idempotent — يمكن تشغيله مرات بدون أخطاء             ║
╚══════════════════════════════════════════════════════════╝
"""

from __future__ import annotations

import logging
import sqlite3

from config import cfg

logger = logging.getLogger(__name__)


# ══════════════════════════════════════════════════════════
#  سجل الـ Migrations — أضف هنا فقط، لا تعدّل القديمة
# ══════════════════════════════════════════════════════════

MIGRATIONS: list[dict] = [

    {
        "version": 1,
        "description": "الجداول الأساسية",
        "sql": """
            CREATE TABLE IF NOT EXISTS warnings (
                user_id    INTEGER NOT NULL,
                chat_id    INTEGER NOT NULL,
                count      INTEGER DEFAULT 0,
                reason     TEXT    DEFAULT '',
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (user_id, chat_id)
            );

            CREATE TABLE IF NOT EXISTS banned_users (
                user_id   INTEGER NOT NULL,
                chat_id   INTEGER NOT NULL,
                reason    TEXT    DEFAULT '',
                banned_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (user_id, chat_id)
            );

            CREATE TABLE IF NOT EXISTS banned_words (
                id       INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id  INTEGER NOT NULL,
                word     TEXT    NOT NULL,
                added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(chat_id, word)
            );

            CREATE TABLE IF NOT EXISTS group_settings (
                chat_id              INTEGER PRIMARY KEY,
                welcome_enabled      BOOLEAN DEFAULT 1,
                antilink_enabled     BOOLEAN DEFAULT 1,
                antispam_enabled     BOOLEAN DEFAULT 1,
                antiword_enabled     BOOLEAN DEFAULT 1,
                quran_enabled        BOOLEAN DEFAULT 1,
                quran_chat_id        INTEGER,
                chat_locked          BOOLEAN DEFAULT 0,
                updated_at           TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS active_games (
                chat_id    INTEGER PRIMARY KEY,
                game_type  TEXT,
                question   TEXT,
                answer     TEXT,
                started_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS member_stats (
                user_id       INTEGER NOT NULL,
                chat_id       INTEGER NOT NULL,
                message_count INTEGER DEFAULT 0,
                join_date     TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                last_seen     TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (user_id, chat_id)
            );
        """,
    },

    {
        "version": 2,
        "description": "Indexes للاستعلامات السريعة",
        "sql": """
            CREATE INDEX IF NOT EXISTS idx_warnings_chat
                ON warnings(chat_id);
            CREATE INDEX IF NOT EXISTS idx_banned_words_chat
                ON banned_words(chat_id);
            CREATE INDEX IF NOT EXISTS idx_stats_chat
                ON member_stats(chat_id);
            CREATE INDEX IF NOT EXISTS idx_stats_count
                ON member_stats(chat_id, message_count DESC);
        """,
    },

    {
        "version": 3,
        "description": "جدول سجل المخالفات",
        "sql": """
            CREATE TABLE IF NOT EXISTS violation_log (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id    INTEGER NOT NULL,
                chat_id    INTEGER NOT NULL,
                reason     TEXT    NOT NULL,
                action     TEXT    NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS idx_vlog_user
                ON violation_log(user_id, chat_id);
            CREATE INDEX IF NOT EXISTS idx_vlog_chat_date
                ON violation_log(chat_id, created_at);
        """,
    },

    {
        "version": 4,
        "description": "إضافة أعمدة CAS و MediaFlood للإعدادات",
        "sql": """
            ALTER TABLE group_settings ADD COLUMN cas_enabled       BOOLEAN DEFAULT 1;
            ALTER TABLE group_settings ADD COLUMN mediaflood_enabled BOOLEAN DEFAULT 1;
        """,
    },

    {
        "version": 5,
        "description": "جدول نقاط الألعاب — Leaderboard",
        "sql": """
            CREATE TABLE IF NOT EXISTS game_scores (
                user_id  INTEGER NOT NULL,
                chat_id  INTEGER NOT NULL,
                username TEXT,
                wins     INTEGER DEFAULT 0,
                streak   INTEGER DEFAULT 0,
                last_win TIMESTAMP,
                PRIMARY KEY (user_id, chat_id)
            );
            CREATE INDEX IF NOT EXISTS idx_scores_rank
                ON game_scores(chat_id, wins DESC);
        """,
    },

    {
        "version": 6,
        "description": "إضافة Captcha للإعدادات",
        "sql": """
            ALTER TABLE group_settings ADD COLUMN captcha_enabled BOOLEAN DEFAULT 0;
        """,
    },

    {
        "version": 7,
        "description": "جدول الرسائل المجدولة",
        "sql": """
            CREATE TABLE IF NOT EXISTS scheduled_messages (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id    INTEGER NOT NULL,
                text       TEXT    NOT NULL,
                send_at    TIMESTAMP NOT NULL,
                sent       BOOLEAN DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS idx_sched_pending
                ON scheduled_messages(send_at, sent);
        """,
    },

    {
        "version": 8,
        "description": "نظام الختمة القرآنية",
        "sql": """
            CREATE TABLE IF NOT EXISTS khatma (
                user_id     INTEGER NOT NULL,
                chat_id     INTEGER NOT NULL,
                username    TEXT,
                read_surahs TEXT    DEFAULT '[]',
                done_count  INTEGER DEFAULT 0,
                start_date  TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (user_id, chat_id)
            );
            CREATE INDEX IF NOT EXISTS idx_khatma_leaderboard
                ON khatma(chat_id, done_count DESC);
        """,
    },

    {
        "version": 9,
        "description": "قوانين مخصصة لكل جروب",
        "sql": """
            CREATE TABLE IF NOT EXISTS custom_rules (
                chat_id    INTEGER PRIMARY KEY,
                rules_text TEXT    DEFAULT '',
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """,
    },

    {
        "version": 10,
        "description": "Bot metadata store",
        "sql": """
            CREATE TABLE IF NOT EXISTS bot_metadata (
                key        TEXT PRIMARY KEY,
                value      TEXT,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """,
    },

]


# ══════════════════════════════════════════════════════════
#  تشغيل الـ Migrations
# ══════════════════════════════════════════════════════════

def run_migrations() -> None:
    """
    يُطبَّق كل migration جديد بالترتيب.
    - آمن تماماً على DBs موجودة.
    - يتجاهل ALTER TABLE لو العمود موجود.
    - يُسجّل كل migration مطبَّق في جدول schema_migrations.
    """
    conn = sqlite3.connect(cfg.db_path, timeout=10)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")

    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version    INTEGER PRIMARY KEY,
                description TEXT,
                applied_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.commit()

        row            = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()
        current_version = row[0] if row[0] is not None else 0

        logger.info(f"📦 DB schema version: v{current_version}")

        applied = 0
        for migration in MIGRATIONS:
            if migration["version"] <= current_version:
                continue

            logger.info(
                f"⬆️  Applying migration "
                f"v{migration['version']}: {migration['description']}"
            )
            try:
                for stmt in migration["sql"].strip().split(";"):
                    stmt = stmt.strip()
                    if stmt:
                        conn.execute(stmt)

                conn.execute(
                    "INSERT INTO schema_migrations (version, description) VALUES (?, ?)",
                    (migration["version"], migration["description"]),
                )
                conn.commit()
                applied += 1
                logger.info(f"✅ v{migration['version']} applied")

            except sqlite3.OperationalError as exc:
                err = str(exc).lower()
                if "duplicate column" in err or "already exists" in err:
                    # عمود أو جدول موجود مسبقاً — OK
                    conn.execute(
                        "INSERT OR IGNORE INTO schema_migrations (version, description) VALUES (?, ?)",
                        (migration["version"], migration["description"]),
                    )
                    conn.commit()
                    logger.debug(f"v{migration['version']} already applied ({exc})")
                else:
                    conn.rollback()
                    logger.error(f"❌ Migration v{migration['version']} FAILED: {exc}")
                    raise

        status = f"applied {applied} migration(s)" if applied else "already up to date"
        logger.info(f"✅ DB migrations: {status}")

    finally:
        conn.close()


def get_schema_version() -> int:
    try:
        conn = sqlite3.connect(cfg.db_path, timeout=5)
        row  = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()
        conn.close()
        return row[0] if row and row[0] else 0
    except Exception:
        return 0
