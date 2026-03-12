"""
╔══════════════════════════════════════════════════════════╗
║         handlers/khatma.py — نظام الختمة القرآنية       ║
║                                                          ║
║  الميزات:                                                 ║
║   • بدء ختمة جديدة (فردية أو جماعية)                   ║
║   • تسجيل السور المقروءة بالرقم أو الاسم               ║
║   • تقدم مرئي بـ Progress Bar                           ║
║   • إحصائيات: ورد يومي — سور متبقية — أجزاء            ║
║   • لوحة متصدرين الختمة في الجروب                      ║
║   • إشعار تلقائي عند الإكمال 🎉                        ║
╚══════════════════════════════════════════════════════════╝
"""

from __future__ import annotations

import logging
import re
from datetime import datetime

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from data.quran_surahs import SURAHS, SURAH_BY_NUM, SURAH_BY_NAME, TOTAL_SURAHS
from utils.database import (
    khatma_start, khatma_mark_surah, khatma_get_progress,
    khatma_get_leaderboard, khatma_reset,
)
from utils.helpers import get_user_mention, get_user_display_name
from middlewares.rate_limiter import cmd_limiter

logger = logging.getLogger(__name__)

# ── Regex لقراءة "سورة X" أو رقم فقط ──────────────────
_SURAH_RE = re.compile(
    r"^(?:سورة\s+)?(.+)$",
    re.UNICODE | re.IGNORECASE,
)


# ══════════════════════════════════════════════════════════
#  أوامر المستخدم
# ══════════════════════════════════════════════════════════

