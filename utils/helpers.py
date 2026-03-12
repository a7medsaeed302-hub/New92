"""
╔══════════════════════════════════════════════════════════╗
║              utils/helpers.py — دوال مساعدة             ║
║  • Admin Cache     TTL 60 ثانية (Telegram API call مرة) ║
║  • Link Detection  Regex مُصرَّف مرة واحدة              ║
║  • Arabic Normalize حروف متشابهة → نموذج موحّد         ║
╚══════════════════════════════════════════════════════════╝
"""

from __future__ import annotations

import re
import time
import logging
import threading
from functools import lru_cache

from telegram import Update, Chat, ChatMember, Message, ChatPermissions
from telegram.ext import ContextTypes

from config import cfg

logger = logging.getLogger(__name__)


# ══════════════════════════════════════════════════════════
#  صلاحيات الشات — ثوابت مُعرَّفة مرة واحدة
# ══════════════════════════════════════════════════════════

FULL_PERMISSIONS = ChatPermissions(
    can_send_messages      = True,
    can_send_audios        = True,
    can_send_documents     = True,
    can_send_photos        = True,
    can_send_videos        = True,
    can_send_video_notes   = True,
    can_send_voice_notes   = True,
    can_send_polls         = True,
    can_send_other_messages= True,
    can_add_web_page_previews = True,
    can_change_info        = False,
    can_invite_users       = True,
    can_pin_messages       = False,
)

LOCKED_PERMISSIONS = ChatPermissions(
    can_send_messages      = False,
    can_send_audios        = False,
    can_send_documents     = False,
    can_send_photos        = False,
    can_send_videos        = False,
    can_send_video_notes   = False,
    can_send_voice_notes   = False,
    can_send_polls         = False,
    can_send_other_messages= False,
    can_add_web_page_previews = False,
)


# ══════════════════════════════════════════════════════════
#  تطبيع العربية — توحيد الحروف المتشابهة قبل الفحص
# ══════════════════════════════════════════════════════════

_ARABIC_NORM = str.maketrans({
    "إ": "ا", "أ": "ا", "آ": "ا",
    "ة": "ه",
    "ى": "ي",
    "ـ": "",   # tatweel
})


def normalize_arabic(text: str) -> str:
    """
    إأآا → ا   |   ة → ه   |   ى → ي   |   حذف التطويل
    يُستخدم قبل أي مقارنة نصية بالعربي لتجنّب التحايل.
    """
    return text.translate(_ARABIC_NORM)


# ══════════════════════════════════════════════════════════
#  كشف الروابط — Regex مُصرَّف مرة واحدة
# ══════════════════════════════════════════════════════════

_LINK_RE = re.compile(
    r"https?://\S+"            # روابط عادية
    r"|t\.me/\S+"              # روابط تيليجرام
    r"|telegram\.me/\S+"
    r"|joinchat/\S+"
    r"|t\.me/\+\S+",           # دعوات جديدة
    re.IGNORECASE,
)


def contains_link(text: str) -> bool:
    """True لو النص يحتوي على رابط من أي نوع."""
    return bool(_LINK_RE.search(text))


# ══════════════════════════════════════════════════════════
#  كشف الكلمات المحظورة — Regex + تطبيع عربي
# ══════════════════════════════════════════════════════════

def build_banned_pattern(words: list[str]) -> re.Pattern[str] | None:
    """
    بناء Regex واحد من كل الكلمات المحظورة.
    أسرع بكثير من O(n) loop خاصةً مع قوائم كبيرة.
    """
    if not words:
        return None
    parts = [re.escape(normalize_arabic(w.lower())) for w in words if w.strip()]
    return re.compile("|".join(parts), re.IGNORECASE) if parts else None


def contains_banned_word(text: str, words: list[str]) -> str | None:
    """
    None → النص نظيف
    str  → الكلمة المحظورة التي وُجدت

    يُطبّع العربية قبل الفحص لمنع التحايل بالحروف المتشابهة.
    """
    if not words:
        return None
    normalized = normalize_arabic(text.lower())
    for word in words:
        if word and normalize_arabic(word.lower()) in normalized:
            return word
    return None


