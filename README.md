# 🌸 بوت مرام v5

![Tests](https://github.com/your-username/bot_v5/actions/workflows/tests.yml/badge.svg)
![Python](https://img.shields.io/badge/python-3.11%2B-blue)
![License](https://img.shields.io/badge/license-MIT-green)

> بوت تيليجرام احترافي للحماية والتنظيم — Python + python-telegram-bot v21

---

## ✨ ما الجديد في v5؟

| # | التحسين | النوع |
|---|---------|-------|
| 1 | إصلاح Anti-Raid (كانت غير مسجّلة) | 🐛 Bug Fix |
| 2 | إصلاح `/تخطي` للعبة "خمن الرقم" | 🐛 Bug Fix |
| 3 | إصلاح أزرار قائمة الألعاب (الآن تبدأ فوراً) | 🐛 Bug Fix |
| 4 | `invalidate_admin_cache` بعد Promote/Demote | 🐛 Bug Fix |
| 5 | Smart Game Dispatcher — DB query واحد بدل 3 | ⚡ Performance |
| 6 | Regex للكلمات المحظورة بدل O(n) loop | ⚡ Performance |
| 7 | Rate Limiting للأوامر (Token Bucket) | ⚡ Performance |
| 8 | `normalize_arabic` في فحص الكلمات المحظورة | ✅ Quality |
| 9 | `BotConfig` dataclass بدل متغيرات مبعثرة | ✅ Quality |
| 10 | Anti-Forward من القنوات | 🆕 Feature |
| 11 | **Captcha handler مكتمل** | 🆕 Feature |
| 12 | **OWNER_REPLIES مفعّلة** (رد نصي 30% احتمال) | 🐛 Bug Fix |
| 13 | **GitHub Actions CI** | ✅ Quality |
| 14 | **Tests شاملة** (helpers + rate_limiter + config) | ✅ Quality |
| 15 | **.gitignore + .env.example آمن** | 🔒 Security |

---

## 🚀 التشغيل السريع

### 1. متطلبات النظام
- Python 3.11+
- pip

### 2. تثبيت المكتبات
```bash
pip install -r requirements.txt
```

### 3. إعداد ملف `.env`
```bash
cp .env.example .env
# عدّل .env وضع التوكن الحقيقي
```

### 4. تشغيل البوت
```bash
python main.py
```

---

## 🐳 Docker

```bash
docker-compose up -d
```

---

## 🧪 تشغيل الاختبارات

```bash
# تثبيت أدوات التطوير
pip install -r requirements-dev.txt

# تشغيل كل الاختبارات
python -m pytest tests/ -v

# أو بتفصيل أكثر
python tests/test_protection.py
```

---

## 🏗️ هيكل المشروع

```
bot_v5/
├── main.py                  # نقطة الدخول + تسجيل الـ handlers
├── config.py                # BotConfig dataclass + validation
├── requirements.txt
├── requirements-dev.txt     # أدوات التطوير والاختبار
├── Dockerfile
├── docker-compose.yml
│
├── handlers/
│   ├── admin.py             # حظر/كتم/تحذير/إعدادات
│   ├── captcha.py           # ✅ Captcha للأعضاء الجدد
│   ├── commands.py          # أوامر عامة
│   ├── games.py             # ألعاب ومسابقات
│   ├── protection.py        # Anti-Spam/Link/Flood/Raid/CAS
│   ├── quran.py             # آيات + تسبيح
│   ├── responses.py         # ردود تلقائية
│   └── welcome.py           # ترحيب + وداع
│
├── data/
│   ├── bot_responses.py     # ردود + ألعاب
│   ├── islamic_content.py   # آيات + أذكار
│   └── owner_replies.py     # ردود المالك + كلمات محظورة
│
├── middlewares/
│   └── rate_limiter.py      # Token Bucket Rate Limiting
│
├── services/
│   ├── error_handler.py     # أخطاء → المالك
│   └── http_client.py       # HTTP Session دائمة
│
├── utils/
│   ├── arabic_commands.py   # Router الأوامر العربية
│   ├── database.py          # Connection Pool + Cache + Async
│   ├── helpers.py           # Admin Cache + Link/Word Detection
│   ├── migrations.py        # DB Schema Migrations
│   └── profiler.py          # قياس الأداء
│
└── tests/
    ├── test_protection.py
    ├── test_helpers.py       # ✅ جديد
    ├── test_rate_limiter.py  # ✅ جديد
    └── test_config.py        # ✅ جديد
```

---

## ⚙️ Message Pipeline

```
group=-2  │ instant_bad_word_delete   ← حذف ألفاظ فوري
group=-1  │ react_owner               ← ❤️ + رد عشوائي للمالك
group= 0  │ CAS + Captcha             ← حظر تلقائي + تحقق
group= 1  │ welcome / farewell        ← ترحيب + Anti-Raid
group= 2  │ check_message             ← حماية شاملة
group= 3  │ dispatch_game_answer      ← إجابات الألعاب
group= 4  │ handle_text_responses     ← ردود تلقائية
group= 5  │ arabic_commands           ← أوامر عربية
group= 6  │ unknown_command           ← أوامر غير معروفة
```

---

## 🔒 الأمان

- **لا ترفع `.env`** — محمي بـ `.gitignore`
- **`.env.example`** يحتوي فقط على أمثلة وهمية
- يمكنك تشغيل `git rm --cached .env` لو رفعته بالغلط

---

## 📞 التواصل

للأسئلة والدعم: راجع المالك المُعرَّف في `.env`
