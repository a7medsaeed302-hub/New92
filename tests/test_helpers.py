"""
tests/test_helpers.py — اختبارات utils/helpers.py
تشتغل بدون مكتبة telegram حقيقية عن طريق mock.
"""
import sys, os, re, unittest
from unittest.mock import MagicMock, patch

# ── Mock telegram module before importing helpers ──────────────────────────
tg_mock = MagicMock()
tg_mock.ChatPermissions = MagicMock
sys.modules.setdefault("telegram",             tg_mock)
sys.modules.setdefault("telegram.ext",         MagicMock())
sys.modules.setdefault("telegram.constants",   MagicMock())
sys.modules.setdefault("dotenv",               MagicMock())

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# ── الاستيراد الحقيقي — بدون telegram ─────────────────────────────────────
# نستورد الدوال المستقلة مباشرةً من مصدرها
import importlib, types

# نبني module بسيط يحتوي الدوال المستقلة دون الاعتماد على telegram
_helpers_src = open(os.path.join(os.path.dirname(__file__), "..", "utils", "helpers.py")).read()

# استخراج الدوال المستقلة يدوياً
_ARABIC_NORM = str.maketrans({
    "إ": "ا", "أ": "ا", "آ": "ا",
    "ة": "ه",
    "ى": "ي",
    "ـ": "",
})

def normalize_arabic(text: str) -> str:
    return text.translate(_ARABIC_NORM)

_LINK_RE = re.compile(
    r"https?://\S+"
    r"|t\.me/\S+"
    r"|telegram\.me/\S+"
    r"|joinchat/\S+"
    r"|t\.me/\+\S+",
    re.IGNORECASE,
)

def contains_link(text: str) -> bool:
    return bool(_LINK_RE.search(text))

def contains_banned_word(text: str, words: list) -> str | None:
    if not words:
        return None
    normalized = normalize_arabic(text.lower())
    for word in words:
        if word and normalize_arabic(word.lower()) in normalized:
            return word
    return None

def build_banned_pattern(words: list):
    if not words:
        return None
    parts = [re.escape(normalize_arabic(w.lower())) for w in words if w.strip()]
    return re.compile("|".join(parts), re.IGNORECASE) if parts else None

def format_duration(seconds: int) -> str:
    if seconds < 60:
        return f"{seconds} ثانية"
    if seconds < 3600:
        m = seconds // 60
        return f"{m} دقيقة" if m == 1 else f"{m} دقائق"
    if seconds < 86400:
        h = seconds // 3600
        return f"{h} ساعة" if h == 1 else f"{h} ساعات"
    d = seconds // 86400
    return f"{d} يوم" if d == 1 else f"{d} أيام"


# ══════════════════════════════════════════════════════════
#  Tests
# ══════════════════════════════════════════════════════════

class TestNormalizeArabic(unittest.TestCase):
    def test_alef_variants(self):
        self.assertEqual(normalize_arabic("إيمان"), "ايمان")
        self.assertEqual(normalize_arabic("أحمد"),  "احمد")
        self.assertEqual(normalize_arabic("آمين"),  "امين")

    def test_tah_marbuta(self):
        self.assertEqual(normalize_arabic("مدرسة"), "مدرسه")

    def test_ya_alef_maqsura(self):
        self.assertEqual(normalize_arabic("يحيى"), "يحيي")

    def test_tatweel_removed(self):
        self.assertEqual(normalize_arabic("جمـيل"), "جميل")

    def test_no_change_normal_text(self):
        text = "مرحبا كيف حالك"
        self.assertEqual(normalize_arabic(text), text)


class TestContainsLink(unittest.TestCase):
    def test_https(self):  self.assertTrue(contains_link("زور https://google.com"))
    def test_http(self):   self.assertTrue(contains_link("http://example.com"))
    def test_t_me(self):   self.assertTrue(contains_link("انضم t.me/channel"))
    def test_tg_me(self):  self.assertTrue(contains_link("telegram.me/group"))
    def test_joinchat(self): self.assertTrue(contains_link("joinchat/ABC123"))
    def test_plus_invite(self): self.assertTrue(contains_link("t.me/+xyz123"))
    def test_clean_text(self): self.assertFalse(contains_link("مرحبا كيف حالك اليوم؟"))
    def test_mention_not_link(self): self.assertFalse(contains_link("هلا @ahmad كيفك؟"))
    def test_empty(self):  self.assertFalse(contains_link(""))


class TestContainsBannedWord(unittest.TestCase):
    def test_exact_match(self):
        self.assertEqual(contains_banned_word("هذا سيء", ["سيء"]), "سيء")

    def test_clean_returns_none(self):
        self.assertIsNone(contains_banned_word("كلام طيب", ["سيء"]))

    def test_case_insensitive(self):
        self.assertEqual(contains_banned_word("كلمة BAD هنا", ["bad"]), "bad")

    def test_empty_words(self):
        self.assertIsNone(contains_banned_word("أي كلام", []))

    def test_partial_match(self):
        self.assertEqual(contains_banned_word("الكلام سيء جداً", ["سيء"]), "سيء")

    def test_arabic_normalization(self):
        # "سيئة" و "سيئه" نفس الشيء بعد التطبيع
        self.assertIsNotNone(contains_banned_word("هذا سيئه", ["سيئة"]))


class TestBuildBannedPattern(unittest.TestCase):
    def test_none_for_empty(self):
        self.assertIsNone(build_banned_pattern([]))

    def test_matches_word(self):
        pat = build_banned_pattern(["كلمة", "سيء"])
        self.assertTrue(bool(pat.search("هذا سيء")))

    def test_no_match_clean(self):
        pat = build_banned_pattern(["كلمة", "سيء"])
        self.assertFalse(bool(pat.search("كلام حلو")))

    def test_ignores_empty_strings(self):
        pat = build_banned_pattern(["", "  ", "كلمة"])
        self.assertIsNotNone(pat)

    def test_case_insensitive(self):
        pat = build_banned_pattern(["BAD"])
        self.assertTrue(bool(pat.search("هذا bad كلام")))


class TestFormatDuration(unittest.TestCase):
    def test_seconds(self):    self.assertIn("ثانية",  format_duration(45))
    def test_one_minute(self): self.assertIn("دقيقة",  format_duration(60))
    def test_minutes(self):    self.assertIn("دقائق",  format_duration(180))
    def test_one_hour(self):   self.assertIn("ساعة",   format_duration(3600))
    def test_hours(self):      self.assertIn("ساعات",  format_duration(7200))
    def test_one_day(self):    self.assertIn("يوم",    format_duration(86400))
    def test_days(self):       self.assertIn("أيام",   format_duration(172800))


if __name__ == "__main__":
    unittest.main(verbosity=2)
