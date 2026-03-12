"""
╔══════════════════════════════════════════════════════════╗
║         handlers/captcha.py — نظام التحقق Captcha       ║
║                                                          ║
║  Pipeline:                                               ║
║   1. عضو جديد → سؤال رياضي عشوائي + زر الإجابة        ║
║   2. المستخدم يضغط الزر الصح → يدخل الجروب              ║
║   3. مدة الإجابة = captcha_timeout ثانية                ║
║   4. انتهاء الوقت بدون إجابة → طرد تلقائي               ║
╚══════════════════════════════════════════════════════════╝
"""

from __future__ import annotations

import asyncio
import logging
import random

from telegram import (
    ChatPermissions, InlineKeyboardButton,
    InlineKeyboardMarkup, Update,
)
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from config import cfg
from utils.database import get_setting
from utils.helpers import FULL_PERMISSIONS, LOCKED_PERMISSIONS

logger = logging.getLogger(__name__)

# ── مخزن Captcha النشطة: user_id → {chat_id, answer, msg_id}
_pending: dict[int, dict] = {}

# أسئلة رياضية بسيطة — (نص السؤال، الإجابة الصح، الخيارات الخاطئة)
_QUESTIONS: list[tuple[str, int, list[int]]] = [
    ("كم يساوي ٣ + ٥ ؟",  8,  [6, 7, 9]),
    ("كم يساوي ٤ × ٣ ؟",  12, [10, 11, 13]),
    ("كم يساوي ١٠ - ٤ ؟",  6,  [5, 7, 8]),
    ("كم يساوي ٢ × ٧ ؟",  14, [12, 13, 15]),
    ("كم يساوي ٩ + ٦ ؟",  15, [13, 14, 16]),
    ("كم يساوي ٢٠ ÷ ٤ ؟",  5,  [4, 6, 8]),
    ("كم يساوي ٧ + ٨ ؟",  15, [13, 14, 16]),
    ("كم يساوي ٥ × ٥ ؟",  25, [20, 24, 26]),
]


