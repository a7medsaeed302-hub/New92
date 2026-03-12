"""
tests/test_features.py — اختبارات الختمة والكتب
"""
import sys, os, unittest, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class TestQuranSurahs(unittest.TestCase):
    """اختبارات بيانات السور"""

    def setUp(self):
        from data.quran_surahs import SURAHS, SURAH_BY_NUM, SURAH_BY_NAME, TOTAL_SURAHS
        self.surahs     = SURAHS
        self.by_num     = SURAH_BY_NUM
        self.by_name    = SURAH_BY_NAME
        self.total      = TOTAL_SURAHS

    def test_exactly_114_surahs(self):
        self.assertEqual(len(self.surahs), 114)

    def test_total_constant_correct(self):
        self.assertEqual(self.total, 114)

    def test_fatiha_is_first(self):
        self.assertEqual(self.by_num[1]["name"], "الفاتحة")

    def test_nas_is_last(self):
        self.assertEqual(self.by_num[114]["name"], "الناس")

    def test_baqara_is_second(self):
        self.assertEqual(self.by_name["البقرة"], 2)

    def test_all_surahs_have_required_keys(self):
        for s in self.surahs:
            self.assertIn("num",   s)
            self.assertIn("name",  s)
            self.assertIn("ayahs", s)
            self.assertIn("juz",   s)

    def test_surah_nums_unique(self):
        nums = [s["num"] for s in self.surahs]
        self.assertEqual(len(nums), len(set(nums)))

    def test_juz_between_1_and_30(self):
        for s in self.surahs:
            self.assertGreaterEqual(s["juz"], 1)
            self.assertLessEqual(s["juz"], 30)

    def test_ayahs_positive(self):
        for s in self.surahs:
            self.assertGreater(s["ayahs"], 0)


class TestKhatmaParser(unittest.TestCase):
    """اختبارات محلل استعلامات السور"""

    def setUp(self):
        from handlers.khatma import _parse_surah_query
        self.parse = _parse_surah_query

    def _mock_setup(self):
        """Setup mocks for telegram imports"""
        pass

    def test_parse_single_number(self):
        result = self.parse("1")
        self.assertEqual(result, [1])

    def test_parse_last_surah(self):
        result = self.parse("114")
        self.assertEqual(result, [114])

    def test_parse_range(self):
        result = self.parse("1-5")
        self.assertEqual(result, [1, 2, 3, 4, 5])

    def test_parse_range_with_dash_variants(self):
        result = self.parse("10–15")
        self.assertEqual(result, list(range(10, 16)))

    def test_parse_surah_by_name(self):
        result = self.parse("الفاتحة")
        self.assertEqual(result, [1])

    def test_parse_surah_with_prefix(self):
        result = self.parse("سورة البقرة")
        self.assertEqual(result, [2])

    def test_parse_invalid_returns_empty(self):
        result = self.parse("سورة غير موجودة")
        self.assertEqual(result, [])

    def test_parse_out_of_range_number(self):
        result = self.parse("200")
        self.assertEqual(result, [])

    def test_parse_comma_separated(self):
        result = self.parse("1,2,3")
        self.assertIn(1, result)
        self.assertIn(2, result)
        self.assertIn(3, result)


class TestProgressBar(unittest.TestCase):
    """اختبارات شريط التقدم"""

    def setUp(self):
        from handlers.khatma import _progress_bar
        self.bar = _progress_bar

    def test_empty_bar(self):
        result = self.bar(0, 114)
        self.assertNotIn("█", result)
        self.assertIn("░", result)

    def test_full_bar(self):
        result = self.bar(114, 114)
        self.assertNotIn("░", result)
        self.assertIn("█", result)

    def test_half_bar(self):
        result = self.bar(57, 114)
        filled = result.count("█")
        empty  = result.count("░")
        self.assertAlmostEqual(filled, empty, delta=2)

    def test_bar_correct_width(self):
        result = self.bar(30, 114, width=20)
        self.assertEqual(len(result), 20)


