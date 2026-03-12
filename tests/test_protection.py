"""
tests/test_protection.py - اختبارات نظام الحماية
يمكن تشغيلها بدون توكن حقيقي
"""

import sys
import os
import unittest
from unittest.mock import patch

# إضافة مسار المشروع
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


# ══════════════════════════════════════════
#  اختبارات helpers
# ══════════════════════════════════════════

class TestHelpers(unittest.TestCase):

    def setUp(self):
        from utils.helpers import contains_link, contains_banned_word
        self.contains_link = contains_link
        self.contains_banned_word = contains_banned_word

    # Anti-Link
    def test_detects_https_links(self):
        self.assertTrue(self.contains_link("زور موقعنا https://example.com"))

    def test_detects_tme_links(self):
        self.assertTrue(self.contains_link("انضم على t.me/channel"))

    def test_detects_telegram_me(self):
        self.assertTrue(self.contains_link("رابط telegram.me/group"))

    def test_ignores_normal_text(self):
        self.assertFalse(self.contains_link("مرحبا كيف حالك"))

    def test_ignores_normal_mention(self):
        # @mention عادي مش رابط بعد الإصلاح
        self.assertFalse(self.contains_link("هلا @ahmad كيفك؟"))

    def test_detects_join_link(self):
        self.assertTrue(self.contains_link("joinchat/ABC123"))

    def test_detects_new_invite_link(self):
        self.assertTrue(self.contains_link("t.me/+ABC123xyz"))

    # Anti-Word
    def test_detects_banned_word(self):
        result = self.contains_banned_word("هذا الكلام سيء", ["سيء", "قبيح"])
        self.assertEqual(result, "سيء")

    def test_returns_none_for_clean_text(self):
        result = self.contains_banned_word("كلام طيب جداً", ["سيء"])
        self.assertIsNone(result)

    def test_case_insensitive(self):
        result = self.contains_banned_word("كلمة BAD هنا", ["bad"])
        self.assertEqual(result, "bad")


# ══════════════════════════════════════════
#  اختبارات Anti-Duplicate
# ══════════════════════════════════════════

class TestAntiDuplicate(unittest.TestCase):

    def setUp(self):
        # reset state
        import handlers.protection as p
        p._dup_tracker.clear()
        from handlers.protection import _is_duplicate
        self.is_dup = _is_duplicate

    def test_first_message_not_duplicate(self):
        self.assertFalse(self.is_dup(1, 100, "مرحبا"))

    def test_same_message_is_duplicate(self):
        self.is_dup(1, 100, "مرحبا")
        self.assertTrue(self.is_dup(1, 100, "مرحبا"))

    def test_different_message_not_duplicate(self):
        self.is_dup(1, 100, "مرحبا")
        self.assertFalse(self.is_dup(1, 100, "كيف حالك"))

    def test_different_user_not_duplicate(self):
        self.is_dup(1, 100, "مرحبا")
        self.assertFalse(self.is_dup(2, 100, "مرحبا"))

    def test_different_chat_not_duplicate(self):
        self.is_dup(1, 100, "مرحبا")
        self.assertFalse(self.is_dup(1, 200, "مرحبا"))

    def test_whitespace_normalized(self):
        self.is_dup(1, 100, "مرحبا  ")
        self.assertTrue(self.is_dup(1, 100, "  مرحبا"))

    def test_max_history_respected(self):
        import handlers.protection as p
        p._DUP_WINDOW = 3
        msgs = ["رسالة 1", "رسالة 2", "رسالة 3", "رسالة 4"]
        for m in msgs:
            self.is_dup(1, 100, m)
        # رسالة 1 يجب أن تُنسى (تجاوزنا الحد)
        self.assertFalse(self.is_dup(1, 100, "رسالة 1"))


# ══════════════════════════════════════════
#  اختبارات _flood_check
# ══════════════════════════════════════════

class TestFloodChecker(unittest.TestCase):

    def setUp(self):
        import handlers.protection as p
        p._spam_tracker.clear()
        p._media_tracker.clear()

    def test_no_flood_within_limit(self):
        from handlers.protection import _flood_check, _spam_tracker, _spam_lock
        result = False
        for _ in range(4):  # limit=5, لم يصل الحد بعد
            result = _flood_check(_spam_tracker, _spam_lock, 1, 100, 5, 10)
        self.assertFalse(result)

    def test_flood_triggers_at_limit(self):
        from handlers.protection import _flood_check, _spam_tracker, _spam_lock
        result = False
        for _ in range(5):
            result = _flood_check(_spam_tracker, _spam_lock, 1, 100, 5, 10)
        self.assertTrue(result)

    def test_flood_resets_after_trigger(self):
        from handlers.protection import _flood_check, _spam_tracker, _spam_lock
        for _ in range(5):
            _flood_check(_spam_tracker, _spam_lock, 1, 100, 5, 10)
        result = _flood_check(_spam_tracker, _spam_lock, 1, 100, 5, 10)
        self.assertFalse(result)


# ══════════════════════════════════════════
#  اختبارات قاعدة البيانات
# ══════════════════════════════════════════

