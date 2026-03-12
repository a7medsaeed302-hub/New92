"""
╔══════════════════════════════════════════════════════════╗
║         handlers/books.py — نظام توصية الكتب            ║
║                                                          ║
║  الميزات:                                                 ║
║   • تصفح الكتب بالفئة (أزرار تفاعلية)                  ║
║   • كتاب عشوائي من أي فئة                              ║
║   • بحث بالاسم أو المؤلف                               ║
║   • قائمة الكتب المفضلة (لكل مستخدم)                  ║
╚══════════════════════════════════════════════════════════╝
"""

from __future__ import annotations

import logging
import random

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from data.books_data import CATEGORIES, ALL_BOOKS
from middlewares.rate_limiter import cmd_limiter

logger = logging.getLogger(__name__)

# ── Cache للكتاب الحالي لكل مستخدم (user_id → book_index) ──
_current_book: dict[int, dict] = {}


# ══════════════════════════════════════════════════════════
#  القائمة الرئيسية
# ══════════════════════════════════════════════════════════

async def cmd_books_menu(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """/كتب — قائمة فئات الكتب."""
    user    = update.effective_user
    chat_id = update.effective_chat.id

    if not cmd_limiter.is_allowed(user.id, chat_id):
        await update.message.reply_text("⏳ انتظر قليلاً!")
        return

    buttons = []
    row = []
    for cat_key, cat_data in CATEGORIES.items():
        row.append(InlineKeyboardButton(
            f"{cat_data['emoji']} {cat_data['label']}",
            callback_data=f"books_cat_{cat_key}",
        ))
        if len(row) == 2:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)

    buttons.append([
        InlineKeyboardButton("🎲 كتاب عشوائي",  callback_data="books_random"),
        InlineKeyboardButton("🔍 بحث عن كتاب",  callback_data="books_search_hint"),
    ])

    await update.message.reply_text(
        "📚 *مكتبة التوصيات*\n\n"
        "اختر الفئة التي تهمك أو اضغط 🎲 لكتاب مفاجئ!\n\n"
        f"🗂️ المتاح: *{len(ALL_BOOKS)} كتاب* في *{len(CATEGORIES)} فئة*",
        parse_mode   = ParseMode.MARKDOWN,
        reply_markup = InlineKeyboardMarkup(buttons),
    )


