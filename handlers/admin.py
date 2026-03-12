"""
╔══════════════════════════════════════════════════════════╗
║          handlers/admin.py — أوامر الإدارة              ║
║  • Cache Invalidation بعد promote/demote                 ║
║  • /إحصائيات — نشاط الجروب اليوم                        ║
║  • /جدول — رسائل مجدولة                                 ║
║  • Rate Limiting على كل أمر إداري                       ║
╚══════════════════════════════════════════════════════════╝
"""

from __future__ import annotations

import logging
import time

from telegram import Update, ChatPermissions, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from config import cfg
from middlewares.rate_limiter import admin_limiter
from utils.helpers import (
    is_admin, is_owner, get_user_mention,
    invalidate_admin_cache,
    FULL_PERMISSIONS, LOCKED_PERMISSIONS, format_duration,
)
from utils.database import (
    add_warning, get_warnings, reset_warnings,
    get_setting, update_setting,
    add_banned_word, remove_banned_word, get_banned_words,
    set_chat_lock, is_chat_locked, get_top_members,
    get_chat_violations_today, get_violation_history,
    get_top_players,
)

logger = logging.getLogger(__name__)


# ══════════════════════════════════════════════════════════
#  دوال مساعدة داخلية
# ══════════════════════════════════════════════════════════

def _get_target(update: Update) -> tuple:
    """استخراج المستخدم المستهدف من الرد أو المنشن."""
    msg = update.message
    if not msg:
        return None, None

    # رد على رسالة
    if msg.reply_to_message and msg.reply_to_message.from_user:
        return msg.reply_to_message.from_user, None

    # text_mention أو mention
    for entity, text in msg.parse_entities(["mention", "text_mention"]).items():
        if entity.type == "text_mention":
            return entity.user, None
        if entity.type == "mention":
            return None, text.lstrip("@")

    # @username في نص الأمر
    parts = (msg.text or "").split()
    if len(parts) > 1 and parts[1].startswith("@"):
        return None, parts[1].lstrip("@")

    return None, None


