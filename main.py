"""
╔══════════════════════════════════════════════════════════╗
║              main.py — بوت مرام v6.0                     ║
║  Message Pipeline:                                       ║
║   group=-2  instant_bad_word_delete ← حذف ألفاظ فوري   ║
║   group=-1  react_owner             ← قلب + رد للمالك   ║
║   ══════════════════════════════════════════             ║
║   group= 0  CAS + Captcha           ← حماية الانضمام   ║
║   group= 1  welcome / farewell      ← ترحيب + Anti-Raid ║
║   ══════════════════════════════════════════             ║
║   group= 2  check_message           ← حماية شاملة       ║
║   group= 3  dispatch_game_answer    ← إجابات الألعاب    ║
║   group= 4  handle_text_responses   ← ردود تلقائية      ║
║   group= 5  arabic_commands         ← أوامر عربية       ║
║   group= 6  unknown_command         ← أوامر غير معروفة  ║
╚══════════════════════════════════════════════════════════╝
"""

from __future__ import annotations

import logging
import sys

from telegram import Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    MessageHandler,
    filters,
)

from config import cfg, validate
from utils.database import init_database, flush_stats, warmup_cache
from utils.arabic_commands import register_arabic_commands, get_arabic_command_handler
from services.error_handler import error_handler
from services.http_client import get_session, close_session

from handlers.commands   import (
    cmd_start, cmd_help, cmd_rules, cmd_tip, cmd_about, unknown_command,
)
from utils.profiler import get_report as profiler_report
from handlers.welcome    import welcome_new_member, farewell_member
from handlers.protection import check_message, check_cas_on_join
from handlers.captcha    import captcha_on_join, captcha_callback
from handlers.responses  import react_owner, handle_text_responses, instant_bad_word_delete
from handlers.quran      import cmd_quran, cmd_toggle_quran, cmd_dhikr, send_quran_verse
from handlers.games      import (
    cmd_games_menu, cmd_trivia, cmd_word_game,
    cmd_number_game, cmd_skip_game, cmd_leaderboard,
    games_callback, dispatch_game_answer,
)
from handlers.khatma import (
    cmd_khatma_new, cmd_mark_surah, cmd_khatma_progress,
    cmd_daily_wird, cmd_khatma_leaderboard, cmd_khatma_reset,
    khatma_callback,
)
from handlers.books import (
    cmd_books_menu, cmd_random_book, cmd_search_book,
    books_callback,
)
from handlers.admin      import (
    cmd_ban, cmd_unban, cmd_kick,
    cmd_mute, cmd_unmute,
    cmd_warn, cmd_unwarn, cmd_warnings,
    cmd_pin, cmd_unpin,
    cmd_add_word, cmd_remove_word, cmd_banned_words,
    cmd_toggle_setting, toggle_callback,
    cmd_info, cmd_group_info,
    cmd_promote, cmd_demote, cmd_set_owner,
    cmd_lock_chat, cmd_unlock_chat,
    cmd_stats, cmd_schedule,
    cmd_set_rules, cmd_clear_rules,
    cmd_purge, cmd_backup,
)


# ══════════════════════════════════════════════════════════
#  Logging
# ══════════════════════════════════════════════════════════

