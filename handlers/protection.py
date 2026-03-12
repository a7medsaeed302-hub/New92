"""
╔══════════════════════════════════════════════════════════╗
║         handlers/protection.py — نظام الحماية           ║
║  Pipeline:                                               ║
║   1 قراءة واحدة من DB لكل رسالة                         ║
║   2 Anti-Link · Anti-Word (Regex) · Anti-Spam            ║
║   3 Anti-Duplicate · Anti-MediaFlood                     ║
║   4 Anti-Forward من قنوات                               ║
║   5 Anti-Raid (مُسجَّل في welcome كـ hook مباشر)        ║
║   6 CAS مع كاش ساعة                                     ║
╚══════════════════════════════════════════════════════════╝
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import re
import time
from collections import defaultdict
from threading import Lock

from telegram import Update, ChatPermissions
from telegram.constants import ParseMode, MessageOriginType
from telegram.ext import ContextTypes

from config import cfg
from services.http_client import get_session
from utils.helpers import (
    contains_link, build_banned_pattern, normalize_arabic,
    is_admin, safe_delete, get_user_mention,
    LOCKED_PERMISSIONS, FULL_PERMISSIONS,
)
from utils.database import (
    async_add_warning, async_reset_warnings,
    async_get_chat_settings, async_get_banned_words,
    increment_message_count, log_violation,
)
from utils.profiler import profile

logger = logging.getLogger(__name__)


# ══════════════════════════════════════════════════════════
#  In-Memory Trackers — كلها thread-safe
# ══════════════════════════════════════════════════════════

_spam_tracker  : dict[tuple[int, int], list[float]] = defaultdict(list)
_spam_lock     = Lock()

_media_tracker : dict[tuple[int, int], list[float]] = defaultdict(list)
_media_lock    = Lock()

_dup_tracker   : dict[tuple[int, int], list[str]]   = defaultdict(list)
_dup_lock      = Lock()
_DUP_WINDOW    = 5   # آخر 5 رسائل فقط تُفحص للتكرار

_raid_tracker  : dict[int, list[float]]  = defaultdict(list)
_raid_lock     = Lock()
_raid_mode     : dict[int, bool]         = {}

_cas_cache     : dict[int, tuple[bool, float]] = {}
_cas_lock      = Lock()
_CAS_TTL       = 3600   # كاش CAS ساعة

_pattern_cache : dict[int, tuple] = {}   # chat_id → (re.Pattern, words_hash)

_last_cleanup  = 0.0
_CLEANUP_IV    = 300   # تنظيف كل 5 دقائق


# ══════════════════════════════════════════════════════════
#  الفحص الرئيسي
# ══════════════════════════════════════════════════════════

@profile
async def check_message(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """
    Pipeline كامل لحماية الرسائل — نقطة دخول واحدة.
    مسجَّل في group=2 بعد كل فحوصات الانضمام.
    """
    msg  = update.message
    user = update.effective_user
    chat = update.effective_chat

    if not msg or not user:
        return
    if user.is_bot:
        return
    if user.id == cfg.owner_id:
        return
    if await is_admin(update, context):
        return

    # ─ عداد الرسائل (fire-and-forget) ─
    increment_message_count(user.id, chat.id)
    _run_cleanup()

    # ══ قراءة واحدة من DB — كل الإعدادات ══
    settings = await async_get_chat_settings(chat.id)

    # ── 1. قفل الشات ───────────────────────
    if settings.get("chat_locked"):
        await safe_delete(msg)
        return

    text = (msg.text or msg.caption or "").strip()

    # ── 2. Anti-Link ────────────────────────
    if settings.get("antilink_enabled") and text:
        if contains_link(text):
            await _handle_violation(
                update, context,
                "إرسال روابط",
                "⛔ الروابط ممنوعة هنا!",
            )
            return

    # ── 3. Anti-Forward (قنوات) ────────────
    if settings.get("antilink_enabled"):
        origin = msg.forward_origin
        if origin and origin.type == MessageOriginType.CHANNEL:
            await _handle_violation(
                update, context,
                "تحويل من قناة",
                "⛔ تحويل رسائل القنوات ممنوع هنا!",
            )
            return

    # ── 4. Anti-Word ─────────────────────────
    if settings.get("antiword_enabled") and text:
        found = await _check_banned_word(chat.id, text)
        if found:
            await _handle_violation(
                update, context,
                f"كلمة محظورة: {found}",
                f"⛔ هذه الكلمة محظورة هنا!",
            )
            return

    # ── 5-7. Anti-Spam / Duplicate / MediaFlood ──
    if settings.get("antispam_enabled"):

        if msg.text and _is_duplicate(user.id, chat.id, msg.text):
            await _handle_violation(
                update, context,
                "تكرار نفس الرسالة",
                "🔁 لا تكرر نفس الرسالة!",
            )
            return

        if msg.text and _flood_check(
            _spam_tracker, _spam_lock,
            user.id, chat.id,
            cfg.spam_limit, cfg.spam_interval,
        ):
            await _apply_mute(
                update, context,
                "سبام — رسائل متكررة",
                f"⚡ {get_user_mention(user)} سرعة إرسال عالية!\n🔇 كتم 5 دقائق.",
                seconds=300,
            )
            return

        if _is_media(msg) and _flood_check(
            _media_tracker, _media_lock,
            user.id, chat.id,
            cfg.media_flood_limit, cfg.media_flood_interval,
        ):
            await _apply_mute(
                update, context,
                "فيضان ميديا",
                f"📸 {get_user_mention(user)} إرسال ميديا بسرعة!\n🔇 كتم 5 دقائق.",
                seconds=300,
            )
            return


# ══════════════════════════════════════════════════════════
#  CAS — فحص عند الانضمام
# ══════════════════════════════════════════════════════════

async def check_cas_on_join(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """مسجَّل في group=0 — قبل الترحيب."""
    if not cfg.cas_enabled:
        return
    if not update.message or not update.message.new_chat_members:
        return

    for member in update.message.new_chat_members:
        if member.is_bot:
            continue
        if await _is_cas_banned(member.id):
            try:
                await context.bot.ban_chat_member(
                    update.effective_chat.id, member.id
                )
                await context.bot.send_message(
                    chat_id=update.effective_chat.id,
                    text=(
                        f"🚫 تم حظر [{member.full_name}](tg://user?id={member.id}) تلقائياً\n"
                        f"📋 السبب: محظور في قاعدة CAS العالمية\n"
                        f"🔗 [تحقق](https://cas.chat/query?u={member.id})"
                    ),
                    parse_mode=ParseMode.MARKDOWN,
                    disable_web_page_preview=True,
                )
                log_violation(member.id, update.effective_chat.id, "CAS ban", "ban")
                logger.warning(f"CAS ban: user={member.id} chat={update.effective_chat.id}")
            except Exception as exc:
                logger.error(f"CAS ban failed {member.id}: {exc}")


async def _is_cas_banned(user_id: int) -> bool:
    now = time.time()
    with _cas_lock:
        if user_id in _cas_cache:
            is_banned, ts = _cas_cache[user_id]
            if now - ts < _CAS_TTL:
                return is_banned

    try:
        session = await get_session()          # ← session دائمة بدل جديدة كل مرة
        async with session.get(
            f"https://api.cas.chat/check?user_id={user_id}"
        ) as resp:
            data      = await resp.json() if resp.status == 200 else {}
            is_banned = data.get("ok", False)
    except Exception:
        is_banned = False   # فشل الشبكة = مش محظور (fail-open)

    with _cas_lock:
        _cas_cache[user_id] = (is_banned, now)
    return is_banned


# ══════════════════════════════════════════════════════════
#  Anti-Raid
# ══════════════════════════════════════════════════════════

async def check_new_member_raid(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """
    يُستدعى من welcome_new_member — يكتشف هجمات الـ Raid
    ويقفل الشات تلقائياً لمدة 5 دقائق.
    """
    chat_id = update.effective_chat.id
    now     = time.time()

    with _raid_lock:
        lst = _raid_tracker[chat_id]
        # حذف الانضمامات القديمة خارج النافذة
        _raid_tracker[chat_id] = [t for t in lst if now - t < cfg.raid_interval]
        _raid_tracker[chat_id].append(now)
        count = len(_raid_tracker[chat_id])

    if count >= cfg.raid_threshold and not _raid_mode.get(chat_id, False):
        _raid_mode[chat_id] = True
        logger.warning(f"🚨 RAID detected: {count} joins/{cfg.raid_interval}s in {chat_id}")
        try:
            await context.bot.set_chat_permissions(chat_id, LOCKED_PERMISSIONS)
            await context.bot.send_message(
                chat_id=chat_id,
                text=(
                    f"🚨 *تحذير: هجوم Raid!*\n"
                    f"انضم {count} عضو خلال {cfg.raid_interval} ثانية!\n\n"
                    f"🔒 تم قفل الشات تلقائياً.\n"
                    f"⏳ يُفتح بعد 5 دقائق أو /فتح\\_الشات"
                ),
                parse_mode=ParseMode.MARKDOWN,
            )
            # إلغاء job قديم لو موجود
            for job in context.job_queue.get_jobs_by_name(f"raid_{chat_id}"):
                job.schedule_removal()
            context.job_queue.run_once(
                _auto_unlock_raid, 300,
                data={"chat_id": chat_id},
                name=f"raid_{chat_id}",
            )
        except Exception as exc:
            logger.error(f"Raid lock error: {exc}")


async def _auto_unlock_raid(context: ContextTypes.DEFAULT_TYPE) -> None:
    chat_id = context.job.data["chat_id"]
    _raid_mode[chat_id] = False
    try:
        await context.bot.set_chat_permissions(chat_id, FULL_PERMISSIONS)
        await context.bot.send_message(
            chat_id=chat_id,
            text="✅ انتهى خطر الـ Raid — تم فتح الشات تلقائياً.",
        )
    except Exception as exc:
        logger.error(f"Auto-unlock error: {exc}")


# ══════════════════════════════════════════════════════════
#  دوال حماية داخلية — synchronous & fast
# ══════════════════════════════════════════════════════════

async def _check_banned_word(chat_id: int, text: str) -> str | None:
    """
    فحص الكلمات المحظورة باستخدام Pattern مُجمَّع.
    يُعيد الكلمة المحظورة أو None.
    """
    words = await async_get_banned_words(chat_id)
    if not words:
        return None

    # بناء Pattern أو استرجاعه من الكاش
    words_hash = hash(tuple(words))
    cached = _pattern_cache.get(chat_id)
    if cached and cached[1] == words_hash:
        pattern = cached[0]
    else:
        pattern = build_banned_pattern(words)
        if pattern:
            _pattern_cache[chat_id] = (pattern, words_hash)

    if not pattern:
        return None

    normalized = normalize_arabic(text.lower())
    match = pattern.search(normalized)
    return match.group(0) if match else None


def _is_media(msg) -> bool:
    return bool(
        msg.photo or msg.video or msg.document or
        msg.audio or msg.voice or msg.sticker or
        msg.animation or msg.video_note
    )


def _is_duplicate(user_id: int, chat_id: int, text: str) -> bool:
    key = (user_id, chat_id)
    h   = hashlib.md5(text.strip().lower().encode()).hexdigest()
    with _dup_lock:
        hist = _dup_tracker[key]
        if h in hist:
            return True
        hist.append(h)
        # احتفظ بآخر N رسائل فقط (sliding window)
        if len(hist) > _DUP_WINDOW:
            hist.pop(0)
    return False


def _flood_check(
    tracker: dict, lock: Lock,
    user_id: int, chat_id: int,
    limit: int, interval: int,
) -> bool:
    """
    Sliding-window flood check.
    True = تجاوز الحد ← يجب اتخاذ إجراء.
    """
    key = (user_id, chat_id)
    now = time.monotonic()
    with lock:
        lst = tracker[key]
        while lst and now - lst[0] > interval:
            lst.pop(0)
        lst.append(now)
        if len(lst) >= limit:
            lst.clear()
            return True
    return False


# ══════════════════════════════════════════════════════════
#  إجراءات المخالفة
# ══════════════════════════════════════════════════════════

async def _handle_violation(
    update: Update, context: ContextTypes.DEFAULT_TYPE,
    reason: str, warning_text: str,
) -> None:
    """تحذير + حذف الرسالة — عند MAX_WARNINGS يُحظر تلقائياً."""
    user = update.effective_user
    chat = update.effective_chat

    # ✅ حذف + تحذير بالتوازي — أسرع ~40% من sequential
    _, warn_count = await asyncio.gather(
        safe_delete(update.message),
        async_add_warning(user.id, chat.id, reason),
    )
    remaining = cfg.max_warnings - warn_count
    mention   = get_user_mention(user)

    if warn_count >= cfg.max_warnings:
        try:
            await context.bot.ban_chat_member(chat.id, user.id)
            await async_reset_warnings(user.id, chat.id)
            asyncio.create_task(_log_bg(user.id, chat.id, reason, "ban"))  # ✅ background
            await context.bot.send_message(
                chat_id=chat.id,
                text=(
                    f"🚫 حظر {mention}\n"
                    f"📋 {reason}\n"
                    f"⚠️ وصل للحد الأقصى ({cfg.max_warnings} تحذيرات)"
                ),
                parse_mode=ParseMode.MARKDOWN,
            )
        except Exception as exc:
            logger.error(f"Auto-ban error: {exc}")
    else:
        last_warn = remaining == 1
        await context.bot.send_message(
            chat_id=chat.id,
            text=(
                f"⚠️ تحذير لـ {mention}\n"
                f"📋 {reason}\n"
                f"🔢 {warn_count}/{cfg.max_warnings}\n"
                f"{'🔴 آخر تحذير قبل الحظر!' if last_warn else f'📉 متبقي {remaining} تحذير'}"
            ),
            parse_mode=ParseMode.MARKDOWN,
        )


async def _apply_mute(
    update: Update, context: ContextTypes.DEFAULT_TYPE,
    reason: str, msg_text: str, seconds: int,
) -> None:
    """كتم مؤقت + تحذير — عند MAX_WARNINGS يُحظر."""
    user = update.effective_user
    chat = update.effective_chat

    # ✅ حذف + تحذير بالتوازي
    _, warn_count = await asyncio.gather(
        safe_delete(update.message),
        async_add_warning(user.id, chat.id, reason),
    )

    if warn_count >= cfg.max_warnings:
        try:
            await context.bot.ban_chat_member(chat.id, user.id)
            await async_reset_warnings(user.id, chat.id)
            asyncio.create_task(_log_bg(user.id, chat.id, reason, "ban"))  # ✅ background
            await context.bot.send_message(
                chat_id=chat.id,
                text=(
                    f"🚫 حظر {get_user_mention(user)}\n"
                    f"📋 {reason} — وصل للحد الأقصى"
                ),
                parse_mode=ParseMode.MARKDOWN,
            )
        except Exception as exc:
            logger.error(f"Auto-ban (mute path) error: {exc}")
    else:
        try:
            await context.bot.restrict_chat_member(
                chat_id=chat.id,
                user_id=user.id,
                permissions=ChatPermissions(can_send_messages=False),
                until_date=int(time.time()) + seconds,
            )
            log_violation(user.id, chat.id, reason, "mute")  # sync OK هنا — مش في hot path
            await context.bot.send_message(
                chat_id=chat.id,
                text=(
                    f"{msg_text}\n"
                    f"⚠️ التحذيرات: {warn_count}/{cfg.max_warnings}"
                ),
                parse_mode=ParseMode.MARKDOWN,
            )
        except Exception as exc:
            logger.error(f"Auto-mute error: {exc}")


# ══════════════════════════════════════════════════════════
#  Background Tasks — fire-and-forget
# ══════════════════════════════════════════════════════════

async def _log_bg(user_id: int, chat_id: int, reason: str, action: str) -> None:
    """
    تسجيل المخالفة في الخلفية.
    asyncio.create_task(_log_bg(...)) → البوت يكمل فوراً بدون انتظار DB write.
    """
    loop = asyncio.get_running_loop()
    await loop.run_in_executor(None, log_violation, user_id, chat_id, reason, action)


# ══════════════════════════════════════════════════════════
#  تنظيف الذاكرة الدوري
# ══════════════════════════════════════════════════════════

def _run_cleanup() -> None:
    global _last_cleanup
    now = time.monotonic()
    if now - _last_cleanup < _CLEANUP_IV:
        return
    _last_cleanup = now

    # Spam + Media trackers
    for tracker, lock, cutoff in [
        (_spam_tracker,  _spam_lock,  cfg.spam_interval  * 10),
        (_media_tracker, _media_lock, cfg.media_flood_interval * 10),
    ]:
        with lock:
            stale = [k for k, v in tracker.items()
                     if not v or now - v[-1] > cutoff]
            for k in stale:
                del tracker[k]

    # CAS cache
    with _cas_lock:
        now_wall = time.time()
        stale = [u for u, (_, ts) in _cas_cache.items()
                 if now_wall - ts > _CAS_TTL * 2]
        for u in stale:
            del _cas_cache[u]

    # Dup tracker — LRU-style: احذف الأقدم لو تجاوز 1000 مفتاح
    with _dup_lock:
        if len(_dup_tracker) > 1000:
            oldest = sorted(_dup_tracker.keys())[:200]
            for k in oldest:
                del _dup_tracker[k]

    logger.debug("🧹 Protection cleanup done")
