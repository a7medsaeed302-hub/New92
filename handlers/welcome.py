"""
handlers/welcome.py - استقبال الأعضاء الجدد
"""

import logging
import random

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from config import BOT_NAME, BOT_PHOTO, GROUP_LINK, OWNER_USERNAME
from data.bot_responses import WELCOME_EXTRA_FACTS
from handlers.protection import check_new_member_raid
from utils.database import get_setting, set_quran_chat, update_setting
from utils.helpers import get_user_display_name

logger = logging.getLogger(__name__)


async def welcome_new_member(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """استقبال الأعضاء الجدد + كشف Raid"""
    if not update.message or not update.message.new_chat_members:
        return

    chat = update.effective_chat

    # كشف Raid
    await check_new_member_raid(update, context)

    if not get_setting(chat.id, "welcome_enabled"):
        return

    for member in update.message.new_chat_members:
        if member.is_bot:
            await _bot_added_message(update, context, chat)
            continue

        name    = get_user_display_name(member)
        mention = f"[{name}](tg://user?id={member.id})"
        extra   = random.choice(WELCOME_EXTRA_FACTS)

        text = (
            f"╔══════════════════╗\n"
            f"║   🌸 أهلاً وسهلاً 🌸   ║\n"
            f"╚══════════════════╝\n\n"
            f"🎉 أهلاً بيك نوّرت جروبنا يا {mention}!\n\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"📋 *معلومات عنك:*\n"
            f"• 👤 الاسم: `{name}`\n"
            f"• 🆔 المعرف: `{member.id}`\n"
            f"━━━━━━━━━━━━━━━━━━━━\n\n"
            f"{extra}\n\n"
            f"📌 *تعرف على الجروب:*\n"
            f"🤖 البوت: @{context.bot.username}\n"
            f"👑 المالك: @{OWNER_USERNAME}\n\n"
            f"🔰 /قواعد — 💡 /مساعدة\n\n"
            f"🌟 يسعدنا وجودك معنا! 💫"
        )

        buttons = []
        if GROUP_LINK:
            buttons.append(InlineKeyboardButton("🏠 الجروب", url=GROUP_LINK))
        if OWNER_USERNAME:
            buttons.append(InlineKeyboardButton("👑 المالك",
                                                url=f"https://t.me/{OWNER_USERNAME}"))
        kb = InlineKeyboardMarkup([buttons]) if buttons else None

        try:
            if BOT_PHOTO:
                await context.bot.send_photo(
                    chat_id=chat.id, photo=BOT_PHOTO,
                    caption=text, parse_mode=ParseMode.MARKDOWN, reply_markup=kb,
                )
            else:
                await context.bot.send_message(
                    chat_id=chat.id, text=text,
                    parse_mode=ParseMode.MARKDOWN, reply_markup=kb,
                )
        except Exception as e:
            logger.error(f"Welcome error: {e}")
            try:
                await context.bot.send_message(
                    chat_id=chat.id,
                    text=f"🎉 أهلاً بيك يا {mention}! نوّرت جروبنا 🌟",
                    parse_mode=ParseMode.MARKDOWN,
                )
            except Exception:
                pass


async def farewell_member(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """رسالة وداع"""
    if not update.message or not update.message.left_chat_member:
        return
    member = update.message.left_chat_member
    if member.is_bot:
        return

    name    = get_user_display_name(member)
    mention = f"[{name}](tg://user?id={member.id})"
    msgs    = [
        f"💔 وداعاً {mention}، كان وجودك يُضيف للجروب!",
        f"🌧️ غادرنا {mention}، نتمنى لك التوفيق!",
        f"👋 إلى اللقاء {mention}، الباب مفتوح دايماً!",
        f"🕊️ ودّعنا {mention}، نتمنى أن نراك قريباً!",
    ]
    try:
        await context.bot.send_message(
            chat_id=update.effective_chat.id,
            text=random.choice(msgs),
            parse_mode=ParseMode.MARKDOWN,
        )
    except Exception as e:
        logger.debug(f"Farewell error: {e}")


async def _bot_added_message(update: Update, context: ContextTypes.DEFAULT_TYPE, chat) -> None:
    text = (
        f"✨ *السلام عليكم!*\n\n"
        f"أنا *{BOT_NAME}* 🌸\n\n"
        f"*مميزاتي:*\n"
        f"🛡️ حماية شاملة: سبام · روابط · ميديا · Raid · CAS\n"
        f"🔒 قفل/فتح الشات\n"
        f"👋 استقبال الأعضاء\n"
        f"📖 آيات قرآنية كل 30 دقيقة\n"
        f"🎮 ألعاب ومسابقات\n"
        f"⚡ أوامر إدارية عربية\n\n"
        f"اكتب /مساعدة لعرض جميع الأوامر 💫"
    )
    try:
        await context.bot.send_message(
            chat_id=chat.id, text=text, parse_mode=ParseMode.MARKDOWN,
        )
        update_setting(chat.id, "welcome_enabled",  True)
        update_setting(chat.id, "antilink_enabled",  True)
        update_setting(chat.id, "antispam_enabled",  True)
        set_quran_chat(chat.id)
    except Exception as e:
        logger.error(f"Bot-added message error: {e}")
