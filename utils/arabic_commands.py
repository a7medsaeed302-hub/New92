"""
arabic_commands.py
==================
يوفر دعماً للأوامر العربية في python-telegram-bot v21
بما أن CommandHandler يرفض النصوص العربية، نستخدم
MessageHandler + Regex لاعتراض /أمر_عربي وتوجيهه للـ handler الصحيح.
"""
from __future__ import annotations

import re
from typing import Callable

from telegram import Update
from telegram.ext import ContextTypes, MessageHandler, filters


# ─────────────────────────────────────────────
#  نوع الـ Handler
# ─────────────────────────────────────────────
HandlerFunc = Callable[[Update, ContextTypes.DEFAULT_TYPE], None]

# جدول التوجيه: أمر → دالة
_ARABIC_ROUTES: dict[str, HandlerFunc] = {}


def arabic_command(*commands: str):
    """ديكوريتر يسجّل دالة كأمر عربي واحد أو أكثر."""
    def decorator(func: HandlerFunc) -> HandlerFunc:
        for cmd in commands:
            _ARABIC_ROUTES[cmd.strip().lstrip("/")] = func
        return func
    return decorator


def register_arabic_commands(func: HandlerFunc, *commands: str) -> None:
    """تسجيل أمر عربي برمجياً بدون ديكوريتر."""
    for cmd in commands:
        _ARABIC_ROUTES[cmd.strip().lstrip("/")] = func


# ─────────────────────────────────────────────
#  الـ Dispatcher الرئيسي
# ─────────────────────────────────────────────
_CMD_PATTERN = re.compile(r"^/([^\s@]+)(?:@\S+)?(?:\s|$)", re.UNICODE)


async def _arabic_dispatcher(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:  # type: ignore[override]
    """يعترض كل رسالة نصية تبدأ بـ / ويوجّهها للـ handler المسجّل."""
    msg = update.effective_message
    if not msg or not msg.text:
        return

    m = _CMD_PATTERN.match(msg.text)
    if not m:
        return

    cmd = m.group(1).lower()
    handler = _ARABIC_ROUTES.get(cmd)
    if handler:
        await handler(update, context)


def get_arabic_command_handler() -> MessageHandler:
    """يُعيد MessageHandler جاهزاً للتسجيل في الـ Application."""
    # نرشّح: نص يبدأ بـ / وليس أمراً إنجليزياً معياريًا
    arabic_cmd_filter = (
        filters.TEXT
        & filters.Regex(r"^/")
        & ~filters.COMMAND   # نتجاهل الأوامر المعيارية (a-z) — هي محمية بـ CommandHandler
    )
    return MessageHandler(arabic_cmd_filter, _arabic_dispatcher)