async def cmd_khatma_new(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """/ختمة_جديدة — بدء ختمة قرآنية جديدة."""
    user    = update.effective_user
    chat_id = update.effective_chat.id

    if not cmd_limiter.is_allowed(user.id, chat_id):
        await update.message.reply_text("⏳ انتظر قليلاً قبل الأمر التالي!")
        return

    khatma_start(user.id, chat_id, user.full_name)

    await update.message.reply_text(
        f"🌟 *بدأت ختمتك القرآنية الجديدة!*\n\n"
        f"📖 القرآن الكريم: *{TOTAL_SURAHS} سورة* تنتظرك\n\n"
        f"*كيف تسجّل قراءتك؟*\n"
        f"• `/قرأت 1` — تسجيل سورة الفاتحة\n"
        f"• `/قرأت البقرة` — بالاسم\n"
        f"• `/قرأت 1-7` — تسجيل مجموعة سور\n\n"
        f"*أوامر أخرى:*\n"
        f"• /تقدمي — عرض نسبة التقدم\n"
        f"• /ورد_اليوم — قائمة السور المتبقية\n"
        f"• /متصدري_الختمة — أسرع المنجزين\n\n"
        f"🤲 *اللهم اجعله ختمة مقبولة مباركة!*",
        parse_mode=ParseMode.MARKDOWN,
    )


async def cmd_mark_surah(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """/قرأت [رقم أو اسم أو نطاق] — تسجيل السورة/السور كمقروءة."""
    user    = update.effective_user
    chat_id = update.effective_chat.id
    msg     = update.message

    if not msg.text:
        return

    parts = msg.text.split(None, 1)
    if len(parts) < 2:
        await msg.reply_text(
            "📌 الاستخدام:\n"
            "• `/قرأت 1` — سورة الفاتحة\n"
            "• `/قرأت الكهف` — بالاسم\n"
            "• `/قرأت 1-5` — من 1 إلى 5",
            parse_mode=ParseMode.MARKDOWN,
        )
        return

    query = parts[1].strip()
    surah_nums = _parse_surah_query(query)

    if not surah_nums:
        await msg.reply_text(
            f"❌ لم أجد سورة باسم/رقم *{query}*\n\n"
            f"تأكد من الاسم الصحيح أو استخدم الرقم (1-114)",
            parse_mode=ParseMode.MARKDOWN,
        )
        return

    # تسجيل كل السور
    newly_marked = []
    already_done = []
    for num in surah_nums:
        result = khatma_mark_surah(user.id, chat_id, num)
        if result == "marked":
            newly_marked.append(num)
        elif result == "already":
            already_done.append(num)

    progress = khatma_get_progress(user.id, chat_id)
    if not progress:
        await msg.reply_text(
            "❌ ليس لديك ختمة نشطة!\nابدأ بـ /ختمة_جديدة",
        )
        return

    done_count = progress["done"]
    pct        = done_count / TOTAL_SURAHS * 100
    bar        = _progress_bar(done_count, TOTAL_SURAHS)

    # بناء رسالة الرد
    lines = []
    if newly_marked:
        names = [SURAH_BY_NUM[n]["name"] for n in newly_marked]
        lines.append(f"✅ سجّلت: *{' | '.join(names)}*")
    if already_done:
        names = [SURAH_BY_NUM[n]["name"] for n in already_done]
        lines.append(f"ℹ️ مقروءة مسبقاً: {' | '.join(names)}")

    lines += [
        "",
        f"📊 تقدمك: `{bar}` {pct:.1f}%",
        f"📖 {done_count}/{TOTAL_SURAHS} سورة",
    ]

    # اكتمال الختمة؟
    if done_count >= TOTAL_SURAHS:
        lines += [
            "",
            "🎉🎊 *مبروووك! أكملت الختمة القرآنية!* 🎊🎉",
            "🤲 *اللهم تقبّل منا ومنك!*",
            "",
            "يمكنك بدء ختمة جديدة بـ /ختمة_جديدة",
        ]

    await msg.reply_text("\n".join(lines), parse_mode=ParseMode.MARKDOWN)


async def cmd_khatma_progress(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """/تقدمي — عرض تقدم الختمة التفصيلي."""
    user    = update.effective_user
    chat_id = update.effective_chat.id

    progress = khatma_get_progress(user.id, chat_id)
    if not progress:
        await update.message.reply_text(
            "❌ ليس لديك ختمة نشطة!\n\nابدأ بـ /ختمة_جديدة 🌟",
        )
        return

    done       = progress["done"]
    remaining  = TOTAL_SURAHS - done
    pct        = done / TOTAL_SURAHS * 100
    bar        = _progress_bar(done, TOTAL_SURAHS, width=20)
    start_date = progress.get("start_date", "")

    # حساب الأجزاء المكتملة
    read_nums   = set(progress.get("read_surahs", []))
    juz_done    = _count_juz_done(read_nums)

    days_elapsed = _days_since(start_date)
    rate         = f"{done/max(days_elapsed,1):.1f}" if days_elapsed else "—"

    text = (
        f"📊 *تقدم ختمتك القرآنية*\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n\n"
        f"`{bar}`\n"
        f"📈 *{pct:.1f}%* مكتمل\n\n"
        f"✅ مقروء: *{done}* سورة\n"
        f"📋 متبقي: *{remaining}* سورة\n"
        f"📚 الأجزاء المكتملة: *{juz_done}/30*\n"
        f"📅 بدأت: {start_date[:10] if start_date else '—'}\n"
        f"⏱️ منذ {days_elapsed} يوم\n"
        f"📉 معدل: {rate} سورة/يوم\n"
    )

    if done >= TOTAL_SURAHS:
        text += "\n🎉 *أكملت الختمة! بارك الله فيك!* 🎉"
    else:
        # السورة التالية
        for s in SURAHS:
            if s["num"] not in read_nums:
                text += f"\n⏭️ *التالية:* سورة {s['name']} (رقم {s['num']})"
                break

    # أزرار مساعدة
    buttons = [[
        InlineKeyboardButton("📋 ورد اليوم", callback_data=f"khatma_daily_{user.id}"),
        InlineKeyboardButton("🔄 تحديث",     callback_data=f"khatma_refresh_{user.id}"),
    ]]

    await update.message.reply_text(
        text,
        parse_mode    = ParseMode.MARKDOWN,
        reply_markup  = InlineKeyboardMarkup(buttons),
    )


async def cmd_daily_wird(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """/ورد_اليوم — يقترح ورداً يومياً مناسباً."""
    user    = update.effective_user
    chat_id = update.effective_chat.id

    progress = khatma_get_progress(user.id, chat_id)
    if not progress:
        await update.message.reply_text(
            "❌ ليس لديك ختمة نشطة!\nابدأ بـ /ختمة_جديدة",
        )
        return

    read_nums  = set(progress.get("read_surahs", []))
    remaining  = [s for s in SURAHS if s["num"] not in read_nums]

    if not remaining:
        await update.message.reply_text("🎉 أكملت كل السور! ما شاء الله!")
        return

    # اقتراح 5 سور كورد يومي
    daily = remaining[:5]
    lines = [
        "📅 *وردك اليومي المقترح*\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
    ]

    for s in daily:
        lines.append(
            f"• **{s['num']}. سورة {s['name']}** "
            f"({s['ayahs']} آية - الجزء {s['juz']})"
        )

    lines += [
        "",
        f"📖 *المجموع:* {sum(s['ayahs'] for s in daily)} آية",
        "",
        "✅ بعد القراءة: `/قرأت "
        + "-".join([str(daily[0]["num"]), str(daily[-1]["num"])]) + "`",
    ]

    await update.message.reply_text(
        "\n".join(lines), parse_mode=ParseMode.MARKDOWN
    )


async def cmd_khatma_leaderboard(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """/متصدري_الختمة — أسرع المنجزين في الجروب."""
    chat_id = update.effective_chat.id
    leaders = khatma_get_leaderboard(chat_id, limit=8)

    if not leaders:
        await update.message.reply_text(
            "🏆 لا توجد ختمات نشطة في الجروب بعد!\n\nابدأ بـ /ختمة_جديدة 🌟"
        )
        return

    medals = ["🥇", "🥈", "🥉", "4️⃣", "5️⃣", "6️⃣", "7️⃣", "8️⃣"]
    lines  = ["🏆 *متصدرو الختمة القرآنية*\n━━━━━━━━━━━━━━━━━━"]

    for i, leader in enumerate(leaders):
        name  = leader.get("username") or f"مستخدم {leader['user_id']}"
        done  = leader["done"]
        pct   = done / TOTAL_SURAHS * 100
        bar   = _progress_bar(done, TOTAL_SURAHS, width=10)
        medal = medals[i] if i < len(medals) else f"{i+1}."

        lines.append(
            f"{medal} [{name}](tg://user?id={leader['user_id']})\n"
            f"    `{bar}` {pct:.0f}% — {done}/{TOTAL_SURAHS}"
        )

    await update.message.reply_text(
        "\n".join(lines), parse_mode=ParseMode.MARKDOWN
    )


async def cmd_khatma_reset(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """/إعادة_الختمة — إعادة تعيين الختمة الحالية."""
    user    = update.effective_user
    chat_id = update.effective_chat.id

    buttons = [[
        InlineKeyboardButton("✅ نعم، أعد التعيين", callback_data=f"khatma_confirm_reset_{user.id}"),
        InlineKeyboardButton("❌ إلغاء",             callback_data=f"khatma_cancel_{user.id}"),
    ]]

    await update.message.reply_text(
        "⚠️ *هل تريد إعادة تعيين ختمتك؟*\n\n"
        "سيُحذف تقدمك الحالي ولا يمكن استرجاعه!",
        parse_mode   = ParseMode.MARKDOWN,
        reply_markup = InlineKeyboardMarkup(buttons),
    )


async def khatma_callback(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """معالجة callbacks الختمة."""
    query = update.callback_query
    await query.answer()
    data  = query.data
    uid   = update.effective_user.id

    if f"_{uid}" not in data:
        await query.answer("⛔ هذا الزر مش ليك!", show_alert=True)
        return

    chat_id = update.effective_chat.id

    if data.startswith("khatma_confirm_reset_"):
        khatma_reset(uid, chat_id)
        await query.edit_message_text("✅ تم إعادة تعيين ختمتك.\nابدأ من جديد: /ختمة_جديدة")

    elif data.startswith("khatma_cancel_"):
        await query.edit_message_text("✅ تم الإلغاء — ختمتك محفوظة!")

    elif data.startswith("khatma_refresh_"):
        # تحديث تقدم المستخدم
        progress = khatma_get_progress(uid, chat_id)
        if progress:
            done = progress["done"]
            pct  = done / TOTAL_SURAHS * 100
            bar  = _progress_bar(done, TOTAL_SURAHS, width=20)
            await query.edit_message_text(
                f"🔄 *تقدمك المحدّث*\n\n"
                f"`{bar}`\n"
                f"📈 {pct:.1f}% — {done}/{TOTAL_SURAHS} سورة",
                parse_mode=ParseMode.MARKDOWN,
                reply_markup=query.message.reply_markup,
            )

    elif data.startswith("khatma_daily_"):
        progress = khatma_get_progress(uid, chat_id)
        if not progress:
            await query.answer("لا توجد ختمة نشطة!", show_alert=True)
            return
        read_nums = set(progress.get("read_surahs", []))
        remaining = [s for s in SURAHS if s["num"] not in read_nums]
        if remaining:
            daily = remaining[:5]
            text  = "📅 *وردك اليومي:*\n" + "\n".join(
                f"• {s['num']}. سورة {s['name']}" for s in daily
            )
            await query.answer(text[:200], show_alert=True)


# ══════════════════════════════════════════════════════════
#  دوال مساعدة
# ══════════════════════════════════════════════════════════

def _progress_bar(done: int, total: int, width: int = 15) -> str:
    """شريط تقدم بصري."""
    filled = int(done / total * width)
    empty  = width - filled
    return "█" * filled + "░" * empty


def _parse_surah_query(query: str) -> list[int]:
    """
    تحليل الاستعلام إلى قائمة أرقام سور.
    يدعم: "1" أو "البقرة" أو "1-5" أو "1,2,3"
    """
    query = query.strip()
    result = []

    # نطاق: 1-5
    range_match = re.match(r"^(\d+)\s*[-–]\s*(\d+)$", query)
    if range_match:
        start, end = int(range_match.group(1)), int(range_match.group(2))
        result = [n for n in range(start, end + 1) if 1 <= n <= TOTAL_SURAHS]
        return result

    # قائمة مفصولة بفاصلة: 1,2,3
    if "," in query:
        for part in query.split(","):
            part = part.strip()
            nums = _parse_surah_query(part)
            result.extend(nums)
        return list(dict.fromkeys(result))  # إزالة المكررات مع الحفاظ على الترتيب

    # رقم مفرد
    if query.isdigit():
        n = int(query)
        if 1 <= n <= TOTAL_SURAHS:
            return [n]
        return []

    # اسم السورة (مع أو بدون "سورة")
    name = re.sub(r"^سورة\s+", "", query).strip()
    if name in SURAH_BY_NAME:
        return [SURAH_BY_NAME[name]]

    # بحث جزئي
    for surah_name, num in SURAH_BY_NAME.items():
        if name in surah_name or surah_name in name:
            return [num]

    return []


def _count_juz_done(read_nums: set[int]) -> int:
    """احسب عدد الأجزاء المكتملة."""
    juz_surahs: dict[int, list[int]] = {}
    for s in SURAHS:
        juz_surahs.setdefault(s["juz"], []).append(s["num"])

    done = 0
    for juz, surahs in juz_surahs.items():
        if all(n in read_nums for n in surahs):
            done += 1
    return done


def _days_since(date_str: str) -> int:
    """احسب عدد الأيام منذ تاريخ معين."""
    if not date_str:
        return 0
    try:
        start = datetime.fromisoformat(date_str[:10])
        return max(0, (datetime.now() - start).days)
    except Exception:
        return 0