async def captcha_on_join(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """
    مسجَّل في group=0 بعد CAS وقبل الترحيب.
    يُرسل سؤال Captcha للعضو الجديد لو الميزة مُفعَّلة.
    """
    if not cfg.captcha_enabled:
        return
    if not update.message or not update.message.new_chat_members:
        return

    chat_id = update.effective_chat.id
    if not get_setting(chat_id, "captcha_enabled"):
        return

    for member in update.message.new_chat_members:
        if member.is_bot:
            continue
        await _send_captcha(context, chat_id, member.id, member.full_name)


async def _send_captcha(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    user_id: int,
    user_name: str,
) -> None:
    """يكتم العضو ويرسل له سؤال Captcha."""

    # كتم العضو مؤقتاً
    try:
        await context.bot.restrict_chat_member(
            chat_id    = chat_id,
            user_id    = user_id,
            permissions= ChatPermissions(can_send_messages=False),
        )
    except Exception as exc:
        logger.warning(f"Captcha restrict failed {user_id}: {exc}")
        return

    # اختيار سؤال عشوائي
    q_text, correct, wrong_opts = random.choice(_QUESTIONS)
    options = wrong_opts[:3] + [correct]
    random.shuffle(options)

    mention = f"[{user_name}](tg://user?id={user_id})"
    buttons = [
        [
            InlineKeyboardButton(
                str(opt),
                callback_data=f"captcha_{user_id}_{opt}_{correct}",
            )
            for opt in options[:2]
        ],
        [
            InlineKeyboardButton(
                str(opt),
                callback_data=f"captcha_{user_id}_{opt}_{correct}",
            )
            for opt in options[2:]
        ],
    ]

    try:
        msg = await context.bot.send_message(
            chat_id     = chat_id,
            text        = (
                f"👋 مرحباً {mention}!\n\n"
                f"🔐 *تحقق من هويتك للدخول*\n\n"
                f"📝 {q_text}\n\n"
                f"⏳ لديك {cfg.captcha_timeout} ثانية للإجابة\n"
                f"❌ عدم الإجابة = طرد تلقائي"
            ),
            parse_mode  = ParseMode.MARKDOWN,
            reply_markup= InlineKeyboardMarkup(buttons),
        )
    except Exception as exc:
        logger.error(f"Captcha send failed: {exc}")
        return

    _pending[user_id] = {
        "chat_id": chat_id,
        "msg_id":  msg.message_id,
        "correct": correct,
    }

    # Job للطرد بعد انتهاء الوقت
    context.job_queue.run_once(
        _captcha_timeout_job,
        cfg.captcha_timeout,
        data={"chat_id": chat_id, "user_id": user_id, "msg_id": msg.message_id},
        name=f"captcha_{user_id}_{chat_id}",
    )


async def captcha_callback(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """معالجة الضغط على أزرار الـ Captcha."""
    query = update.callback_query
    await query.answer()

    parts = query.data.split("_")   # captcha_{user_id}_{choice}_{correct}
    if len(parts) != 4:
        return

    _, uid_str, choice_str, correct_str = parts
    uid     = int(uid_str)
    choice  = int(choice_str)
    correct = int(correct_str)

    # فقط العضو المعني يقدر يضغط
    if update.effective_user.id != uid:
        await query.answer("⛔ هذا التحقق مش ليك!", show_alert=True)
        return

    pending = _pending.pop(uid, None)
    if not pending:
        await query.answer("⏰ انتهى وقت التحقق!", show_alert=True)
        return

    # إلغاء job الطرد
    for job in context.job_queue.get_jobs_by_name(
        f"captcha_{uid}_{pending['chat_id']}"
    ):
        job.schedule_removal()

    # حذف رسالة الـ Captcha
    try:
        await context.bot.delete_message(pending["chat_id"], pending["msg_id"])
    except Exception:
        pass

    if choice == correct:
        # ✅ إجابة صح — رفع الكتم
        try:
            await context.bot.restrict_chat_member(
                chat_id    = pending["chat_id"],
                user_id    = uid,
                permissions= FULL_PERMISSIONS,
            )
            await context.bot.send_message(
                chat_id    = pending["chat_id"],
                text       = (
                    f"✅ [{update.effective_user.full_name}]"
                    f"(tg://user?id={uid}) اجتاز التحقق! "
                    f"مرحباً بيك في الجروب 🎉"
                ),
                parse_mode = ParseMode.MARKDOWN,
            )
            logger.info(f"Captcha passed: user={uid} chat={pending['chat_id']}")
        except Exception as exc:
            logger.error(f"Captcha unrestrict failed: {exc}")
    else:
        # ❌ إجابة غلط — طرد
        try:
            await context.bot.ban_chat_member(pending["chat_id"], uid)
            await context.bot.unban_chat_member(
                pending["chat_id"], uid, only_if_banned=True
            )
            await context.bot.send_message(
                chat_id = pending["chat_id"],
                text    = (
                    f"❌ [{update.effective_user.full_name}]"
                    f"(tg://user?id={uid}) فشل في التحقق وتم طرده."
                ),
                parse_mode = ParseMode.MARKDOWN,
            )
            logger.info(f"Captcha failed+kicked: user={uid}")
        except Exception as exc:
            logger.error(f"Captcha kick failed: {exc}")


async def _captcha_timeout_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    """طرد تلقائي لو العضو لم يجب في الوقت المحدد."""
    data    = context.job.data
    user_id = data["user_id"]
    chat_id = data["chat_id"]
    msg_id  = data["msg_id"]

    if user_id not in _pending:
        return   # أجاب قبل انتهاء الوقت

    _pending.pop(user_id, None)

    # حذف رسالة الـ Captcha
    try:
        await context.bot.delete_message(chat_id, msg_id)
    except Exception:
        pass

    # طرد
    try:
        await context.bot.ban_chat_member(chat_id, user_id)
        await context.bot.unban_chat_member(chat_id, user_id, only_if_banned=True)
        await context.bot.send_message(
            chat_id    = chat_id,
            text       = (
                f"⏰ انتهى وقت التحقق للمستخدم `{user_id}` — تم طرده تلقائياً."
            ),
            parse_mode = ParseMode.MARKDOWN,
        )
        logger.info(f"Captcha timeout kick: user={user_id} chat={chat_id}")
    except Exception as exc:
        logger.error(f"Captcha timeout kick failed: {exc}")
