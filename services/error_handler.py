"""
services/error_handler.py - معالج الأخطاء المركزي
يرسل كل خطأ غير متوقع للمالك فوراً مع تفاصيل كاملة
"""

import html
import logging
import traceback
from datetime import datetime

from telegram import Update
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from config import OWNER_ID

logger = logging.getLogger(__name__)

# أخطاء شائعة نتجاهلها (لا ترسل للمالك)
_IGNORED_ERRORS = (
    "Message is not modified",
    "Query is too old",
    "Message to delete not found",
    "Chat not found",
    "Bot was blocked by the user",
    "User is deactivated",
    "Have no rights to send a message",
    "Not enough rights",
    "Forbidden: bot is not a member",
)


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    معالج مركزي لكل الأخطاء غير المتوقعة.
    - يسجّل الخطأ في الـ log
    - يرسل تقرير كامل للمالك
    - يتجاهل الأخطاء الاعتيادية غير الحرجة
    """
    error = context.error

    # ── تجاهل الأخطاء الاعتيادية ──
    error_str = str(error)
    for ignored in _IGNORED_ERRORS:
        if ignored.lower() in error_str.lower():
            logger.debug(f"Ignored known error: {error_str}")
            return

    # ── تسجيل الخطأ ──
    logger.error("Exception while handling an update:", exc_info=context.error)

    # ── بناء تقرير الخطأ ──
    tb_lines = traceback.format_exception(type(error), error, error.__traceback__)
    tb_text = "".join(tb_lines)

    # معلومات الـ update
    update_info = ""
    if isinstance(update, Update):
        if update.effective_user:
            u = update.effective_user
            update_info += f"👤 المستخدم: {u.full_name} (ID: {u.id})\n"
        if update.effective_chat:
            c = update.effective_chat
            update_info += f"💬 الشات: {c.title or 'Private'} (ID: {c.id})\n"
        if update.effective_message and update.effective_message.text:
            update_info += f"✉️ الرسالة: {update.effective_message.text[:100]}\n"

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    # تقطيع الـ traceback لو طويل (تيليجرام حد 4096 حرف)
    max_tb = 2500
    tb_short = tb_text[-max_tb:] if len(tb_text) > max_tb else tb_text
    tb_escaped = html.escape(tb_short)

    report = (
        f"🚨 <b>خطأ غير متوقع في البوت</b>\n"
        f"🕐 الوقت: <code>{now}</code>\n"
        f"━━━━━━━━━━━━━━━\n"
        f"{html.escape(update_info)}"
        f"━━━━━━━━━━━━━━━\n"
        f"❌ <b>الخطأ:</b> <code>{html.escape(error_str)}</code>\n\n"
        f"📋 <b>Traceback:</b>\n"
        f"<pre>{tb_escaped}</pre>"
    )

    # ── إرسال للمالك ──
    try:
        await context.bot.send_message(
            chat_id=OWNER_ID,
            text=report,
            parse_mode=ParseMode.HTML,
        )
    except Exception as send_err:
        logger.error(f"Failed to send error report to owner: {send_err}")
