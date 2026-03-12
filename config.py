"""
╔══════════════════════════════════════════════════════════╗
║              config.py — الإعدادات المركزية              ║
║  كل إعداد بتعليق واضح + validation كامل عند البدء       ║
╚══════════════════════════════════════════════════════════╝
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field

from dotenv import load_dotenv

load_dotenv()
logger = logging.getLogger(__name__)


# ══════════════════════════════════════════════════════════
#  Dataclass — كل الإعدادات في مكان واحد منظّم
# ══════════════════════════════════════════════════════════

@dataclass(frozen=True, slots=True)
class BotConfig:
    # ── هوية البوت ─────────────────────────────────────
    token:          str
    owner_id:       int
    owner_username: str
    bot_name:       str
    bot_username:   str

    # ── الجروب ─────────────────────────────────────────
    group_link:  str
    group_name:  str
    bot_photo:   str

    # ── حماية: تحذيرات ─────────────────────────────────
    max_warnings:  int
    spam_limit:    int
    spam_interval: int

    # ── حماية: ميديا فلود ──────────────────────────────
    media_flood_limit:    int
    media_flood_interval: int

    # ── حماية: Raid ─────────────────────────────────────
    raid_threshold: int
    raid_interval:  int

    # ── حماية: Rate Limit للأوامر ───────────────────────
    cmd_rate_limit:    int   # عدد الأوامر المسموحة
    cmd_rate_interval: int   # خلال كم ثانية

    # ── حماية: Captcha ──────────────────────────────────
    captcha_enabled: bool    # تفعيل Captcha للأعضاء الجدد
    captcha_timeout: int     # ثواني قبل الطرد التلقائي

    # ── CAS ─────────────────────────────────────────────
    cas_enabled: bool

    # ── القرآن ──────────────────────────────────────────
    quran_interval: int

    # ── قاعدة البيانات ──────────────────────────────────
    db_path:    str
    db_pool:    int

    # ── أداء ────────────────────────────────────────────
    cache_ttl:      int   # ثواني
    admin_cache_ttl: int  # ثواني

    # ── كلمات محظورة من .env ────────────────────────────
    banned_words: tuple[str, ...]


def _load() -> BotConfig:
    """قراءة .env وبناء BotConfig مرة واحدة فقط عند بدء التشغيل."""

    def _int(key: str, default: int) -> int:
        try:
            return int(os.getenv(key, str(default)))
        except ValueError:
            logger.warning(f"⚠️  {key} قيمة غير صحيحة — استخدام الافتراضي {default}")
            return default

    def _bool(key: str, default: bool) -> bool:
        return os.getenv(key, str(default)).lower() in ("1", "true", "yes")

    raw_words = os.getenv("BANNED_WORDS", "")
    banned    = tuple(w.strip().lower() for w in raw_words.split(",") if w.strip())

    return BotConfig(
        # هوية
        token          = os.getenv("BOT_TOKEN", ""),
        owner_id       = _int("OWNER_ID", 0),
        owner_username = os.getenv("OWNER_USERNAME", ""),
        bot_name       = os.getenv("BOT_NAME", "مرام"),
        bot_username   = os.getenv("BOT_USERNAME", ""),
        # جروب
        group_link     = os.getenv("GROUP_LINK", ""),
        group_name     = os.getenv("GROUP_NAME", "مجموعتنا"),
        bot_photo      = os.getenv("BOT_PHOTO", ""),
        # حماية
        max_warnings         = _int("MAX_WARNINGS", 3),
        spam_limit           = _int("SPAM_LIMIT", 5),
        spam_interval        = _int("SPAM_INTERVAL", 10),
        media_flood_limit    = _int("MEDIA_FLOOD_LIMIT", 8),
        media_flood_interval = _int("MEDIA_FLOOD_INTERVAL", 10),
        raid_threshold       = _int("RAID_THRESHOLD", 10),
        raid_interval        = _int("RAID_INTERVAL", 60),
        cmd_rate_limit       = _int("CMD_RATE_LIMIT", 5),
        cmd_rate_interval    = _int("CMD_RATE_INTERVAL", 10),
        captcha_enabled      = _bool("CAPTCHA_ENABLED", False),
        captcha_timeout      = _int("CAPTCHA_TIMEOUT", 120),
        cas_enabled          = _bool("CAS_ENABLED", True),
        # قرآن
        quran_interval = _int("QURAN_INTERVAL", 1800),
        # DB
        db_path  = os.getenv("DATABASE_PATH", "bot.db"),
        db_pool  = _int("DB_POOL_SIZE", 4),
        # أداء
        cache_ttl       = _int("CACHE_TTL", 300),
        admin_cache_ttl = _int("ADMIN_CACHE_TTL", 60),
        # كلمات
        banned_words = banned,
    )


# ── Singleton — يُقرأ مرة واحدة فقط ───────────────────
cfg: BotConfig = _load()


# ══════════════════════════════════════════════════════════
#  Validation
# ══════════════════════════════════════════════════════════

def validate() -> bool:
    """فحص الإعدادات الأساسية قبل بدء البوت — True يعني كل شيء تمام."""
    errors: list[str] = []

    if not cfg.token:
        errors.append("BOT_TOKEN مفقود في .env")
    elif cfg.token.count(":") != 1:
        errors.append("BOT_TOKEN صيغة غير صحيحة")

    if cfg.owner_id == 0:
        errors.append("OWNER_ID مفقود أو صفر في .env")

    for err in errors:
        logger.critical(f"❌ {err}")

    if not errors:
        logger.info(
            f"✅ Config OK — بوت: {cfg.bot_name} | "
            f"مالك: {cfg.owner_id} | "
            f"DB: {cfg.db_path}"
        )
    return len(errors) == 0


# ── Aliases للتوافق مع الكود القديم ───────────────────
BOT_TOKEN       = cfg.token
OWNER_ID        = cfg.owner_id
OWNER_USERNAME  = cfg.owner_username
BOT_NAME        = cfg.bot_name
BOT_USERNAME    = cfg.bot_username
GROUP_LINK      = cfg.group_link
GROUP_NAME      = cfg.group_name
BOT_PHOTO       = cfg.bot_photo
MAX_WARNINGS    = cfg.max_warnings
SPAM_LIMIT      = cfg.spam_limit
SPAM_INTERVAL   = cfg.spam_interval
MEDIA_FLOOD_LIMIT    = cfg.media_flood_limit
MEDIA_FLOOD_INTERVAL = cfg.media_flood_interval
RAID_THRESHOLD  = cfg.raid_threshold
RAID_INTERVAL   = cfg.raid_interval
CAS_ENABLED     = cfg.cas_enabled
QURAN_INTERVAL  = cfg.quran_interval
DATABASE_PATH   = cfg.db_path
CACHE_TTL       = cfg.cache_ttl
BANNED_WORDS    = list(cfg.banned_words)
validate_config = validate
