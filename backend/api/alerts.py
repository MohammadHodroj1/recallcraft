"""أداة العضو 3: send_alert — إرسال تنبيه حقيقي عبر الإيميل أو لوحة المعلومات.

القواعد:
- channel=email يرسل عبر SMTP (Gmail App Password يُقرأ من .env فقط، لا يُكتب بالكود ولا يرفع على Git).
- channel=dashboard يسجل التنبيه للعرض بالواجهة.
- يُستدعى فقط بعد موافقة المسؤول، لا بقرار النموذج.
- عند غياب بيانات SMTP أو فشل الإرسال، الحالة "queued" (لا يسقط المسار الكامل).
"""
import os
import smtplib
import ssl
from email.message import EmailMessage

from dotenv import load_dotenv

# القيم الحقيقية تُحفظ في .env (مُهمل من Git) وتُغيّر أي قيم فارغة وراثتها من القشرة
load_dotenv(override=True)

CHANNELS = ("email", "dashboard")

# التنبيهات المسجلة (إلحاق فقط، للعرض والتدقيق)
SENT_ALERTS = []

SMTP_HOST = os.getenv("SMTP_HOST", "smtp.gmail.com")
try:
    SMTP_PORT = int(os.getenv("SMTP_PORT", "465"))
except ValueError:
    SMTP_PORT = 465
SMTP_USER = os.getenv("SMTP_USER", "")
SMTP_PASS = os.getenv("SMTP_PASS", "")
ALERT_FROM = os.getenv("ALERT_FROM", SMTP_USER or "noreply@example.com")
ALERT_TO = os.getenv("ALERT_TO", "")


def _send_smtp(to: str, subject: str, body: str) -> bool:
    """يحاول إرسال الإيميل عبر SMTP. يرجع True عند النجاح، False عند الفشل (لا يرفع استثناء)."""
    if not SMTP_USER or not SMTP_PASS:
        return False
    msg = EmailMessage()
    msg["From"] = ALERT_FROM
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    context = ssl.create_default_context()
    try:
        with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, context=context, timeout=10) as server:
            server.login(SMTP_USER, SMTP_PASS)
            server.send_message(msg)
        return True
    except Exception:
        return False


def send_alert(to: str, subject: str, body: str, case_id: str, channel: str) -> dict:
    """إرسال تنبيه بالقناة المحددة.

    يعيد {"alert_id": ..., "status": "sent" | "queued"}.
    """
    if channel not in CHANNELS:
        raise ValueError("channel must be 'email' or 'dashboard'")

    # إن لم يُحدَّد مستلم، يُستخدم العنوان الاحتياطي ALERT_TO من متغيرات البيئة
    recipient = to or ALERT_TO
    alert_id = f"ALERT-{len(SENT_ALERTS) + 1:03d}"

    if channel == "email":
        ok = _send_smtp(recipient, subject, body)
        status = "sent" if ok else "queued"
    else:
        status = "queued"

    SENT_ALERTS.append({
        "alert_id": alert_id, "to": recipient, "subject": subject, "body": body,
        "case_id": case_id, "channel": channel, "status": status,
    })
    return {"alert_id": alert_id, "status": status}
