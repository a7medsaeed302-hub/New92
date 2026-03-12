"""
╔══════════════════════════════════════════════════════════╗
║        services/http_client.py — HTTP Session دائمة     ║
║                                                          ║
║  المشكلة القديمة:                                        ║
║    مع كل عضو جديد → ClientSession تُنشأ ثم تُتلف        ║
║    = TCP handshake + DNS lookup في كل مرة               ║
║                                                          ║
║  الحل:                                                   ║
║    session واحدة دائمة طول عمر البوت                    ║
║    = اتصال واحد يُعاد استخدامه (Keep-Alive)             ║
╚══════════════════════════════════════════════════════════╝
"""

from __future__ import annotations

import logging

import aiohttp

logger = logging.getLogger(__name__)

_session: aiohttp.ClientSession | None = None


async def get_session() -> aiohttp.ClientSession:
    """
    استرجاع الـ session الدائمة — تُنشأ مرة واحدة فقط.
    Thread-safe لأن asyncio single-threaded.
    """
    global _session
    if _session is None or _session.closed:
        connector = aiohttp.TCPConnector(
            limit               = 20,    # max concurrent connections
            limit_per_host      = 5,     # max per host
            ttl_dns_cache       = 300,   # كاش DNS 5 دقائق — بدون lookup مع كل request
            enable_cleanup_closed = True,
            keepalive_timeout   = 30,    # Keep-Alive 30 ثانية
        )
        timeout  = aiohttp.ClientTimeout(
            total   = 4,    # max total time
            connect = 1,    # max connection time
            sock_read = 3,  # max read time
        )
        _session = aiohttp.ClientSession(
            connector = connector,
            timeout   = timeout,
            headers   = {"User-Agent": "MaramBot/5.0"},
        )
        logger.info("✅ HTTP session initialized (persistent)")
    return _session


async def close_session() -> None:
    """أغلق الـ session بنظافة عند إيقاف البوت."""
    global _session
    if _session and not _session.closed:
        await _session.close()
        _session = None
        logger.info("✅ HTTP session closed")