async def _resolve_target(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> tuple[int | None, str | None]:
    """(user_id, mention_markdown) أو (None, None) لو ما لقى."""
    user, username = _get_target(update)
    chat_id = update.effective_chat.id
    try:
        if user:
            return user.id, get_user_mention(user)
        if username:
            member = await context.bot.get_chat_member(chat_id, f"@{username}")
            return member.user.id, get_user_mention(member.user)
    except Exception as exc:
        await update.message.reply_text(f"❌ لم أجد المستخدم: {exc}")
    return None, None


async def _require_admin(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> bool:
    """False + رسالة رفض لو مش مشرف."""
    if not await is_admin(update, context):
        await update.message.reply_text("⛔ هذا الأمر للمشرفين فقط!")
        return False
    return True


async def _check_rate(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> bool:
    """False + رسالة لو تجاوز حد الأوامر."""
    user = update.effective_user
    chat = update.effective_chat
    if not admin_limiter.is_allowed(user.id, chat.id):
        await update.message.reply_text("⏳ أبطئ قليلاً في الأوامر!")
        return False
    return True


# ══════════════════════════════════════════════════════════
#  حظر / رفع حظر / طرد
# ══════════════════════════════════════════════════════════

async def cmd_ban(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/حظر — حظر مستخدم."""
    if not await _require_admin(update, context):
        return
    if not await _check_rate(update, context):
        return

    uid, mention = await _resolve_target(update, context)
    if not uid:
        await update.message.reply_text(
            "📌 الاستخدام: /حظر (رد على رسالة) أو /حظر @المستخدم [السبب]"
        )
        return

    parts  = update.message.text.split(None, 2)
    reason = parts[-1] if len(parts) > 2 else "لم يُذكر"

    try:
        await context.bot.ban_chat_member(update.effective_chat.id, uid)
        invalidate_admin_cache(update.effective_chat.id)
        await update.message.reply_text(
            f"🚫 *تم حظر* {mention}\n📋 السبب: {reason}",
            parse_mode=ParseMode.MARKDOWN,
        )
        logger.info(f"Ban: {uid} in {update.effective_chat.id} — {reason}")
    except Exception as exc:
        await update.message.reply_text(f"❌ فشل الحظر: {exc}")


async def cmd_unban(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/رفع_الحظر."""
    if not await _require_admin(update, context):
        return

    uid, mention = await _resolve_target(update, context)
    if not uid:
        await update.message.reply_text("📌 الاستخدام: /رفع_الحظر @المستخدم")
        return

    try:
        await context.bot.unban_chat_member(
            update.effective_chat.id, uid, only_if_banned=True
        )
        await update.message.reply_text(
            f"✅ *تم رفع الحظر عن* {mention}",
            parse_mode=ParseMode.MARKDOWN,
        )
    except Exception as exc:
        await update.message.reply_text(f"❌ فشل رفع الحظر: {exc}")


async def cmd_kick(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/طرد — طرد بدون حظر دائم."""
    if not await _require_admin(update, context):
        return

    uid, mention = await _resolve_target(update, context)
    if not uid:
        await update.message.reply_text("📌 الاستخدام: /طرد (رد على رسالة)")
        return

    parts  = update.message.text.split(None, 2)
    reason = parts[-1] if len(parts) > 2 else "لم يُذكر"

    try:
        chat_id = update.effective_chat.id
        await context.bot.ban_chat_member(chat_id, uid)
        await context.bot.unban_chat_member(chat_id, uid, only_if_banned=True)
        await update.message.reply_text(
            f"👢 *تم طرد* {mention}\n📋 السبب: {reason}",
            parse_mode=ParseMode.MARKDOWN,
        )
    except Exception as exc:
        await update.message.reply_text(f"❌ فشل الطرد: {exc}")


# ══════════════════════════════════════════════════════════
#  كتم / رفع كتم
# ══════════════════════════════════════════════════════════

async def cmd_mute(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/كتم [دقائق] — كتم مستخدم."""
    if not await _require_admin(update, context):
        return

    uid, mention = await _resolve_target(update, context)
    if not uid:
        await update.message.reply_text(
            "📌 الاستخدام: /كتم (رد) أو /كتم @المستخدم [دقائق]"
        )
        return

    # استخراج المدة
    parts   = update.message.text.split()
    minutes = 0
    for p in parts[1:]:
        if p.isdigit():
            minutes = int(p)
            break

    until = int(time.time()) + minutes * 60 if minutes else 0

    try:
        await context.bot.restrict_chat_member(
            update.effective_chat.id, uid,
            permissions=ChatPermissions(can_send_messages=False),
            until_date=until if minutes else None,
        )
        duration = format_duration(minutes * 60) if minutes else "دائم"
        await update.message.reply_text(
            f"🔇 *كتم* {mention}\n⏱️ المدة: {duration}",
            parse_mode=ParseMode.MARKDOWN,
        )
    except Exception as exc:
        await update.message.reply_text(f"❌ فشل الكتم: {exc}")


async def cmd_unmute(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/رفع_الكتم."""
    if not await _require_admin(update, context):
        return

    uid, mention = await _resolve_target(update, context)
    if not uid:
        await update.message.reply_text("📌 رد على رسالة العضو")
        return

    try:
        await context.bot.restrict_chat_member(
            update.effective_chat.id, uid, permissions=FULL_PERMISSIONS
        )
        await update.message.reply_text(
            f"🔊 *تم رفع الكتم عن* {mention}",
            parse_mode=ParseMode.MARKDOWN,
        )
    except Exception as exc:
        await update.message.reply_text(f"❌ فشل رفع الكتم: {exc}")


# ══════════════════════════════════════════════════════════
#  تحذيرات
# ══════════════════════════════════════════════════════════

async def cmd_warn(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/تحذير [سبب]."""
    if not await _require_admin(update, context):
        return

    uid, mention = await _resolve_target(update, context)
    if not uid:
        await update.message.reply_text("📌 رد على رسالة العضو")
        return

    parts  = update.message.text.split(None, 2)
    reason = parts[-1] if len(parts) > 2 else "مخالفة القوانين"

    count = add_warning(uid, update.effective_chat.id, reason)
    remaining = cfg.max_warnings - count

    if count >= cfg.max_warnings:
        try:
            await context.bot.ban_chat_member(update.effective_chat.id, uid)
            reset_warnings(uid, update.effective_chat.id)
            invalidate_admin_cache(update.effective_chat.id)
            await update.message.reply_text(
                f"🚫 *حظر تلقائي!* {mention}\n"
                f"📋 {reason}\n"
                f"⚠️ وصل للحد الأقصى ({cfg.max_warnings} تحذيرات)",
                parse_mode=ParseMode.MARKDOWN,
            )
        except Exception as exc:
            await update.message.reply_text(f"❌ خطأ في الحظر: {exc}")
    else:
        await update.message.reply_text(
            f"⚠️ *تحذير* {mention}\n"
            f"📋 {reason}\n"
            f"🔢 {count}/{cfg.max_warnings}\n"
            f"{'🔴 آخر تحذير!' if remaining == 1 else f'📉 متبقي {remaining}'}",
            parse_mode=ParseMode.MARKDOWN,
        )


async def cmd_unwarn(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/إزالة_التحذير."""
    if not await _require_admin(update, context):
        return

    uid, mention = await _resolve_target(update, context)
    if not uid:
        await update.message.reply_text("📌 رد على رسالة العضو")
        return

    reset_warnings(uid, update.effective_chat.id)
    await update.message.reply_text(
        f"✅ تم مسح تحذيرات {mention}",
        parse_mode=ParseMode.MARKDOWN,
    )


async def cmd_warnings(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/التحذيرات — عرض تحذيرات عضو."""
    uid, _ = await _resolve_target(update, context)
    if not uid:
        uid = update.effective_user.id

    count   = get_warnings(uid, update.effective_chat.id)
    history = get_violation_history(uid, update.effective_chat.id, limit=5)

    text = (
        f"📋 *التحذيرات*\n"
        f"🆔 `{uid}`\n"
        f"🔢 {count}/{cfg.max_warnings}\n"
    )
    if history:
        text += "\n*آخر المخالفات:*\n"
        for v in history:
            text += f"• {v['reason']} ({v['action']})\n"

    await update.message.reply_text(text, parse_mode=ParseMode.MARKDOWN)


# ══════════════════════════════════════════════════════════
#  تثبيت
# ══════════════════════════════════════════════════════════

async def cmd_pin(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/تثبيت — تثبيت رسالة."""
    if not await _require_admin(update, context):
        return
    if not update.message.reply_to_message:
        await update.message.reply_text("📌 رد على الرسالة المراد تثبيتها")
        return
    try:
        await context.bot.pin_chat_message(
            update.effective_chat.id,
            update.message.reply_to_message.message_id,
            disable_notification=False,
        )
        await update.message.reply_text("📌 تم التثبيت!")
    except Exception as exc:
        await update.message.reply_text(f"❌ فشل التثبيت: {exc}")


async def cmd_unpin(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/الغاء_التثبيت."""
    if not await _require_admin(update, context):
        return
    try:
        if update.message.reply_to_message:
            await context.bot.unpin_chat_message(
                update.effective_chat.id,
                update.message.reply_to_message.message_id,
            )
        else:
            await context.bot.unpin_chat_message(update.effective_chat.id)
        await update.message.reply_text("✅ تم إلغاء التثبيت!")
    except Exception as exc:
        await update.message.reply_text(f"❌ فشل إلغاء التثبيت: {exc}")


# ══════════════════════════════════════════════════════════
#  كلمات محظورة
# ══════════════════════════════════════════════════════════

async def cmd_add_word(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _require_admin(update, context):
        return
    parts = update.message.text.split(None, 1)
    if len(parts) < 2:
        await update.message.reply_text("📌 الاستخدام: /حظر_كلمة الكلمة")
        return
    word = parts[1].strip()
    if add_banned_word(update.effective_chat.id, word):
        await update.message.reply_text(
            f"✅ تم حظر: `{word}`", parse_mode=ParseMode.MARKDOWN
        )
    else:
        await update.message.reply_text("ℹ️ الكلمة موجودة مسبقاً")


async def cmd_remove_word(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _require_admin(update, context):
        return
    parts = update.message.text.split(None, 1)
    if len(parts) < 2:
        await update.message.reply_text("📌 الاستخدام: /رفع_حظر_كلمة الكلمة")
        return
    word = parts[1].strip()
    if remove_banned_word(update.effective_chat.id, word):
        await update.message.reply_text(
            f"✅ تم رفع حظر: `{word}`", parse_mode=ParseMode.MARKDOWN
        )
    else:
        await update.message.reply_text("❌ الكلمة غير موجودة!")


async def cmd_banned_words(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    words = get_banned_words(update.effective_chat.id)
    if not words:
        await update.message.reply_text("📋 لا توجد كلمات محظورة حالياً")
        return
    text = "📋 *الكلمات المحظورة:*\n" + "\n".join(f"• `{w}`" for w in words)
    await update.message.reply_text(text, parse_mode=ParseMode.MARKDOWN)


# ══════════════════════════════════════════════════════════
#  قفل / فتح الشات
# ══════════════════════════════════════════════════════════

async def cmd_lock_chat(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _require_admin(update, context):
        return
    try:
        await context.bot.set_chat_permissions(
            update.effective_chat.id, LOCKED_PERMISSIONS
        )
        set_chat_lock(update.effective_chat.id, True)
        await update.message.reply_text("🔒 تم قفل الشات — لا أحد يستطيع الإرسال")
    except Exception as exc:
        await update.message.reply_text(f"❌ {exc}")


async def cmd_unlock_chat(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _require_admin(update, context):
        return
    try:
        await context.bot.set_chat_permissions(
            update.effective_chat.id, FULL_PERMISSIONS
        )
        set_chat_lock(update.effective_chat.id, False)
        await update.message.reply_text("🔓 تم فتح الشات — الكل يستطيع الإرسال")
    except Exception as exc:
        await update.message.reply_text(f"❌ {exc}")


# ══════════════════════════════════════════════════════════
#  الإعدادات
# ══════════════════════════════════════════════════════════

_SETTINGS_LABELS = {
    "welcome_enabled":    "👋 الترحيب",
    "antilink_enabled":   "🔗 حظر الروابط + Forward",
    "antispam_enabled":   "🚫 مكافحة السبام",
    "antiword_enabled":   "🤬 الكلمات المحظورة",
    "quran_enabled":      "📖 آيات القرآن",
    "captcha_enabled":    "🔐 Captcha للأعضاء الجدد",
    "mediaflood_enabled": "📸 حظر فيضان الميديا",
}


async def cmd_toggle_setting(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """/إعدادات — لوحة تحكم تفاعلية."""
    if not await _require_admin(update, context):
        return
    await _render_settings(update.message, update.effective_chat.id)


async def _render_settings(msg, chat_id: int) -> None:
    buttons = []
    for key, label in _SETTINGS_LABELS.items():
        val  = get_setting(chat_id, key)
        icon = "✅" if val else "❌"
        buttons.append([
            InlineKeyboardButton(f"{icon} {label}", callback_data=f"toggle_{key}")
        ])
    locked    = is_chat_locked(chat_id)
    lock_icon = "🔒" if locked else "🔓"
    buttons.append([
        InlineKeyboardButton(
            f"{lock_icon} الشات: {'مقفول' if locked else 'مفتوح'}",
            callback_data="toggle_chat_locked",
        )
    ])
    buttons.append([
        InlineKeyboardButton("🔄 تحديث", callback_data="refresh_settings")
    ])

    await msg.reply_text(
        "⚙️ *لوحة إعدادات الجروب*\nاضغط لتغيير أي إعداد:",
        reply_markup=InlineKeyboardMarkup(buttons),
        parse_mode=ParseMode.MARKDOWN,
    )


async def toggle_callback(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    query = update.callback_query
    await query.answer()

    if not await is_admin(update, context):
        await query.answer("⛔ للمشرفين فقط!", show_alert=True)
        return

    chat_id = update.effective_chat.id
    data    = query.data

    if data == "refresh_settings":
        pass   # إعادة رسم فقط

    elif data == "toggle_chat_locked":
        locked = is_chat_locked(chat_id)
        try:
            if locked:
                await context.bot.set_chat_permissions(chat_id, FULL_PERMISSIONS)
                set_chat_lock(chat_id, False)
            else:
                await context.bot.set_chat_permissions(chat_id, LOCKED_PERMISSIONS)
                set_chat_lock(chat_id, True)
        except Exception as exc:
            await query.answer(f"❌ {exc}", show_alert=True)
            return

    else:
        key = data.removeprefix("toggle_")
        if key in _SETTINGS_LABELS:
            update_setting(chat_id, key, not get_setting(chat_id, key))

    # إعادة رسم اللوحة
    buttons = []
    for key, label in _SETTINGS_LABELS.items():
        val  = get_setting(chat_id, key)
        icon = "✅" if val else "❌"
        buttons.append([
            InlineKeyboardButton(f"{icon} {label}", callback_data=f"toggle_{key}")
        ])
    locked    = is_chat_locked(chat_id)
    lock_icon = "🔒" if locked else "🔓"
    buttons.append([
        InlineKeyboardButton(
            f"{lock_icon} الشات: {'مقفول' if locked else 'مفتوح'}",
            callback_data="toggle_chat_locked",
        )
    ])
    buttons.append([InlineKeyboardButton("🔄 تحديث", callback_data="refresh_settings")])

    try:
        await query.edit_message_reply_markup(
            reply_markup=InlineKeyboardMarkup(buttons)
        )
    except Exception:
        pass


# ══════════════════════════════════════════════════════════
#  معلومات
# ══════════════════════════════════════════════════════════

async def cmd_info(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/معلومات — معلومات عضو."""
    uid, _ = await _resolve_target(update, context)
    if not uid:
        uid = update.effective_user.id

    try:
        member = await context.bot.get_chat_member(update.effective_chat.id, uid)
        user   = member.user
        status_map = {
            "creator":       "👑 مالك",
            "administrator": "🔧 مشرف",
            "member":        "👤 عضو",
            "restricted":    "🔇 مقيّد",
            "left":          "🚪 غادر",
            "kicked":        "🚫 محظور",
        }
        warns = get_warnings(uid, update.effective_chat.id)
        await update.message.reply_text(
            f"👤 *معلومات العضو*\n"
            f"━━━━━━━━━━━━━━━\n"
            f"📛 الاسم: {user.full_name}\n"
            f"🆔 المعرف: `{user.id}`\n"
            f"📱 اليوزر: {'@' + user.username if user.username else 'لا يوجد'}\n"
            f"🎭 الحالة: {status_map.get(member.status, member.status)}\n"
            f"⚠️ التحذيرات: {warns}/{cfg.max_warnings}\n"
            f"🤖 بوت: {'نعم' if user.is_bot else 'لا'}",
            parse_mode=ParseMode.MARKDOWN,
        )
    except Exception as exc:
        await update.message.reply_text(f"❌ خطأ: {exc}")


async def cmd_group_info(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """/معلومات_الجروب — إحصائيات الجروب."""
    chat = update.effective_chat
    try:
        count   = await context.bot.get_chat_member_count(chat.id)
        locked  = is_chat_locked(chat.id)
        top     = get_top_members(chat.id, 3)

        top_text = ""
        if top:
            medals   = ["🥇", "🥈", "🥉"]
            top_text = "\n\n🏆 *الأكثر نشاطاً:*\n"
            for i, m in enumerate(top):
                top_text += f"{medals[i]} `{m['user_id']}` — {m['message_count']} رسالة\n"

        await update.message.reply_text(
            f"📊 *معلومات الجروب*\n"
            f"━━━━━━━━━━━━━━━\n"
            f"📛 الاسم: {chat.title}\n"
            f"🆔 المعرف: `{chat.id}`\n"
            f"👥 الأعضاء: {count:,}\n"
            f"📱 اليوزر: {'@' + chat.username if chat.username else 'خاص'}\n"
            f"🔒 الحالة: {'مقفول 🔒' if locked else 'مفتوح 🔓'}"
            f"{top_text}",
            parse_mode=ParseMode.MARKDOWN,
        )
    except Exception as exc:
        await update.message.reply_text(f"❌ خطأ: {exc}")


# ══════════════════════════════════════════════════════════
#  إحصائيات — جديد
# ══════════════════════════════════════════════════════════

async def cmd_stats(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/إحصائيات — تقرير نشاط الجروب اليوم."""
    if not await _require_admin(update, context):
        return

    chat    = update.effective_chat
    chat_id = chat.id

    try:
        member_count     = await context.bot.get_chat_member_count(chat_id)
        violations_today = get_chat_violations_today(chat_id)
        top_members      = get_top_members(chat_id, 3)
        top_players      = get_top_players(chat_id, 3)

        members_text = ""
        if top_members:
            members_text = "\n💬 *أكثر المتحدثين:*\n"
            for i, m in enumerate(top_members, 1):
                members_text += f"{i}. `{m['user_id']}` — {m['message_count']:,} رسالة\n"

        players_text = ""
        if top_players:
            medals       = ["🥇", "🥈", "🥉"]
            players_text = "\n🎮 *أبطال الألعاب:*\n"
            for i, p in enumerate(top_players):
                name = p.get("username") or f"User {p['user_id']}"
                players_text += f"{medals[i]} {name} — {p['wins']} 🏆\n"

        await update.message.reply_text(
            f"📊 *إحصائيات {chat.title}*\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"👥 الأعضاء: {member_count:,}\n"
            f"⚠️ مخالفات اليوم: {violations_today}\n"
            f"🔒 الشات: {'مقفول' if is_chat_locked(chat_id) else 'مفتوح'}"
            f"{members_text}"
            f"{players_text}",
            parse_mode=ParseMode.MARKDOWN,
        )
    except Exception as exc:
        await update.message.reply_text(f"❌ خطأ: {exc}")


# ══════════════════════════════════════════════════════════
#  رسائل مجدولة — جديد
# ══════════════════════════════════════════════════════════

async def cmd_schedule(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    /جدول [دقائق] [نص الرسالة]
    مثال: /جدول 30 تذكير: الاجتماع بعد نصف ساعة!
    """
    if not await _require_admin(update, context):
        return

    parts = update.message.text.split(None, 2)
    if len(parts) < 3 or not parts[1].isdigit():
        await update.message.reply_text(
            "📌 الاستخدام:\n"
            "/جدول [دقائق] [الرسالة]\n\n"
            "مثال: /جدول 30 اجتماع بعد نصف ساعة!"
        )
        return

    minutes = int(parts[1])
    message = parts[2]
    chat_id = update.effective_chat.id

    if minutes < 1 or minutes > 10080:   # max أسبوع
        await update.message.reply_text("⚠️ المدة يجب أن تكون بين 1 دقيقة و7 أيام")
        return

    context.job_queue.run_once(
        _send_scheduled,
        minutes * 60,
        data={"chat_id": chat_id, "text": message},
        name=f"sched_{chat_id}_{int(time.time())}",
    )

    await update.message.reply_text(
        f"✅ *تم الجدولة!*\n"
        f"📢 الرسالة ستُرسل بعد {format_duration(minutes * 60)}\n"
        f"📝 النص: {message[:50]}{'...' if len(message) > 50 else ''}",
        parse_mode=ParseMode.MARKDOWN,
    )


async def _send_scheduled(context: ContextTypes.DEFAULT_TYPE) -> None:
    data = context.job.data
    try:
        await context.bot.send_message(
            chat_id=data["chat_id"],
            text=f"📢 {data['text']}",
        )
    except Exception as exc:
        logger.error(f"Scheduled message error: {exc}")


# ══════════════════════════════════════════════════════════
#  ترقية / تخفيض — مع cache invalidation
# ══════════════════════════════════════════════════════════

async def cmd_promote(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/ترقية — رفع عضو لمشرف (المالك فقط)."""
    if not await is_owner(update):
        await update.message.reply_text("⛔ للمالك فقط!")
        return

    uid, mention = await _resolve_target(update, context)
    if not uid:
        await update.message.reply_text("📌 رد على رسالة العضو المراد ترقيته")
        return

    try:
        await context.bot.promote_chat_member(
            update.effective_chat.id, uid,
            can_delete_messages = True,
            can_restrict_members= True,
            can_pin_messages    = True,
            can_invite_users    = True,
            can_manage_chat     = True,
        )
        invalidate_admin_cache(update.effective_chat.id)   # ✅ مسح الكاش
        await update.message.reply_text(
            f"⬆️ تمت ترقية {mention} لمشرف! 🎉",
            parse_mode=ParseMode.MARKDOWN,
        )
    except Exception as exc:
        await update.message.reply_text(f"❌ فشل الترقية: {exc}")


async def cmd_demote(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/تخفيض — إزالة الإشراف (المالك فقط)."""
    if not await is_owner(update):
        await update.message.reply_text("⛔ للمالك فقط!")
        return

    uid, mention = await _resolve_target(update, context)
    if not uid:
        await update.message.reply_text("📌 رد على رسالة المشرف")
        return

    try:
        await context.bot.promote_chat_member(
            update.effective_chat.id, uid,
            can_delete_messages = False,
            can_restrict_members= False,
            can_pin_messages    = False,
            can_invite_users    = False,
            can_manage_chat     = False,
        )
        invalidate_admin_cache(update.effective_chat.id)   # ✅ مسح الكاش
        await update.message.reply_text(
            f"⬇️ تم تخفيض {mention} لعضو عادي",
            parse_mode=ParseMode.MARKDOWN,
        )
    except Exception as exc:
        await update.message.reply_text(f"❌ فشل التخفيض: {exc}")


async def cmd_set_owner(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/رفع_مالك — صلاحيات مالك مشترك."""
    if not await is_owner(update):
        await update.message.reply_text("⛔ للمالك الأصلي فقط!")
        return

    uid, mention = await _resolve_target(update, context)
    if not uid:
        await update.message.reply_text("📌 رد على رسالة العضو")
        return

    try:
        await context.bot.promote_chat_member(
            update.effective_chat.id, uid,
            can_delete_messages = True,
            can_restrict_members= True,
            can_pin_messages    = True,
            can_invite_users    = True,
            can_manage_chat     = True,
            can_post_messages   = True,
            can_edit_messages   = True,
            is_anonymous        = False,
        )
        invalidate_admin_cache(update.effective_chat.id)
        await update.message.reply_text(
            f"👑 تم رفع {mention} لصلاحيات مالك مشترك!",
            parse_mode=ParseMode.MARKDOWN,
        )
    except Exception as exc:
        await update.message.reply_text(f"❌ فشل رفع المالك: {exc}")


# ══════════════════════════════════════════════════════════
#  القوانين المخصصة — المشرف يكتبها وتُحفظ في الـ DB
# ══════════════════════════════════════════════════════════

from utils.database import get_custom_rules, set_custom_rules


async def cmd_set_rules(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    /تعديل_القوانين — المشرف يكتب قوانين مخصصة للجروب.
    الاستخدام:
      /تعديل_القوانين
      1- الاحترام المتبادل
      2- ممنوع الإعلانات
      ...
    """
    if not await _require_admin(update, context):
        return

    parts = update.message.text.split(None, 1)
    if len(parts) < 2 or not parts[1].strip():
        await update.message.reply_text(
            "📌 *كيف تضع قوانين مخصصة:*\n\n"
            "اكتب الأمر ثم القوانين مباشرة:\n\n"
            "```\n/تعديل_القوانين\n"
            "1- الاحترام المتبادل\n"
            "2- ممنوع الإعلانات\n"
            "3- اللغة العربية فقط\n"
            "```\n\n"
            "📋 /قواعد — لعرض القوانين الحالية",
            parse_mode=ParseMode.MARKDOWN,
        )
        return

    rules_text = parts[1].strip()
    # حد أقصى 2000 حرف
    if len(rules_text) > 2000:
        await update.message.reply_text(
            f"⚠️ القوانين طويلة جداً! ({len(rules_text)} حرف)\n"
            "الحد الأقصى 2000 حرف."
        )
        return

    chat_id = update.effective_chat.id
    set_custom_rules(chat_id, rules_text)

    await update.message.reply_text(
        "✅ *تم حفظ قوانين الجروب!*\n\n"
        "اكتب /قواعد لعرضها للأعضاء 📋",
        parse_mode=ParseMode.MARKDOWN,
    )


async def cmd_clear_rules(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/حذف_القوانين — حذف القوانين المخصصة والعودة للافتراضية."""
    if not await _require_admin(update, context):
        return

    chat_id = update.effective_chat.id
    set_custom_rules(chat_id, "")
    await update.message.reply_text(
        "✅ تم حذف القوانين المخصصة — ستُعرض القوانين الافتراضية عند /قواعد"
    )


# ══════════════════════════════════════════════════════════
#  تنظيف الجروب — حذف رسائل متعددة دفعة واحدة
# ══════════════════════════════════════════════════════════

async def cmd_purge(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    /تنظيف [عدد] — حذف آخر N رسالة (للمشرفين).
    مثال: /تنظيف 20
    """
    if not await _require_admin(update, context):
        return

    parts = update.message.text.split()
    try:
        count = min(int(parts[1]), 100) if len(parts) > 1 else 10
    except ValueError:
        count = 10

    chat_id = update.effective_chat.id
    msg_id  = update.message.message_id
    deleted = 0

    # حذف من رسالة الأمر للخلف
    ids_to_delete = list(range(msg_id, msg_id - count - 1, -1))
    for mid in ids_to_delete:
        try:
            await context.bot.delete_message(chat_id, mid)
            deleted += 1
        except Exception:
            pass

    if deleted:
        confirm = await context.bot.send_message(
            chat_id, f"🗑️ تم حذف {deleted} رسالة"
        )
        import asyncio
        await asyncio.sleep(3)
        try:
            await confirm.delete()
        except Exception:
            pass


# ══════════════════════════════════════════════════════════
#  نسخ احتياطي — يرسل DB للمالك
# ══════════════════════════════════════════════════════════

async def cmd_backup(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/نسخة_احتياطية — يرسل DB للمالك (المالك فقط)."""
    if not await is_owner(update):
        await update.message.reply_text("⛔ للمالك فقط!")
        return

    from utils.database import backup_database
    path = backup_database()
    if not path:
        await update.message.reply_text("❌ فشل عمل النسخة الاحتياطية!")
        return

    try:
        with open(path, "rb") as f:
            await context.bot.send_document(
                chat_id  = update.effective_user.id,
                document = f,
                filename = path,
                caption  = f"💾 نسخة احتياطية — {path}",
            )
        import os; os.remove(path)
        await update.message.reply_text("✅ تم إرسال النسخة الاحتياطية لخاصك!")
    except Exception as exc:
        await update.message.reply_text(f"❌ خطأ في الإرسال: {exc}")