def _setup_logging() -> None:
    import os
    log_file = os.getenv("LOG_FILE", "bot.log")
    # تأكد إن المجلد موجود
    log_dir = os.path.dirname(log_file)
    if log_dir:
        os.makedirs(log_dir, exist_ok=True)

    logging.basicConfig(
        format  = "%(asctime)s │ %(levelname)-8s │ %(name)-20s │ %(message)s",
        datefmt = "%Y-%m-%d %H:%M:%S",
        level   = logging.INFO,
        handlers= [
            logging.StreamHandler(sys.stdout),
            logging.FileHandler(log_file, encoding="utf-8"),
        ],
    )
    # تقليل ضوضاء المكتبات الخارجية
    for noisy in ("httpx", "telegram", "aiohttp", "urllib3", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


logger = logging.getLogger(__name__)


# ══════════════════════════════════════════════════════════
#  Jobs
# ══════════════════════════════════════════════════════════

async def _stats_flush_job(context) -> None:
    """يُفلش إحصائيات الرسائل كل 30 ثانية في thread منفصل."""
    import asyncio
    loop = asyncio.get_running_loop()
    await loop.run_in_executor(None, flush_stats)


# ══════════════════════════════════════════════════════════
#  Handler Registration
# ══════════════════════════════════════════════════════════

# ────────────────────────────────────────────────────────
#  أوامر إنجليزية معيارية (CommandHandler يقبلها)
# ────────────────────────────────────────────────────────
_COMMANDS: list[tuple] = [
    # ── عامة ──────────────────────────────────────────────
    ("start",       cmd_start),
    ("help",        cmd_help),
    ("about",       cmd_about),
    ("info",        cmd_info),
    ("groupinfo",   cmd_group_info),
    ("tip",         cmd_tip),
    # ── قرآن ──────────────────────────────────────────────
    ("quran",       cmd_quran),
    ("dhikr",       cmd_dhikr),
    ("togglequran", cmd_toggle_quran),
    # ── ختمة قرآنية ────────────────────────────────────────
    ("khatma",      cmd_khatma_new),
    ("mark",        cmd_mark_surah),
    ("progress",    cmd_khatma_progress),
    ("wird",        cmd_daily_wird),
    ("khatmaleader",cmd_khatma_leaderboard),
    ("resetkhatma", cmd_khatma_reset),
    # ── كتب ──────────────────────────────────────────────
    ("books",       cmd_books_menu),
    ("randombook",  cmd_random_book),
    ("searchbook",  cmd_search_book),
    # ── إدارة: تحكم ───────────────────────────────────────
    ("lock",        cmd_lock_chat),
    ("unlock",      cmd_unlock_chat),
    ("settings",    cmd_toggle_setting),
    ("stats",       cmd_stats),
    ("schedule",    cmd_schedule),
    ("setrules",    cmd_set_rules),
    ("clearrules",  cmd_clear_rules),
    ("purge",       cmd_purge),
    ("backup",      cmd_backup),
    # ── إدارة: عقوبات ─────────────────────────────────────
    ("ban",         cmd_ban),
    ("unban",       cmd_unban),
    ("kick",        cmd_kick),
    ("mute",        cmd_mute),
    ("unmute",      cmd_unmute),
    ("warn",        cmd_warn),
    ("unwarn",      cmd_unwarn),
    ("warnings",    cmd_warnings),
    # ── إدارة: تثبيت ──────────────────────────────────────
    ("pin",         cmd_pin),
    ("unpin",       cmd_unpin),
    # ── إدارة: كلمات محظورة ───────────────────────────────
    ("addword",     cmd_add_word),
    ("removeword",  cmd_remove_word),
    ("words",       cmd_banned_words),
    # ── ترقية ─────────────────────────────────────────────
    ("promote",     cmd_promote),
    ("demote",      cmd_demote),
    ("setowner",    cmd_set_owner),
    # ── ألعاب ─────────────────────────────────────────────
    ("games",       cmd_games_menu),
    ("trivia",      cmd_trivia),
    ("wordgame",    cmd_word_game),
    ("numgame",     cmd_number_game),
    ("skip",        cmd_skip_game),
    ("leaderboard", cmd_leaderboard),
]


# ────────────────────────────────────────────────────────
#  تسجيل الأوامر العربية (Arabic Command Router)
# ────────────────────────────────────────────────────────
def _register_arabic() -> None:
    """يسجّل كل الأوامر العربية في الـ Arabic Router."""
    # ── عامة ──────────────────────────────────────────────
    register_arabic_commands(cmd_start,      "ابدا", "ابدأ")
    register_arabic_commands(cmd_help,       "مساعدة", "مساعده")
    register_arabic_commands(cmd_rules,      "قواعد")
    register_arabic_commands(cmd_tip,        "نصيحة", "نصيحه")
    register_arabic_commands(cmd_about,      "عن_البوت")
    register_arabic_commands(cmd_info,       "معلومات")
    register_arabic_commands(cmd_group_info, "معلومات_الجروب")
    # ── قرآن ──────────────────────────────────────────────
    register_arabic_commands(cmd_quran,        "قران", "قرآن")
    register_arabic_commands(cmd_dhikr,        "ذكر", "أذكار")
    register_arabic_commands(cmd_toggle_quran, "تفعيل_القران", "تفعيل_القرآن")
    # ── ختمة قرآنية ────────────────────────────────────────
    register_arabic_commands(cmd_khatma_new,       "ختمة_جديدة", "ختمه_جديده", "ختمة", "بدء_ختمة")
    register_arabic_commands(cmd_mark_surah,       "قرأت", "قرات")
    register_arabic_commands(cmd_khatma_progress,  "تقدمي", "تقدم_الختمة")
    register_arabic_commands(cmd_daily_wird,       "ورد_اليوم", "وردي")
    register_arabic_commands(cmd_khatma_leaderboard, "متصدري_الختمة", "متصدرو_الختمة")
    register_arabic_commands(cmd_khatma_reset,     "إعادة_الختمة", "اعادة_الختمة")
    # ── كتب ──────────────────────────────────────────────
    register_arabic_commands(cmd_books_menu,   "كتب", "مكتبة")
    register_arabic_commands(cmd_random_book,  "كتاب_عشوائي")
    register_arabic_commands(cmd_search_book,  "بحث_كتاب", "بحث_عن_كتاب")
    # ── إدارة — تحكم ──────────────────────────────────────
    register_arabic_commands(cmd_lock_chat,       "قفل_الشات", "قفل")
    register_arabic_commands(cmd_unlock_chat,     "فتح_الشات", "فتح")
    register_arabic_commands(cmd_toggle_setting,  "إعدادات", "اعدادات")
    register_arabic_commands(cmd_stats,           "إحصائيات", "احصائيات")
    register_arabic_commands(cmd_schedule,        "جدول")
    register_arabic_commands(cmd_set_rules,       "تعديل_القوانين", "تغيير_القوانين")
    register_arabic_commands(cmd_clear_rules,     "حذف_القوانين")
    register_arabic_commands(cmd_purge,           "تنظيف")
    register_arabic_commands(cmd_backup,          "نسخة_احتياطية", "باكب")
    # ── إدارة — عقوبات ────────────────────────────────────
    register_arabic_commands(cmd_ban,      "حظر")
    register_arabic_commands(cmd_unban,    "رفع_الحظر")
    register_arabic_commands(cmd_kick,     "طرد")
    register_arabic_commands(cmd_mute,     "كتم")
    register_arabic_commands(cmd_unmute,   "رفع_الكتم")
    register_arabic_commands(cmd_warn,     "تحذير")
    register_arabic_commands(cmd_unwarn,   "إزالة_التحذير", "ازالة_التحذير")
    register_arabic_commands(cmd_warnings, "التحذيرات")
    # ── إدارة — تثبيت ─────────────────────────────────────
    register_arabic_commands(cmd_pin,   "تثبيت")
    register_arabic_commands(cmd_unpin, "الغاء_التثبيت")
    # ── كلمات محظورة ──────────────────────────────────────
    register_arabic_commands(cmd_add_word,    "حظر_كلمة")
    register_arabic_commands(cmd_remove_word, "رفع_حظر_كلمة")
    register_arabic_commands(cmd_banned_words, "الكلمات_المحظورة")
    # ── ترقية ─────────────────────────────────────────────
    register_arabic_commands(cmd_promote,   "ترقية", "ترقيه", "رفع_ادمن")
    register_arabic_commands(cmd_demote,    "تخفيض")
    register_arabic_commands(cmd_set_owner, "رفع_مالك")
    # ── ألعاب ─────────────────────────────────────────────
    register_arabic_commands(cmd_games_menu,   "العاب", "ألعاب")
    register_arabic_commands(cmd_trivia,       "مسابقة", "مسابقه")
    register_arabic_commands(cmd_word_game,    "كمل_الكلمة", "كمل_الكلمه")
    register_arabic_commands(cmd_number_game,  "خمن_الرقم")
    register_arabic_commands(cmd_skip_game,    "تخطي")
    register_arabic_commands(cmd_leaderboard,  "متصدرين")


def register_handlers(app: Application) -> None:
    # ─ تسجيل الأوامر العربية ──────────────────────────
    _register_arabic()
    # ─ group=-2 ─ حذف الألفاظ الخارجة (أعلى أولوية من react_owner) ──
    # ✅ BUG FIX: كان في group=2 مع check_message — الآن منفصل تماماً
    app.add_handler(
        MessageHandler(
            filters.TEXT & ~filters.COMMAND & ~filters.StatusUpdate.ALL,
            instant_bad_word_delete,
        ),
        group=-2,
    )

    # ─ group=-1 ─ قلب المالك ────────────────────────────
    app.add_handler(
        MessageHandler(
            filters.ALL & ~filters.StatusUpdate.ALL,
            react_owner,
        ),
        group=-1,
    )

    # ─ أوامر (group=0 افتراضي) ────────────────────────
    for cmd, handler in _COMMANDS:
        app.add_handler(CommandHandler(cmd, handler))

    # ─ group=0 ─ CAS للأعضاء الجدد ────────────────────
    app.add_handler(
        MessageHandler(filters.StatusUpdate.NEW_CHAT_MEMBERS, check_cas_on_join),
        group=0,
    )

    # ─ group=0 ─ Captcha للأعضاء الجدد ────────────────
    app.add_handler(
        MessageHandler(filters.StatusUpdate.NEW_CHAT_MEMBERS, captcha_on_join),
        group=0,
    )

    # ─ group=1 ─ ترحيب + Raid + وداع ──────────────────
    app.add_handler(
        MessageHandler(filters.StatusUpdate.NEW_CHAT_MEMBERS, welcome_new_member),
        group=1,
    )
    app.add_handler(
        MessageHandler(filters.StatusUpdate.LEFT_CHAT_MEMBER, farewell_member),
        group=1,
    )

    # ─ group=2 ─ حماية شاملة ──────────────────────────
    app.add_handler(
        MessageHandler(
            filters.ALL & ~filters.COMMAND & ~filters.StatusUpdate.ALL,
            check_message,
        ),
        group=2,
    )

    # ─ group=3 ─ إجابات الألعاب (Smart Dispatch) ──────
    app.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, dispatch_game_answer),
        group=3,
    )

    # ─ group=4 ─ ردود تلقائية ─────────────────────────
    app.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text_responses),
        group=4,
    )

    # ─ group=5 ─ أوامر عربية (Arabic Router) ───────────
    app.add_handler(
        get_arabic_command_handler(),
        group=5,
    )

    # ─ group=6 ─ أوامر غير معروفة ─────────────────────
    app.add_handler(
        MessageHandler(filters.COMMAND, unknown_command),
        group=6,
    )

    # ─ Callbacks ──────────────────────────────────────
    app.add_handler(
        CallbackQueryHandler(toggle_callback, pattern=r"^(toggle_|refresh_settings$)")
    )
    app.add_handler(
        CallbackQueryHandler(games_callback, pattern=r"^game_")
    )
    app.add_handler(
        CallbackQueryHandler(captcha_callback, pattern=r"^captcha_")
    )
    app.add_handler(
        CallbackQueryHandler(khatma_callback, pattern=r"^khatma_")
    )
    app.add_handler(
        CallbackQueryHandler(books_callback, pattern=r"^books_")
    )

    # ─ Error Handler ──────────────────────────────────
    app.add_error_handler(error_handler)

    total = len(_COMMANDS)
    logger.info(f"✅ Registered {total} commands · 7 handler groups")


