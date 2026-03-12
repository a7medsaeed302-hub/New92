"""
╔══════════════════════════════════════════════════════════╗
║           handlers/games.py — نظام الألعاب              ║
║  إصلاحات v5.1:                                           ║
║  • get_active_game → async_get_active_game (لا يحجب)    ║
║  • dispatch_game_answer → early exit آمن                ║
║  • _cancel_job → محمي من None context.job_queue         ║
╚══════════════════════════════════════════════════════════╝
"""

from __future__ import annotations

import logging
import random

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from middlewares.rate_limiter import game_limiter
from utils.database import (
    set_active_game, get_active_game, clear_active_game,
    async_get_active_game,
    add_game_win, get_top_players, get_player_rank,
)
from data.bot_responses import TRIVIA_QUESTIONS, WORD_COMPLETE_GAME

logger = logging.getLogger(__name__)


# ── حالة لعبة "خمن الرقم" — in-memory ──────────────────
_number_games: dict[int, int] = {}


# ══════════════════════════════════════════════════════════
#  Smart Dispatcher — DB query واحد فقط
# ══════════════════════════════════════════════════════════

async def dispatch_game_answer(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """
    ✅ نقطة دخول موحّدة — async DB query لا يحجب event loop.
    الترتيب: in-memory أولاً (أسرع) ← DB ثانياً.
    """
    if not update.message or not update.message.text:
        return

    chat_id = update.effective_chat.id

    # ① خمن الرقم — in-memory (بدون DB)
    if chat_id in _number_games:
        await _check_number_guess(update, context)
        return

    # ② مسابقة / كمّل الكلمة — async DB query واحد
    game = await async_get_active_game(chat_id)
    if not game:
        return

    if game["game_type"] == "trivia":
        await _check_trivia_answer(update, context, game)
    elif game["game_type"] == "word":
        await _check_word_answer(update, context, game)


# ══════════════════════════════════════════════════════════
#  مسابقة سؤال وجواب
# ══════════════════════════════════════════════════════════

async def cmd_trivia(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    user    = update.effective_user
    chat_id = update.effective_chat.id

    if not game_limiter.is_allowed(user.id, chat_id):
        await update.message.reply_text("⏳ انتظر قليلاً قبل لعبة جديدة!")
        return
    if get_active_game(chat_id):
        await update.message.reply_text(
            "⚠️ يوجد سؤال جارٍ بالفعل!\n"
            "أجب عليه أو اكتب /تخطي للتخطي 🎯"
        )
        return

    question = random.choice(TRIVIA_QUESTIONS)
    set_active_game(chat_id, "trivia", question["q"], "|".join(question["a"]))

    await update.message.reply_text(
        f"🎮 *مسابقة!*\n\n"
        f"{question['q']}\n\n"
        f"💡 تلميح: {question['hint']}\n"
        f"⏳ لديك دقيقة للإجابة!",
        parse_mode=ParseMode.MARKDOWN,
    )
    _schedule(context, _trivia_timeout, 60, chat_id, f"trivia_{chat_id}")


async def _check_trivia_answer(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    game: dict,
) -> None:
    user_ans     = update.message.text.strip().lower()
    correct_list = [a.lower() for a in game["answer"].split("|")]

    if not any(user_ans == a or user_ans in a for a in correct_list):
        return

    chat_id = update.effective_chat.id
    clear_active_game(chat_id)
    _cancel_job(context, f"trivia_{chat_id}")

    user  = update.effective_user
    wins  = add_game_win(user.id, chat_id, user.full_name)
    rank, _ = get_player_rank(user.id, chat_id)

    await update.message.reply_text(
        f"🎉 أحسنت [{user.full_name}](tg://user?id={user.id})!\n"
        f"✅ الإجابة: *{correct_list[0]}*\n"
        f"🏆 انتصاراتك: {wins} | رتبتك: #{rank}",
        parse_mode=ParseMode.MARKDOWN,
    )


async def _trivia_timeout(context: ContextTypes.DEFAULT_TYPE) -> None:
    chat_id = context.job.data["chat_id"]
    game    = get_active_game(chat_id)
    if game and game["game_type"] == "trivia":
        clear_active_game(chat_id)
        await context.bot.send_message(
            chat_id    = chat_id,
            text       = f"⏰ انتهى الوقت! الإجابة: *{game['answer'].split('|')[0]}*",
            parse_mode = ParseMode.MARKDOWN,
        )


# ══════════════════════════════════════════════════════════
#  كمّل الكلمة
# ══════════════════════════════════════════════════════════

async def cmd_word_game(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    user    = update.effective_user
    chat_id = update.effective_chat.id

    if not game_limiter.is_allowed(user.id, chat_id):
        await update.message.reply_text("⏳ انتظر قليلاً قبل لعبة جديدة!")
        return
    if get_active_game(chat_id):
        await update.message.reply_text("⚠️ يوجد سؤال جارٍ! اكتب /تخطي للتخطي")
        return

    item = random.choice(WORD_COMPLETE_GAME)
    set_active_game(chat_id, "word", item["word"], "|".join(item["answer"]))

    await update.message.reply_text(
        f"✍️ *كمّل الجملة!*\n\n"
        f"📝 _{item['word']}_\n\n"
        f"اكتب الكلمة المناسبة! ⬇️",
        parse_mode=ParseMode.MARKDOWN,
    )
    _schedule(context, _word_timeout, 90, chat_id, f"word_{chat_id}")


async def _check_word_answer(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    game: dict,
) -> None:
    user_ans     = update.message.text.strip().lower()
    correct_list = [a.lower() for a in game["answer"].split("|")]

    if user_ans not in correct_list:
        return

    chat_id = update.effective_chat.id
    clear_active_game(chat_id)
    _cancel_job(context, f"word_{chat_id}")

    user = update.effective_user
    wins = add_game_win(user.id, chat_id, user.full_name)
    rank, _ = get_player_rank(user.id, chat_id)

    await update.message.reply_text(
        f"🌟 ممتاز [{user.full_name}](tg://user?id={user.id})!\n"
        f"✅ الإجابة: *{correct_list[0]}*\n"
        f"🏆 انتصاراتك: {wins} | رتبتك: #{rank}",
        parse_mode=ParseMode.MARKDOWN,
    )


async def _word_timeout(context: ContextTypes.DEFAULT_TYPE) -> None:
    chat_id = context.job.data["chat_id"]
    game    = get_active_game(chat_id)
    if game and game["game_type"] == "word":
        clear_active_game(chat_id)
        await context.bot.send_message(
            chat_id    = chat_id,
            text       = f"⏰ انتهى الوقت! الإجابة: *{game['answer'].split('|')[0]}*",
            parse_mode = ParseMode.MARKDOWN,
        )


# ══════════════════════════════════════════════════════════
#  خمن الرقم
# ══════════════════════════════════════════════════════════

async def cmd_number_game(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    user    = update.effective_user
    chat_id = update.effective_chat.id

    if not game_limiter.is_allowed(user.id, chat_id):
        await update.message.reply_text("⏳ انتظر قليلاً!")
        return
    if chat_id in _number_games:
        await update.message.reply_text("🎯 يوجد لعبة جارية! اكتب رقماً بين 1 و100")
        return

    _number_games[chat_id] = random.randint(1, 100)
    await update.message.reply_text(
        "🎲 *لعبة خمن الرقم!*\n\n"
        "فكّرت برقم بين 1️⃣ و 1️⃣0️⃣0️⃣\n"
        "اكتب تخمينك الآن! 🤔",
        parse_mode=ParseMode.MARKDOWN,
    )
    _schedule(context, _number_timeout, 120, chat_id, f"number_{chat_id}")


async def _check_number_guess(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    chat_id = update.effective_chat.id
    text    = update.message.text.strip()

    if not text.lstrip("-").isdigit():
        return

    guess  = int(text)
    target = _number_games.get(chat_id)
    if target is None:
        return

    if guess == target:
        _number_games.pop(chat_id, None)
        _cancel_job(context, f"number_{chat_id}")
        user = update.effective_user
        wins = add_game_win(user.id, chat_id, user.full_name)
        rank, _ = get_player_rank(user.id, chat_id)
        await update.message.reply_text(
            f"🎉 أحسنت [{user.full_name}](tg://user?id={user.id})!\n"
            f"الرقم كان *{target}* 🏆\n"
            f"انتصاراتك: {wins} | رتبتك: #{rank}",
            parse_mode=ParseMode.MARKDOWN,
        )
    elif guess < target:
        await update.message.reply_text("⬆️ الرقم أكبر! حاول مرة ثانية")
    else:
        await update.message.reply_text("⬇️ الرقم أصغر! حاول مرة ثانية")


async def _number_timeout(context: ContextTypes.DEFAULT_TYPE) -> None:
    chat_id = context.job.data["chat_id"]
    num     = _number_games.pop(chat_id, None)
    if num is not None:
        await context.bot.send_message(
            chat_id    = chat_id,
            text       = f"⏰ انتهى الوقت! كان الرقم: *{num}*",
            parse_mode = ParseMode.MARKDOWN,
        )


# ══════════════════════════════════════════════════════════
#  تخطي
# ══════════════════════════════════════════════════════════

async def cmd_skip_game(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    chat_id = update.effective_chat.id

    # ① خمن الرقم أولاً (in-memory — بدون DB)
    if chat_id in _number_games:
        num = _number_games.pop(chat_id)
        _cancel_job(context, f"number_{chat_id}")
        await update.message.reply_text(
            f"⏭️ تم التخطي!\n✅ كان الرقم: *{num}*",
            parse_mode=ParseMode.MARKDOWN,
        )
        return

    # ② ألعاب الـ DB
    game = get_active_game(chat_id)
    if not game:
        await update.message.reply_text("❌ لا توجد لعبة جارية حالياً!")
        return

    clear_active_game(chat_id)
    _cancel_job(context, f"trivia_{chat_id}")
    _cancel_job(context, f"word_{chat_id}")

    await update.message.reply_text(
        f"⏭️ تم تخطي السؤال!\n✅ الإجابة: *{game['answer'].split('|')[0]}*",
        parse_mode=ParseMode.MARKDOWN,
    )


# ══════════════════════════════════════════════════════════
#  Leaderboard
# ══════════════════════════════════════════════════════════

async def cmd_leaderboard(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    chat_id = update.effective_chat.id
    top     = get_top_players(chat_id, limit=5)

    if not top:
        await update.message.reply_text("🏆 لا توجد بيانات بعد!\nاللعب أولاً 🎮")
        return

    medals = ["🥇", "🥈", "🥉", "4️⃣", "5️⃣"]
    lines  = ["🏆 *متصدرو الألعاب*\n━━━━━━━━━━━━━━━━━━"]
    for i, p in enumerate(top):
        name  = p.get("username") or f"User {p['user_id']}"
        lines.append(
            f"{medals[i]} [{name}](tg://user?id={p['user_id']}) — {p['wins']} 🏆"
        )

    await update.message.reply_text(
        "\n".join(lines), parse_mode=ParseMode.MARKDOWN,
    )


# ══════════════════════════════════════════════════════════
#  قائمة الألعاب
# ══════════════════════════════════════════════════════════

async def cmd_games_menu(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    buttons = [
        [
            InlineKeyboardButton("🧠 مسابقة",      callback_data="game_trivia"),
            InlineKeyboardButton("✍️ كمّل الكلمة", callback_data="game_word"),
        ],
        [
            InlineKeyboardButton("🎲 خمن الرقم",  callback_data="game_number"),
            InlineKeyboardButton("🏆 المتصدرون",  callback_data="game_leaderboard"),
        ],
    ]
    await update.message.reply_text(
        "🎮 *قائمة الألعاب*\n\nاختر لعبة تبدأ بها! 👇",
        reply_markup = InlineKeyboardMarkup(buttons),
        parse_mode   = ParseMode.MARKDOWN,
    )


async def games_callback(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """الأزرار تبدأ اللعبة مباشرة."""
    query = update.callback_query
    await query.answer()

    try:
        await query.message.delete()
    except Exception:
        pass

    action = query.data
    if action == "game_trivia":
        await cmd_trivia(update, context)
    elif action == "game_word":
        await cmd_word_game(update, context)
    elif action == "game_number":
        await cmd_number_game(update, context)
    elif action == "game_leaderboard":
        await cmd_leaderboard(update, context)


# ══════════════════════════════════════════════════════════
#  دوال مساعدة
# ══════════════════════════════════════════════════════════

def _cancel_job(context: ContextTypes.DEFAULT_TYPE, name: str) -> None:
    """إلغاء job بالاسم بأمان — محمي من None job_queue."""
    if not context.job_queue:
        return
    for job in context.job_queue.get_jobs_by_name(name):
        job.schedule_removal()


def _schedule(
    context: ContextTypes.DEFAULT_TYPE,
    callback,
    delay: int,
    chat_id: int,
    name: str,
) -> None:
    """جدولة job بأمان — محمي من None job_queue."""
    if not context.job_queue:
        logger.warning(f"job_queue is None — cannot schedule {name}")
        return
    context.job_queue.run_once(
        callback,
        delay,
        data = {"chat_id": chat_id},
        name = name,
    )