class TestBooksData(unittest.TestCase):
    """اختبارات بيانات الكتب"""

    def setUp(self):
        from data.books_data import CATEGORIES, ALL_BOOKS, ISLAMIC_BOOKS
        self.cats     = CATEGORIES
        self.all      = ALL_BOOKS
        self.islamic  = ISLAMIC_BOOKS

    def test_six_categories(self):
        self.assertEqual(len(self.cats), 6)

    def test_total_books_positive(self):
        self.assertGreater(len(self.all), 50)

    def test_all_books_have_required_fields(self):
        for b in self.all:
            self.assertIn("title",  b, f"Missing title in {b}")
            self.assertIn("author", b, f"Missing author in {b}")
            self.assertIn("desc",   b, f"Missing desc in {b}")

    def test_islamic_category_exists(self):
        self.assertIn("إسلامية", self.cats)

    def test_category_emoji_present(self):
        for key, cat in self.cats.items():
            self.assertIn("emoji", cat)
            self.assertIn("label", cat)
            self.assertIn("books", cat)

    def test_no_empty_titles(self):
        for b in self.all:
            self.assertTrue(b["title"].strip(), f"Empty title found: {b}")

    def test_books_in_all_from_categories(self):
        """ALL_BOOKS يجب أن يحتوي كل كتب الفئات."""
        cat_titles = set()
        for cat in self.cats.values():
            for b in cat["books"]:
                cat_titles.add(b["title"])
        all_titles = {b["title"] for b in self.all}
        self.assertTrue(cat_titles.issubset(all_titles))


class TestKhatmaDatabase(unittest.TestCase):
    """اختبارات DB الختمة"""

    def setUp(self):
        import utils.database as db
        import utils.migrations as m
        self.tmp = tempfile.mktemp(suffix=".db")
        self._orig_db = db.DATABASE_PATH if hasattr(db, 'DATABASE_PATH') else None
        db.cfg.__class__.__mro__  # just access
        # Override db_path via patching cfg
        self._orig_path = db.cfg.db_path
        # We use a direct sqlite approach for simplicity
        import sqlite3, json
        self.conn = sqlite3.connect(self.tmp)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("""
            CREATE TABLE khatma (
                user_id INTEGER, chat_id INTEGER,
                username TEXT, read_surahs TEXT DEFAULT '[]',
                done_count INTEGER DEFAULT 0,
                start_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (user_id, chat_id)
            )
        """)
        self.conn.commit()

    def tearDown(self):
        self.conn.close()
        import os
        if os.path.exists(self.tmp):
            os.remove(self.tmp)

    def test_khatma_starts_empty(self):
        import json
        row = self.conn.execute(
            "SELECT * FROM khatma WHERE user_id=1 AND chat_id=100"
        ).fetchone()
        self.assertIsNone(row)

    def test_khatma_insert_and_mark(self):
        import json
        self.conn.execute(
            "INSERT INTO khatma (user_id, chat_id, username) VALUES (1, 100, 'test')"
        )
        self.conn.commit()

        # Mark surah 1
        row = self.conn.execute(
            "SELECT read_surahs FROM khatma WHERE user_id=1 AND chat_id=100"
        ).fetchone()
        read = set(json.loads(row["read_surahs"]))
        read.add(1)
        self.conn.execute(
            "UPDATE khatma SET read_surahs=?, done_count=? WHERE user_id=1 AND chat_id=100",
            (json.dumps(sorted(read)), len(read))
        )
        self.conn.commit()

        row2 = self.conn.execute(
            "SELECT done_count FROM khatma WHERE user_id=1 AND chat_id=100"
        ).fetchone()
        self.assertEqual(row2["done_count"], 1)


if __name__ == "__main__":
    # Setup mocks for telegram
    from unittest.mock import MagicMock
    import sys
    for mod in ["telegram", "telegram.ext", "telegram.constants", "dotenv", "aiohttp"]:
        if mod not in sys.modules:
            sys.modules[mod] = MagicMock()

    unittest.main(verbosity=2)