# ══════════════════════════════════════════════════════════
#  Post-Init
# ══════════════════════════════════════════════════════════

async def _post_init(app: Application) -> None:
    me = await app.bot.get_me()
    logger.info("━" * 55)
    logger.info(f"  🤖  @{me.username}  ({me.full_name})  ID={me.id}")
    logger.info("━" * 55)
    logger.info("  Message Pipeline:")
    logger.info("  group=-1 │ react_owner (❤️ on owner)")
    logger.info("  group= 0 │ CAS check")
    logger.info("  group= 1 │ welcome / farewell / Anti-Raid")
    logger.info("  group= 2 │ protection (link/spam/flood/forward)")
    logger.info("  group= 3 │ game answers (smart dispatch)")
    logger.info("  group= 4 │ auto replies")
    logger.info("  group= 5 │ unknown commands")
    logger.info("━" * 55)

    # ✅ Pre-warm: HTTP session + DB cache
    await get_session()          # اتصال HTTP جاهز قبل أي عضو جديد
    count = warmup_cache()       # settings كل الجروبات في الذاكرة
    logger.info(f"🔥 Ready: HTTP session + {count} chats cached")


async def _post_shutdown(app: Application) -> None:
    """تنظيف الموارد عند الإيقاف."""
    flush_stats()                # احفظ آخر إحصائيات
    await close_session()        # أغلق HTTP session
    logger.info("✅ Shutdown complete")


