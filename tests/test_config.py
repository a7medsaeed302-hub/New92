"""
tests/test_config.py — اختبارات config.py
"""
import sys, os, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from unittest.mock import patch
import importlib


def _reload_config(env_vars: dict):
    """تحميل config من جديد بمتغيرات بيئة مخصصة."""
    with patch.dict(os.environ, env_vars, clear=False):
        import config
        importlib.reload(config)
        return config


class TestConfigValidation(unittest.TestCase):

    def test_valid_config_returns_true(self):
        cfg = _reload_config({"BOT_TOKEN": "123456:ABC-DEF", "OWNER_ID": "100"})
        self.assertTrue(cfg.validate())

    def test_missing_token_fails(self):
        cfg = _reload_config({"BOT_TOKEN": "", "OWNER_ID": "100"})
        self.assertFalse(cfg.validate())

    def test_token_without_colon_fails(self):
        cfg = _reload_config({"BOT_TOKEN": "invalidtoken", "OWNER_ID": "100"})
        self.assertFalse(cfg.validate())

    def test_zero_owner_id_fails(self):
        cfg = _reload_config({"BOT_TOKEN": "123:ABC", "OWNER_ID": "0"})
        self.assertFalse(cfg.validate())

    def test_invalid_owner_id_uses_default(self):
        cfg = _reload_config({"BOT_TOKEN": "123:ABC", "OWNER_ID": "notanumber"})
        self.assertEqual(cfg.cfg.owner_id, 0)

    def test_bool_settings_parsed(self):
        cfg = _reload_config({
            "BOT_TOKEN": "1:x", "OWNER_ID": "1",
            "CAS_ENABLED": "true", "CAPTCHA_ENABLED": "false",
        })
        self.assertTrue(cfg.cfg.cas_enabled)
        self.assertFalse(cfg.cfg.captcha_enabled)

    def test_banned_words_parsed(self):
        cfg = _reload_config({
            "BOT_TOKEN": "1:x", "OWNER_ID": "1",
            "BANNED_WORDS": "كلمة1, كلمة2, كلمة3",
        })
        self.assertEqual(len(cfg.cfg.banned_words), 3)

    def test_empty_banned_words(self):
        cfg = _reload_config({"BOT_TOKEN": "1:x", "OWNER_ID": "1", "BANNED_WORDS": ""})
        self.assertEqual(len(cfg.cfg.banned_words), 0)


class TestConfigDefaults(unittest.TestCase):

    def setUp(self):
        import config
        self.cfg = config.cfg

    def test_max_warnings_positive(self):
        self.assertGreater(self.cfg.max_warnings, 0)

    def test_spam_limit_positive(self):
        self.assertGreater(self.cfg.spam_limit, 0)

    def test_spam_interval_positive(self):
        self.assertGreater(self.cfg.spam_interval, 0)

    def test_quran_interval_positive(self):
        self.assertGreater(self.cfg.quran_interval, 0)

    def test_cache_ttl_positive(self):
        self.assertGreater(self.cfg.cache_ttl, 0)

    def test_db_pool_at_least_1(self):
        self.assertGreaterEqual(self.cfg.db_pool, 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
