"""
handlers/quran.py — القرآن الكريم والذكر
• آيات من جميع السور الـ 114
• تذكيرات تسبيح وذكر كل 30 دقيقة بالتناوب
"""
from __future__ import annotations
import logging, random, threading
from telegram.constants import ParseMode
from telegram.ext import ContextTypes
from utils.database import get_quran_chats, get_setting, update_setting, set_quran_chat
from data.islamic_content import QURAN_VERSES, DHIKR_REMINDERS

logger = logging.getLogger(__name__)

_verse_index  = 0
_dhikr_index  = 0
_send_counter = 0
_lock = threading.Lock()

def _get_next_verse() -> dict:
    global _verse_index
    with _lock:
        v = QURAN_VERSES[_verse_index % len(QURAN_VERSES)]
        _verse_index += 1
    return v

def _get_next_dhikr() -> str:
    global _dhikr_index
    with _lock:
        d = DHIKR_REMINDERS[_dhikr_index % len(DHIKR_REMINDERS)]
        _dhikr_index += 1
    return d

def _is_quran_turn() -> bool:
    global _send_counter
    with _lock:
        r = (_send_counter % 2 == 0)
        _send_counter += 1
    return r

def _build_quran_message(verse: dict) -> str:
    return (
        f"🕌✨ *وقفة مع القرآن الكريم* ✨🕌\n"
        f"━━━━━━━━━━━━━━━━━━━━━━━━\n\n"
        f"﴿ *{verse['ayah']}* ﴾\n\n"
        f"━━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"📖 {verse['surah']} — {verse['number']}\n\n"
        f"🤲 _اللهم اجعل القرآن ربيع قلوبنا_\n"
        f"_ونور صدورنا وجلاء أحزاننا_ 💕"
    )

async def send_quran_verse(context: ContextTypes.DEFAULT_TYPE) -> None:
    """يتبادل بين آية قرآنية وتذكير ذكر كل 30 دقيقة."""
    chat_ids = get_quran_chats()
    if not chat_ids:
        return
    message = _build_quran_message(_get_next_verse()) if _is_quran_turn() else _get_next_dhikr()
    sent = failed = 0
    for chat_id in chat_ids:
        try:
            await context.bot.send_message(chat_id=chat_id, text=message, parse_mode=ParseMode.MARKDOWN)
            sent += 1
        except Exception as exc:
            failed += 1
            logger.warning(f"Broadcast failed {chat_id}: {exc}")
    logger.info(f"📿 Broadcast: sent={sent} failed={failed}")

async def cmd_quran(update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/قران — آية فورية."""
    await update.message.reply_text(_build_quran_message(random.choice(QURAN_VERSES)), parse_mode=ParseMode.MARKDOWN)

async def cmd_dhikr(update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/ذكر — تذكير تسبيح فوري."""
    await update.message.reply_text(random.choice(DHIKR_REMINDERS), parse_mode=ParseMode.MARKDOWN)

async def cmd_toggle_quran(update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/تفعيل_القران"""
    from utils.helpers import is_admin
    if not await is_admin(update, context):
        await update.message.reply_text("⛔ للمشرفين فقط!")
        return
    chat_id = update.effective_chat.id
    current = get_setting(chat_id, "quran_enabled")
    if current:
        update_setting(chat_id, "quran_enabled", False)
        await update.message.reply_text("🔕 تم إيقاف تذكيرات القرآن والذكر 🌸")
    else:
        update_setting(chat_id, "quran_enabled", True)
        set_quran_chat(chat_id)
        await update.message.reply_text(
            "🕌✨ *تم تفعيل تذكيرات القرآن والذكر!*\n\n"
            "📅 كل 30 دقيقة بالتناوب:\n"
            "🌟 آية قرآنية كريمة 📖\n"
            "📿 تسبيح وذكر وأدعية 🤲\n\n"
            "اللهم اجعلنا من أهل القرآن 💕",
            parse_mode=ParseMode.MARKDOWN,
        )
