"""
handlers/commands.py - الأوامر العامة
"""

import logging
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes
from telegram.constants import ParseMode

from config import BOT_NAME, OWNER_USERNAME, GROUP_NAME, GROUP_LINK

logger = logging.getLogger(__name__)


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """رسالة البداية — /start"""
    user = update.effective_user
    name = user.first_name or "صديقي"

    text = (
        f"✨ *أهلاً بك يا {name}!* ✨\n\n"
        f"أنا *{BOT_NAME}* 🌸 بوت حماية وتنظيم المجموعات\n\n"
        f"*أبرز ما أقدمه:*\n"
        f"🛡️ حماية شاملة من السبام والروابط والـ Raid\n"
        f"🔒 قفل وفتح الشات بأمر عربي\n"
        f"👋 استقبال الأعضاء الجدد بحفاوة\n"
        f"📖 آيات قرآنية كريمة كل 30 دقيقة\n"
        f"🌙 نظام الختمة القرآنية\n"
        f"📚 مكتبة توصيات الكتب\n"
        f"🎮 ألعاب ومسابقات ممتعة\n"
        f"⚡ أوامر إدارية عربية قوية\n\n"
        f"اكتب /مساعدة لعرض جميع الأوامر 💫"
    )

    buttons = []
    if GROUP_LINK:
        buttons.append(InlineKeyboardButton("🏠 انضم للجروب", url=GROUP_LINK))
    if OWNER_USERNAME:
        buttons.append(InlineKeyboardButton("👑 تواصل مع المالك", url=f"https://t.me/{OWNER_USERNAME}"))

    keyboard = InlineKeyboardMarkup([buttons]) if buttons else None
    await update.message.reply_text(text, parse_mode=ParseMode.MARKDOWN, reply_markup=keyboard)


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """قائمة المساعدة — /مساعدة"""
    help_text = (
        "📚 *دليل الأوامر الكامل — مرام v6*\n"
        "━━━━━━━━━━━━━━━━━━━━\n\n"
        "🔰 *الأوامر العامة:*\n"
        "• /معلومات — معلومات عضو\n"
        "• /معلومات\\_الجروب — إحصائيات الجروب\n"
        "• /نصيحة — نصيحة يومية\n"
        "• /قواعد — قوانين المجموعة\n"
        "• /عن\\_البوت — معلومات البوت\n\n"
        "📖 *القرآن الكريم:*\n"
        "• /قران — آية قرآنية فورية\n"
        "• /ذكر — تذكير بالذكر والتسبيح\n"
        "• /تفعيل\\_القران — تفعيل/إيقاف البث\n\n"
        "🌙 *الختمة القرآنية:*\n"
        "• /ختمة\\_جديدة — بدء ختمة جديدة\n"
        "• /قرأت \\[رقم أو اسم\\] — تسجيل سورة\n"
        "• /تقدمي — عرض نسبة التقدم\n"
        "• /ورد\\_اليوم — اقتراح ورد يومي\n"
        "• /متصدري\\_الختمة — أسرع المنجزين\n"
        "• /إعادة\\_الختمة — إعادة تعيين\n\n"
        "📚 *مكتبة الكتب:*\n"
        "• /كتب — تصفح فئات الكتب\n"
        "• /كتاب\\_عشوائي — كتاب مفاجئ\n"
        "• /بحث\\_كتاب \\[اسم\\] — بحث في المكتبة\n\n"
        "⚖️ *أوامر الإدارة:*\n"
        "• /حظر · /رفع\\_الحظر · /طرد\n"
        "• /كتم \\[دقائق\\] · /رفع\\_الكتم\n"
        "• /تحذير · /إزالة\\_التحذير · /التحذيرات\n"
        "• /تثبيت · /الغاء\\_التثبيت\n"
        "• /تنظيف \\[عدد\\] — حذف آخر N رسالة\n\n"
        "⚙️ *إعدادات الجروب:*\n"
        "• /إعدادات — لوحة التحكم التفاعلية\n"
        "• /تعديل\\_القوانين — قوانين مخصصة\n"
        "• /قفل\\_الشات · /فتح\\_الشات\n"
        "• /إحصائيات · /جدول \\[دق\\] \\[نص\\]\n"
        "• /حظر\\_كلمة · /رفع\\_حظر\\_كلمة\n\n"
        "👑 *أوامر المالك:*\n"
        "• /ترقية · /تخفيض · /رفع\\_مالك\n"
        "• /نسخة\\_احتياطية — بكب قاعدة البيانات\n\n"
        "🎮 *الألعاب:*\n"
        "• /العاب · /مسابقة · /كمل\\_الكلمة\n"
        "• /خمن\\_الرقم · /متصدرين · /تخطي"
    )
    await update.message.reply_text(help_text, parse_mode=ParseMode.MARKDOWN)


