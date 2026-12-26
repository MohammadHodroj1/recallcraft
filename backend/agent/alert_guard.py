"""حراسة التنبيهات: الكود يحدد المستلم والموقع، وClaude يكتب النص فقط."""
import re

from backend.agent.site_contacts import find_site_contact
from backend.agent.url_safety import URL_PATTERN

ALERT_AGENT_FIELDS = ("site", "subject", "body")
EMAIL_PATTERN = re.compile(r"[\w.+-]+@[\w-]+\.\w")
ALERT_CHANNEL = "email"  # الكود يثبّت القناة: لوحة العرض وحدها لا تصل الفرع


def list_plan_destinations(case: dict) -> list:
    """مواقع وجهات الخطة الحالية مرتبة (هي المواقع التي تستحق تنبيهاً)."""
    return sorted({line["to"] for line in case["plan"] if line.get("to")})


def list_alerted_sites(case: dict) -> set:
    """المواقع التي أُرسل لها تنبيه في خطة هذه القضية الحالية."""
    return {alert.get("site") for alert in case["alerts"]}


def build_alert_arguments(case: dict, tool_input: dict) -> dict:
    """يتحقق من طلب التنبيه ويحول الموقع إلى عنوان. يرفع ValueError عند الرفض.

    يعيد {site, to, subject, body, channel}؛ case_id يفرضه الكود خارجاً.
    """
    for name in ALERT_AGENT_FIELDS:
        if name not in tool_input:
            raise ValueError(f"send_alert needs {name}")
    site = tool_input["site"]
    if site not in list_plan_destinations(case):
        raise ValueError(f"{site} is not a destination of the current plan")
    if site in list_alerted_sites(case):
        raise ValueError(f"an alert was already sent to {site} for this plan")
    text = f"{tool_input['subject']}\n{tool_input['body']}"
    if URL_PATTERN.search(text) or EMAIL_PATTERN.search(text):
        raise ValueError("the alert must not contain links or email addresses; the code adds the branch link itself")
    contact = find_site_contact(site)
    if contact is None:
        raise ValueError(f"no contact is registered for site {site}")
    return {"site": site, "to": contact, "subject": tool_input["subject"],
            "body": tool_input["body"], "channel": ALERT_CHANNEL}
