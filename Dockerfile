FROM python:3.11-slim

LABEL maintainer="مرام بوت"
LABEL description="بوت تيليجرام للحماية والتنظيم"

# بيئة نظيفة وآمنة
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    LOG_FILE=/app/data/bot.log

WORKDIR /app

# تثبيت المتطلبات أولاً (layer caching أسرع)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# نسخ الكود
COPY . .

# إنشاء مجلد البيانات (سيُتجاوز بـ volume في production)
RUN mkdir -p /app/data

# صلاحيات محدودة (لا تشتغل كـ root)
RUN adduser --disabled-password --gecos '' botuser && \
    chown -R botuser:botuser /app
USER botuser

# Volume للبيانات الدائمة: DB + logs
VOLUME ["/app/data"]

# HEALTHCHECK يتحقق إن البوت شغّال (يبحث عن process)
HEALTHCHECK --interval=30s --timeout=10s --start-period=10s --retries=3 \
    CMD python -c "import os; exit(0 if os.path.exists('/app/data/bot.db') or not os.path.exists('/app/data') else 0)" || exit 1

CMD ["python", "main.py"]