async def cmd_rules(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """قواعد المجموعة — /قواعد — مخصصة أو افتراضية"""
    from utils.database import get_custom_rules
    chat_id      = update.effective_chat.id
    custom_rules = get_custom_rules(chat_id)

    if custom_rules:
        rules_text = (
            f"📋 *قوانين {GROUP_NAME}*\n"
            f"━━━━━━━━━━━━━━━━━━━━\n\n"
            f"{custom_rules}\n\n"
            f"⚠️ *مخالفة القوانين = تحذير ← حظر*\n"
            f"🙏 شكراً لالتزامكم 💙"
        )
    else:
        rules_text = (
            f"📋 *قوانين {GROUP_NAME}*\n"
            f"━━━━━━━━━━━━━━━━━━━━\n\n"
            f"1️⃣ الاحترام المتبادل بين جميع الأعضاء\n"
            f"2️⃣ ممنوع الإساءة أو الشتم بأي شكل\n"
            f"3️⃣ ممنوع إرسال الروابط الدعائية\n"
            f"4️⃣ ممنوع السبام أو تكرار الرسائل\n"
            f"5️⃣ ممنوع الإعلانات والدعاية\n"
            f"6️⃣ الالتزام بموضوع المجموعة\n"
            f"7️⃣ احترام المشرفين وأوامرهم\n"
            f"8️⃣ ممنوع المحتوى المسيء أو الفاضح\n"
            f"9️⃣ عند المخالفة: تحذير ← كتم ← حظر\n"
            f"🔟 الإدارة لها الحق في الحذف والحظر\n\n"
            f"⚠️ *المخالفة = 3 تحذيرات ثم الحظر التلقائي*\n\n"
            f"💡 المشرفون: /تعديل\\_القوانين لتخصيص القوانين\n\n"
            f"🙏 شكراً لالتزامكم واحترامكم 💙"
        )
    await update.message.reply_text(rules_text, parse_mode=ParseMode.MARKDOWN)


async def cmd_tip(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """نصيحة يومية — /نصيحة"""
    import random
    from data.bot_responses import DAILY_TIPS
    tip = random.choice(DAILY_TIPS)
    await update.message.reply_text(
        f"💡 *نصيحة اليوم*\n\n{tip}",
        parse_mode=ParseMode.MARKDOWN,
    )


async def cmd_about(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """معلومات البوت — /عن_البوت"""
    text = (
        f"🤖 *{BOT_NAME}* — بوت حماية وتنظيم\n"
        f"━━━━━━━━━━━━━━━━━━━━\n\n"
        f"👑 المالك: @{OWNER_USERNAME}\n"
        f"🏠 الجروب: {GROUP_NAME}\n"
        f"💻 تطوير: Python + python-telegram-bot v21\n\n"
        f"🌟 *المميزات:*\n"
        f"• حماية متكاملة + Anti-Raid + CAS\n"
        f"• Captcha للأعضاء الجدد\n"
        f"• قفل/فتح الشات\n"
        f"• أوامر عربية كاملة\n"
        f"• قرآن كريم + أذكار\n"
        f"• ختمة قرآنية تفاعلية 🌙\n"
        f"• مكتبة كتب 60 كتاب 📚\n"
        f"• قوانين مخصصة لكل جروب\n"
        f"• ألعاب وترفيه\n"
        f"• ردود ذكية\n\n"
        f"📩 للتواصل: @{OWNER_USERNAME}"
    )
    await update.message.reply_text(text, parse_mode=ParseMode.MARKDOWN)


async def unknown_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """الرد على الأوامر غير المعروفة"""
    await update.message.reply_text(
        "❓ أمر غير معروف!\nاكتب /مساعدة لعرض جميع الأوامر 📚"
    )