# ══════════════════════════════════════════════════════════
#  Entrypoint
# ══════════════════════════════════════════════════════════

def main() -> None:
    _setup_logging()

    if not validate():
        sys.exit(1)

    init_database()
    logger.info("✅ Database ready")

    app = (
        Application.builder()
        .token(cfg.token)
        .post_init(_post_init)
        .post_shutdown(_post_shutdown)     # ✅ تنظيف الموارد
        .concurrent_updates(True)
        .build()
    )

    register_handlers(app)

    # ── أمر /بروفايل للمالك فقط ────────────────────────
    async def cmd_profiler(update, context):
        if update.effective_user.id != cfg.owner_id:
            return
        await update.message.reply_text(
            profiler_report(), parse_mode="Markdown"
        )
    register_arabic_commands(cmd_profiler, "بروفايل", "profiler")

    if app.job_queue:
        app.job_queue.run_repeating(
            send_quran_verse,
            interval = cfg.quran_interval,
            first    = cfg.quran_interval,
            name     = "quran_broadcast",
        )
        app.job_queue.run_repeating(
            _stats_flush_job,
            interval = 30,
            first    = 30,
            name     = "stats_flush",
        )
        logger.info(
            f"✅ Jobs: Quran/{cfg.quran_interval}s · StatsFlush/30s"
        )
    else:
        logger.warning(
            "⚠️  job_queue unavailable — "
            "pip install 'python-telegram-bot[job-queue]'"
        )

    logger.info("🚀 مرام v5 تعمل... (Ctrl+C للإيقاف)")
    app.run_polling(
        allowed_updates  = Update.ALL_TYPES,
        drop_pending_updates = True,
    )


if __name__ == "__main__":
    main()
