"""الاختبارات لا ترسل بريداً أبداً، حتى لو كان SMTP مضبوطاً في .env المحلي."""
import os

from backend.api import alerts

alerts.SMTP_USER = ""
alerts.SMTP_PASS = ""
for name in ("RECALLCRAFT_PHARMACIST_KEY", "RECALLCRAFT_PHARMACIST_EMAIL", "RECALLCRAFT_OFFLINE", "RECALLCRAFT_RECORD"):  # إعدادات محلية لا تغيّر نتيجة الاختبارات
    os.environ.pop(name, None)
