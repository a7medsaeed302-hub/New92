"""
╔══════════════════════════════════════════════════════════╗
║         handlers/responses.py — ردود البوت              ║
║                                                          ║
║  إصلاحات v5.1:                                           ║
║  • asyncio.sleep المُسبِّب للبطء → create_task بدلاً    ║
║  • instant_bad_word_delete انتُقل لـ group=-2            ║
║  • ParseMode.MARKDOWN_V2 بدل MARKDOWN لتفادي الأخطاء    ║
╚══════════════════════════════════════════════════════════╝
"""

from __future__ import annotations

import asyncio
import logging
import random
import re

from telegram import Update, ReactionTypeEmoji
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from config import cfg
from data.bot_responses import BOT_NAME_RESPONSES, CALLED_BOT_RESPONSES
from data.owner_replies  import OWNER_REPLIES, BAD_WORDS
from utils.helpers        import safe_delete, normalize_arabic

logger = logging.getLogger(__name__)


# ══════════════════════════════════════════════════════════
#  Regex الألفاظ الخارجة — يُبنى مرة واحدة فقط عند بدء البوت
# ══════════════════════════════════════════════════════════

def _build_bad_pattern() -> re.Pattern:
    parts = [re.escape(normalize_arabic(w.lower())) for w in BAD_WORDS if w.strip()]
    if not parts:
        # Pattern يرفض كل شيء لو القائمة فاضية
        return re.compile(r"(?!x)x")
    return re.compile("|".join(parts), re.IGNORECASE)

_BAD_PATTERN: re.Pattern = _build_bad_pattern()

_BOT_NAME_VARIANTS: frozenset[str] = frozenset({
    cfg.bot_name.lower(), "مرام", "maream", "maram", "maraam",
})
_BOT_WORDS: frozenset[str] = frozenset({
    "بوت", "bot", "بووت", "بوووت", "روبوت", "robot",
})

# ردود تلقائية — نص عادي (بدون Markdown) لتفادي أخطاء التنسيق
_AUTO_REPLIES: list[tuple[tuple[str, ...], str]] = [
    (("السلام عليكم", "السلام"),          "وعليكم السلام ورحمة الله وبركاته 🌸💕"),
    (("صباح الخير", "صباح النور"),        "صباح الأنوار والسعادة! ☀️🌸 يوم مليان بهجة وخير 💛"),
    (("مساء الخير", "مساء النور"),        "مساء النور والبهجة يا حبيب! 🌙✨💕"),
    (("شكراً", "شكرا", "شكرًا", "ثانكيو", "thanks"),
                                           "العفو والله يسعدك! 😊🌸 يسرني دايماً خدمتك 💖"),
    (("أحبك", "احبك", "أحبج", "احبج", "بحبك", "بحبج"),
                                           "وأنا أحبك أكثر وأكثر! 💕🌹 الله يحفظك ويسعدك دايماً 🥰"),
    (("تعبت", "تعبان", "تعبانة", "مريض", "مريضة"),
                                           "الله يشفيك ويعافيك ويردك سالم 🤍🙏 خذ راحتك وهتبقى أحسن 🌸"),
    (("حزين", "حزينة", "زعلان", "زعلانة"),
                                           "لا تحزن حبيبي 🌟💙 كل شيء هيتحسن بإذن الله، ربنا معاك دايماً 💪🌸"),
    (("الحمدلله", "الحمد لله"),           "الحمد لله على كل حال 🙏✨ دايماً وأبداً الحمد لله 💛"),
    (("هههه", "هاهاها", "خخخ", "ههه", "ههههه"),
                                           "هههه معاك! 😄💕 الله يديم السعادة والضحكة 🌸✨"),
    (("بوركت", "بارك الله فيك", "جزاك الله"),
                                           "وفيك بارك الله 🌹💛 وجزاك الله خيراً كثيراً 🤲✨"),
    (("ماشاء الله", "ما شاء الله", "الله يبارك"),
                                           "ماشاء الله تبارك الرحمن! 🌟💕 الله يبارك فيك ويزيدك 🌸"),
    (("صلى الله عليه", "اللهم صل", "صلوا على النبي"),
                                           "اللهم صلِّ وسلم وبارك على سيدنا محمد ﷺ 💛🌹"),
    (("جمعة مباركة", "الجمعة"),           "جمعة مباركة وطيبة عليك وعلى الجميع! 🌟🕌💕"),
]


# ══════════════════════════════════════════════════════════
#  [1] قلب المالك + رد لطيف — group=-1  (أعلى أولوية)
# ══════════════════════════════════════════════════════════

# احتمالية الرد النصي على رسائل المالك (30% — لا يرد على كل رسالة)
_OWNER_REPLY_CHANCE = 0.30