class TestDatabase(unittest.TestCase):

    def setUp(self):
        # استخدام قاعدة بيانات مؤقتة للاختبارات
        import utils.database as db
        db.DATABASE_PATH = ":memory:"
        # patch config too
        import config
        config.DATABASE_PATH = ":memory:"

    def test_warnings_start_at_zero(self):
        with patch("config.DATABASE_PATH", ":memory:"):
            import utils.database as db
            import tempfile, os
            tmp = tempfile.mktemp(suffix=".db")
            original = db.DATABASE_PATH
            db.DATABASE_PATH = tmp
            try:
                from utils.migrations import run_migrations
                run_migrations()
                self.assertEqual(db.get_warnings(999, 888), 0)
            finally:
                db.DATABASE_PATH = original
                if os.path.exists(tmp):
                    os.remove(tmp)

    def test_add_warning_increments(self):
        import tempfile, os
        import utils.database as db
        tmp = tempfile.mktemp(suffix=".db")
        original = db.DATABASE_PATH
        db.DATABASE_PATH = tmp
        try:
            from utils.migrations import run_migrations
            run_migrations()
            c1 = db.add_warning(1, 100, "test")
            c2 = db.add_warning(1, 100, "test2")
            self.assertEqual(c1, 1)
            self.assertEqual(c2, 2)
        finally:
            db.DATABASE_PATH = original
            if os.path.exists(tmp):
                os.remove(tmp)

    def test_reset_warnings(self):
        import tempfile, os
        import utils.database as db
        tmp = tempfile.mktemp(suffix=".db")
        original = db.DATABASE_PATH
        db.DATABASE_PATH = tmp
        try:
            from utils.migrations import run_migrations
            run_migrations()
            db.add_warning(1, 100, "test")
            db.reset_warnings(1, 100)
            self.assertEqual(db.get_warnings(1, 100), 0)
        finally:
            db.DATABASE_PATH = original
            if os.path.exists(tmp):
                os.remove(tmp)

    def test_banned_words_unique(self):
        import tempfile, os
        import utils.database as db
        tmp = tempfile.mktemp(suffix=".db")
        original = db.DATABASE_PATH
        db.DATABASE_PATH = tmp
        try:
            from utils.migrations import run_migrations
            run_migrations()
            db.add_banned_word(100, "كلمة")
            db.add_banned_word(100, "كلمة")  # مكرر
            words = db.get_banned_words(100)
            self.assertEqual(len(words), 1)
        finally:
            db.DATABASE_PATH = original
            if os.path.exists(tmp):
                os.remove(tmp)


# ══════════════════════════════════════════
#  اختبارات migrations
# ══════════════════════════════════════════

class TestMigrations(unittest.TestCase):

    def test_migrations_run_cleanly(self):
        import tempfile, os
        import utils.database as db
        from utils.migrations import run_migrations, get_schema_version, MIGRATIONS
        tmp = tempfile.mktemp(suffix=".db")
        original = db.DATABASE_PATH
        db.DATABASE_PATH = tmp
        import utils.migrations as m
        m.DATABASE_PATH = tmp
        try:
            run_migrations()
            version = get_schema_version()
            self.assertEqual(version, max(mg["version"] for mg in MIGRATIONS))
        finally:
            db.DATABASE_PATH = original
            m.DATABASE_PATH = original
            if os.path.exists(tmp):
                os.remove(tmp)

    def test_migrations_idempotent(self):
        """تشغيل الـ migrations مرتين لا يسبب أخطاء"""
        import tempfile, os
        import utils.database as db
        from utils.migrations import run_migrations
        import utils.migrations as m
        tmp = tempfile.mktemp(suffix=".db")
        db.DATABASE_PATH = tmp
        m.DATABASE_PATH = tmp
        try:
            run_migrations()
            run_migrations()  # مرة ثانية — يجب أن لا يسبب خطأ
        finally:
            db.DATABASE_PATH = "bot.db"
            m.DATABASE_PATH  = "bot.db"
            if os.path.exists(tmp):
                os.remove(tmp)


# ══════════════════════════════════════════
#  اختبارات config
# ══════════════════════════════════════════

class TestConfig(unittest.TestCase):

    def test_valid_token_format(self):
        with patch.dict(os.environ, {"BOT_TOKEN": "123456789:ABC-DEF", "OWNER_ID": "100"}):
            import importlib, config
            importlib.reload(config)
            self.assertTrue(config.validate_config())

    def test_invalid_token_no_colon(self):
        with patch.dict(os.environ, {"BOT_TOKEN": "invalidtoken", "OWNER_ID": "100"}):
            import importlib, config
            importlib.reload(config)
            self.assertFalse(config.validate_config())

    def test_missing_owner_id(self):
        with patch.dict(os.environ, {"BOT_TOKEN": "123:ABC", "OWNER_ID": "0"}):
            import importlib, config
            importlib.reload(config)
            self.assertFalse(config.validate_config())


# ══════════════════════════════════════════
#  تشغيل الاختبارات
# ══════════════════════════════════════════

if __name__ == "__main__":
    print("=" * 55)
    print("🧪 تشغيل اختبارات بوت مرام")
    print("=" * 55)

    loader = unittest.TestLoader()
    suite  = unittest.TestSuite()

    for cls in [
        TestHelpers,
        TestAntiDuplicate,
        TestFloodChecker,
        TestDatabase,
        TestMigrations,
        TestConfig,
    ]:
        suite.addTests(loader.loadTestsFromTestCase(cls))

    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)

    print("\n" + "=" * 55)
    if result.wasSuccessful():
        print(f"✅ كل الاختبارات نجحت! ({result.testsRun} اختبار)")
    else:
        print(f"❌ فشل {len(result.failures)} اختبار، خطأ {len(result.errors)}")
    print("=" * 55)

    sys.exit(0 if result.wasSuccessful() else 1)