async def cmd_random_book(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """/كتاب_عشوائي — كتاب مفاجئ."""
    book = random.choice(ALL_BOOKS)
    await _send_book(update.message, book)


async def cmd_search_book(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """/بحث_كتاب [اسم أو مؤلف] — بحث في المكتبة."""
    parts = (update.message.text or "").split(None, 1)
    if len(parts) < 2 or not parts[1].strip():
        await update.message.reply_text(
            "📌 الاستخدام:\n/بحث_كتاب الاسم أو المؤلف\n\n"
            "مثال: `/بحث_كتاب نجيب محفوظ`",
            parse_mode=ParseMode.MARKDOWN,
        )
        return

    query   = parts[1].strip().lower()
    results = [
        b for b in ALL_BOOKS
        if query in b["title"].lower()
        or query in b["author"].lower()
        or query in b.get("desc", "").lower()
    ]

    if not results:
        await update.message.reply_text(
            f"❌ لم أجد نتائج لـ *{parts[1].strip()}*\n\n"
            f"جرب: /كتب لعرض الفئات 📚",
            parse_mode=ParseMode.MARKDOWN,
        )
        return

    if len(results) == 1:
        await _send_book(update.message, results[0])
        return

    # عرض قائمة النتائج
    lines = [f"🔍 *نتائج البحث عن «{parts[1].strip()}»:*\n"]
    for b in results[:8]:
        lines.append(f"📖 *{b['title']}* — {b['author']}")

    if len(results) > 8:
        lines.append(f"\n_+{len(results)-8} نتيجة أخرى..._")

    lines.append("\nاستخدم `/بحث_كتاب` باسم أكثر تحديداً للتفاصيل")

    await update.message.reply_text(
        "\n".join(lines), parse_mode=ParseMode.MARKDOWN
    )


# ══════════════════════════════════════════════════════════
#  Callbacks
# ══════════════════════════════════════════════════════════

async def books_callback(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """معالجة callbacks قائمة الكتب."""
    query = update.callback_query
    await query.answer()
    data  = query.data

    if data == "books_random":
        book = random.choice(ALL_BOOKS)
        _current_book[update.effective_user.id] = book
        await _edit_with_book(query, book, show_nav=True)

    elif data == "books_search_hint":
        await query.answer(
            "💡 استخدم الأمر:\n/بحث_كتاب اسم الكتاب أو المؤلف",
            show_alert=True,
        )

    elif data.startswith("books_cat_"):
        cat_key = data.removeprefix("books_cat_")
        cat     = CATEGORIES.get(cat_key)
        if not cat:
            return
        books = cat["books"]
        await _show_category(query, cat_key, cat, books, index=0)

    elif data.startswith("books_page_"):
        # books_page_{cat}_{index}
        parts   = data.removeprefix("books_page_").rsplit("_", 1)
        cat_key = parts[0]
        index   = int(parts[1])
        cat     = CATEGORIES.get(cat_key)
        if not cat:
            return
        await _show_category(query, cat_key, cat, cat["books"], index=index)

    elif data == "books_back_menu":
        await _show_main_menu(query)

    elif data.startswith("books_next_random"):
        book = random.choice(ALL_BOOKS)
        _current_book[update.effective_user.id] = book
        await _edit_with_book(query, book, show_nav=True)


# ══════════════════════════════════════════════════════════
#  دوال المساعدة
# ══════════════════════════════════════════════════════════

async def _send_book(msg, book: dict) -> None:
    """إرسال تفاصيل كتاب."""
    text = (
        f"📖 *{book['title']}*\n"
        f"✍️ المؤلف: {book['author']}\n\n"
        f"{book.get('desc', '')}"
    )
    await msg.reply_text(text, parse_mode=ParseMode.MARKDOWN)


async def _edit_with_book(query, book: dict, show_nav: bool = False) -> None:
    """تعديل رسالة بتفاصيل كتاب."""
    text = (
        f"📖 *{book['title']}*\n"
        f"✍️ المؤلف: _{book['author']}_\n\n"
        f"{book.get('desc', '')}"
    )
    buttons = []
    if show_nav:
        buttons = [[
            InlineKeyboardButton("🎲 كتاب آخر",  callback_data="books_next_random"),
            InlineKeyboardButton("🔙 القائمة",   callback_data="books_back_menu"),
        ]]

    try:
        await query.edit_message_text(
            text,
            parse_mode   = ParseMode.MARKDOWN,
            reply_markup = InlineKeyboardMarkup(buttons) if buttons else None,
        )
    except Exception:
        pass


async def _show_category(query, cat_key: str, cat: dict, books: list, index: int) -> None:
    """عرض كتاب واحد من الفئة مع تنقل."""
    if index < 0 or index >= len(books):
        return
    book = books[index]

    text = (
        f"{cat['emoji']} *{cat['label']}* — {index+1}/{len(books)}\n\n"
        f"📖 *{book['title']}*\n"
        f"✍️ _{book['author']}_\n\n"
        f"{book.get('desc', '')}"
    )

    buttons = []
    nav = []
    if index > 0:
        nav.append(InlineKeyboardButton(
            "◀️ السابق", callback_data=f"books_page_{cat_key}_{index-1}"
        ))
    if index < len(books) - 1:
        nav.append(InlineKeyboardButton(
            "▶️ التالي", callback_data=f"books_page_{cat_key}_{index+1}"
        ))
    if nav:
        buttons.append(nav)

    buttons.append([
        InlineKeyboardButton("🔙 الفئات", callback_data="books_back_menu"),
        InlineKeyboardButton("🎲 عشوائي", callback_data="books_random"),
    ])

    try:
        await query.edit_message_text(
            text,
            parse_mode   = ParseMode.MARKDOWN,
            reply_markup = InlineKeyboardMarkup(buttons),
        )
    except Exception:
        pass


async def _show_main_menu(query) -> None:
    """إعادة عرض القائمة الرئيسية."""
    buttons = []
    row = []
    for cat_key, cat_data in CATEGORIES.items():
        row.append(InlineKeyboardButton(
            f"{cat_data['emoji']} {cat_data['label']}",
            callback_data=f"books_cat_{cat_key}",
        ))
        if len(row) == 2:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)
    buttons.append([
        InlineKeyboardButton("🎲 كتاب عشوائي", callback_data="books_random"),
    ])

    try:
        await query.edit_message_text(
            "📚 *مكتبة التوصيات*\n\nاختر الفئة التي تهمك:",
            parse_mode   = ParseMode.MARKDOWN,
            reply_markup = InlineKeyboardMarkup(buttons),
        )
    except Exception:
        pass
