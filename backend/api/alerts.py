"""أداة العضو 3: send_alert (نسخة وهمية لا ترسل شيئاً)."""

CHANNELS = ("email", "dashboard")

# التنبيهات المسجلة في الذاكرة بدل الإرسال الفعلي
SENT_ALERTS = []


def send_alert(to: str, subject: str, body: str, case_id: str, channel: str) -> dict:
    """STUB: يُستبدل بالمنطق الحقيقي.

    الحقيقي: channel=email يرسل عبر SMTP، وchannel=dashboard يكتب تنبيهاً تعرضه الواجهة.
    ويُستدعى فقط بعد زر المسؤول، لا بقرار النموذج.
    هنا: نسجل التنبيه في قائمة ولا نرسل شيئاً.
    """
    if channel not in CHANNELS:
        raise ValueError("channel must be 'email' or 'dashboard'")
    alert_id = f"ALERT-{len(SENT_ALERTS) + 1:03d}"
    SENT_ALERTS.append({"alert_id": alert_id, "to": to, "subject": subject,
                        "body": body, "case_id": case_id, "channel": channel})
    return {"alert_id": alert_id, "status": "recorded_stub"}