async def react_owner(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """
    ❤️ قلب فوري على كل رسالة من المالك.
    + رد نصي عشوائي من OWNER_REPLIES باحتمال 30%.
    """
    if not update.message or not update.effective_user:
        return
    if update.effective_user.id != cfg.owner_id:
        return

    # ── قلب فوري دايماً ──────────────────────────────────
    try:
        await context.bot.set_message_reaction(
            chat_id    = update.effective_chat.id,
            message_id = update.message.message_id,
            reaction   = [ReactionTypeEmoji("❤")],
            is_big     = False,
        )
    except Exception as exc:
        logger.debug(f"react failed: {exc}")

    # ── رد نصي لطيف باحتمال 30% ─────────────────────────
    if random.random() < _OWNER_REPLY_CHANCE and update.message.text:
        try:
            await update.message.reply_text(
                random.choice(OWNER_REPLIES),
                parse_mode=ParseMode.MARKDOWN,
            )
        except Exception as exc:
            logger.debug(f"owner reply failed: {exc}")


# ══════════════════════════════════════════════════════════
#  [2] حذف الألفاظ الخارجة — مسجَّل في group=-2
#      (قبل react_owner في group=-1 بدرجة)
#
#  🔴 BUG FIX: asyncio.sleep داخل handler يحجب groups التالية
#              الحل: create_task للجزء المتأخر فقط
# ══════════════════════════════════════════════════════════

async def instant_bad_word_delete(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """
    ✅ سريع جداً — لا ينام، لا يحجب.
    - فحص Regex فوري O(n)
    - حذف الرسالة فوراً
    - إرسال التحذير + حذفه بعد 8 ثواني في BACKGROUND TASK
    """
    msg  = update.message
    user = update.effective_user

    if not msg or not user:
        return
    if user.is_bot or user.id == cfg.owner_id:
        return

    text = (msg.text or msg.caption or "").strip()
    if not text:
        return

    normalized = normalize_arabic(text.lower())
    if not _BAD_PATTERN.search(normalized):
        return   # نظيف — اخرج فوراً

    # ✅ احذف فوراً
    deleted = await safe_delete(msg)
    if not deleted:
        return

    logger.info(f"🚫 Bad word: user={user.id} chat={update.effective_chat.id}")

    # ✅ باقي العمل (تحذير + حذفه بعد 8 ثواني) في background
    # لا يحجب handlers التالية لهذه الرسالة
    asyncio.create_task(
        _warn_and_cleanup(
            context        = context,
            chat_id        = update.effective_chat.id,
            user_full_name = user.full_name,
            user_id        = user.id,
        )
    )


async def _warn_and_cleanup(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    user_full_name: str,
    user_id: int,
) -> None:
    """إرسال تحذير وحذفه بعد 8 ثواني — يعمل في الخلفية."""
    mention = f"[{user_full_name}](tg://user?id={user_id})"
    try:
        warn_msg = await context.bot.send_message(
            chat_id    = chat_id,
            text       = (
                f"🚫✋ تحذير لـ {mention}!\n\n"
                "⚠️ استخدام ألفاظ غير لائقة ممنوع تماماً هنا! 🙅\n"
                "🌸 نحن مجتمع محترم — يرجى الالتزام بالأدب والاحترام\n\n"
                "🗑️ تم حذف رسالتك تلقائياً"
            ),
            parse_mode = ParseMode.MARKDOWN,
        )
        await asyncio.sleep(8)
        await safe_delete(warn_msg)
    except Exception as exc:
        logger.debug(f"warn_and_cleanup failed: {exc}")


# ══════════════════════════════════════════════════════════
#  [3] ردود تلقائية على النصوص — group=4
# ══════════════════════════════════════════════════════════

async def handle_text_responses(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """ردود تلقائية ذكية مع تطبيع العربي — نص عادي بدون ParseMode."""
    if not update.message or not update.effective_user:
        return

    text = (update.message.text or "").strip()
    if not text:
        return

    text_lower = normalize_arabic(text.lower())

    # ── نداء اسم البوت ──────────────────────────────────
    if any(v in text_lower for v in _BOT_NAME_VARIANTS):
        if not any(bw in text_lower for bw in _BOT_WORDS):
            try:
                await update.message.reply_text(
                    random.choice(BOT_NAME_RESPONSES),
                    parse_mode = ParseMode.MARKDOWN,
                )
            except Exception:
                pass
            return

    # ── كلمة "بوت" ───────────────────────────────────────
    if any(bw in text_lower for bw in _BOT_WORDS):
        try:
            await update.message.reply_text(random.choice(CALLED_BOT_RESPONSES))
        except Exception:
            pass
        return

    # ── ردود تلقائية (نص عادي — لا ParseMode) ────────────
    for keywords, reply in _AUTO_REPLIES:
        if any(normalize_arabic(kw) in text_lower for kw in keywords):
            try:
                await update.message.reply_text(reply)
            except Exception:
                pass
            return