# ══════════════════════════════════════════════════════════
#  Admin Cache — بدلاً من Telegram API call لكل رسالة
# ══════════════════════════════════════════════════════════

_CacheEntry = tuple[bool, float]   # (is_admin, timestamp)

_admin_cache : dict[tuple[int, int], _CacheEntry] = {}
_admin_lock  = threading.Lock()
_ADMIN_TTL   = cfg.admin_cache_ttl


def _cache_get(uid: int, cid: int) -> tuple[bool, bool]:
    """(value, hit) — hit=False يعني الكاش منتهي أو غير موجود."""
    with _admin_lock:
        entry = _admin_cache.get((uid, cid))
        if entry and time.monotonic() - entry[1] < _ADMIN_TTL:
            return entry[0], True
    return False, False


def _cache_set(uid: int, cid: int, value: bool) -> None:
    with _admin_lock:
        _admin_cache[(uid, cid)] = (value, time.monotonic())


def invalidate_admin_cache(chat_id: int) -> None:
    """
    امسح كاش مشرفي جروب معين.
    ⚠️  استدعِها فوراً بعد كل promote/demote/ban.
    """
    with _admin_lock:
        stale = [k for k in _admin_cache if k[1] == chat_id]
        for k in stale:
            del _admin_cache[k]
    logger.debug(f"Admin cache invalidated for chat {chat_id}")


async def is_admin(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    user_id: int | None = None,
) -> bool:
    """
    True  → مالك أو مشرف
    False → عضو عادي

    - المالك دايماً True بدون API call.
    - النتيجة تُخزَّن في الكاش لمدة ADMIN_TTL ثانية.
    """
    uid = user_id or update.effective_user.id
    cid = update.effective_chat.id

    if uid == cfg.owner_id:
        return True

    cached_val, hit = _cache_get(uid, cid)
    if hit:
        return cached_val

    try:
        member = await context.bot.get_chat_member(cid, uid)
        result = member.status in (ChatMember.ADMINISTRATOR, ChatMember.OWNER)
    except Exception:
        result = False

    _cache_set(uid, cid, result)
    return result


async def is_owner(update: Update) -> bool:
    return update.effective_user.id == cfg.owner_id


# ══════════════════════════════════════════════════════════
#  دوال النص والمستخدمين
# ══════════════════════════════════════════════════════════

def get_user_mention(user) -> str:
    name = (user.full_name or user.first_name or "مجهول").strip()
    return f"[{name}](tg://user?id={user.id})"


def get_user_display_name(user) -> str:
    return (user.full_name or user.first_name or "عضو جديد").strip()


def format_duration(seconds: int) -> str:
    """ثواني → نص مقروء بالعربي."""
    if seconds < 60:
        return f"{seconds} ثانية"
    if seconds < 3600:
        m = seconds // 60
        return f"{m} دقيقة" if m == 1 else f"{m} دقائق"
    if seconds < 86400:
        h = seconds // 3600
        return f"{h} ساعة" if h == 1 else f"{h} ساعات"
    d = seconds // 86400
    return f"{d} يوم" if d == 1 else f"{d} أيام"


def is_group(update: Update) -> bool:
    return update.effective_chat.type in (Chat.GROUP, Chat.SUPERGROUP)


# ══════════════════════════════════════════════════════════
#  دوال Telegram المساعدة (مع error handling)
# ══════════════════════════════════════════════════════════

async def safe_delete(message: Message) -> bool:
    """True → تم الحذف، False → فشل (الرسالة قديمة أو غير موجودة)."""
    try:
        await message.delete()
        return True
    except Exception as exc:
        logger.debug(f"safe_delete: {exc}")
        return False


async def safe_send(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    text: str,
    **kwargs,
) -> Message | None:
    """إرسال رسالة بدون رمي exception."""
    try:
        return await context.bot.send_message(chat_id=chat_id, text=text, **kwargs)
    except Exception as exc:
        logger.error(f"safe_send to {chat_id}: {exc}")
        return None
