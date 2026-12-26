"""إرسال تنبيه الفرع: الكود يملك الأرقام والقناة والرابط، وClaude يكتب الصياغة فقط."""
import json
import os
from urllib.parse import urlencode

from backend.agent import branch_links, case_store
from backend.agent.case_lifecycle import log_case_event
from backend.agent.tool_registry import call_tool
from backend.agent.verify_numbers import extract_numbers, list_allowed_numbers

MAX_PHARMACIST_EMAILS = 10  # لكل قضية: رابط فرع مسرّب لا يُغرق بريد الصيدلي
ISSUE_AR = {"short": "وصل عدد أقل", "wrong_lot": "دفعة أو صلاحية غير المطلوبة", "damaged": "علب تالفة"}
MAX_SEND_ATTEMPTS = 5  # يمنع إغراق صندوق الفرع من زر إعادة الإرسال
FACTS_TITLE = "تفاصيل الخطة المعتمدة (كتبها النظام من الخطة، وهي المرجع عند أي اختلاف):"
NOTICE_KEYS = ("product", "strength", "form", "manufacturer", "lots", "lots_normalized", "expiry",
               "recall_class", "reason", "quotes")


def site_name_ar(site) -> str:
    """اسم الموقع كما يظهر في الواجهة."""
    return "المستودع" if site == "Warehouse" else str(site).replace("Branch ", "الفرع ")


def build_alert_facts(case: dict, site: str) -> str:
    """الكميات والدفعات الموجهة لهذا الفرع، منسوخة من الخطة المعتمدة حرفياً."""
    lines = [line for line in case["plan"] if line.get("to") == site]
    rows = [f"- من {site_name_ar(line.get('from'))}: {line.get('qty')} علبة، الدفعة البديلة {line.get('lot')}، "
            f"الصلاحية {line.get('expiry')}" for line in lines]
    recalled = "، ".join((case.get("notice") or {}).get("lots") or [])
    total = sum(line.get("qty") or 0 for line in lines)
    return "\n".join([FACTS_TITLE, f"الوجهة: {site_name_ar(site)}", *rows, f"المجموع: {total} علبة",
                      *([f"الدفعة المسحوبة (لا تُصرف): {recalled}"] if recalled else [])])


def find_foreign_numbers(case: dict, site: str, text: str) -> list:
    """أرقام في النص لا تخص هذا الفرع: كمية فرع آخر أو دفعة مخترعة تُرفض قبل الإرسال."""
    notice = case.get("notice") or {}
    known = {"case_id": case.get("case_id"), "site": site,
             "notice": {key: notice.get(key) for key in NOTICE_KEYS},
             "identity": case.get("confirmed_identity"),
             "plan": [line for line in case["plan"] if line.get("to") == site],
             "total": sum(line.get("qty") or 0 for line in case["plan"] if line.get("to") == site),
             "held": [{key: line.get(key) for key in ("row_ref", "lot", "qty", "expiry")}
                      for line in case.get("lines") or []
                      if line.get("site") == site and line.get("row_ref") in (case.get("confirmed_rows") or [])]}
    allowed = list_allowed_numbers(json.dumps(known, ensure_ascii=False, default=str))
    return list(dict.fromkeys(number for number in extract_numbers(text) if number not in allowed))


def add_branch_link(case: dict, arguments: dict) -> str:
    """الكود يضيف رابط الفرع الموقّع لنص الإيميل وقت الإرسال فقط، فلا يُحفظ في القضية ولا يكتبه Claude."""
    body = arguments["body"]
    base = branch_links.public_base()
    if not base or arguments.get("channel") != "email":
        return body
    url = branch_links.branch_url(case["case_id"], arguments["site"], case.get("plan_revision"), base=base)
    return f"{body}\n\nرابط تأكيد الاستلام لهذا الفرع (صالح 72 ساعة):\n{url}"


def deliver(case: dict, alert: dict) -> dict:
    """يرسل تنبيهاً جاهزاً عبر أداة send_alert ويعيد نتيجتها."""
    return call_tool("send_alert", case_id=case["case_id"], to=alert["to"], subject=alert["subject"],
                     body=add_branch_link(case, alert), channel=alert["channel"])


def resend_alert(case: dict, site: str) -> dict:
    """الصيدلي يعيد إرسال تنبيه لم يخرج. المُرسَل لا يُعاد، والمحاولات محدودة."""
    if case["state"] != "awaiting_receipt":
        raise ValueError(f"action needs state awaiting_receipt, case is in {case['state']}")
    alert = next((item for item in case["alerts"] if item.get("site") == site), None)
    if alert is None:
        raise ValueError(f"no alert for {site}")
    if alert.get("status") == "sent":
        raise ValueError(f"the alert to {site} was already sent")
    attempts = alert.get("attempts", 1)
    if attempts >= MAX_SEND_ATTEMPTS:
        raise ValueError(f"resend limit reached for {site}")
    # نسجل المحاولة قبل الإرسال: انقطاع بعد خروج الإيميل يُحسب من الحد ويظهر «غير مؤكد»
    alert.update(attempts=attempts + 1, error="unconfirmed")
    case_store.save_case(case)
    result = deliver(case, alert)
    alert.pop("error", None)
    alert.update(result)
    log_case_event(case, "user", "alert_resent", f"{site}: {result['status']} {result.get('error', '')}".strip())
    case_store.save_case(case)
    return case


def pharmacist_email() -> str:
    """بريد الصيدلي من الإعدادات. فارغ = الميزة مطفأة."""
    return os.getenv("RECALLCRAFT_PHARMACIST_EMAIL", "").strip()


def build_issue_email(case: dict, issue: dict) -> tuple:
    """نص ثابت من بيانات القضية، بلا Claude. ملاحظة الفرع نص حر، فنعرضها كاقتباس."""
    site = site_name_ar(issue["site"])
    rows = [f"القضية: {case['case_id']}", f"الفرع: {site}",
            f"المشكلة: {ISSUE_AR.get(issue.get('kind'), ISSUE_AR['short'])}",
            f"وصل {issue['received_qty']} علبة من {issue['expected_qty']}"]
    if issue.get("note"):
        rows.append(f"ملاحظة الفرع: «{issue['note']}»")
    rows.append("القضية بقيت مفتوحة وتنتظر قرارك: اعتمد عدد العلب السليمة ثم اختر التعويض أو الإغلاق مع نقص.")
    base = branch_links.public_base().rstrip("/")
    if base:
        rows.append(f"{base}/live.html?{urlencode({'case': case['case_id']})}")
    return f"RecallCraft: مشكلة استلام في {site} ({case['case_id']})", "\n".join(rows)


def notify_pharmacist(case: dict, issue: dict):
    """يرسل المشكلة للصيدلي. None إن لم يُضبط بريد أو بلغت القضية الحد، وإلا نتيجة الإرسال."""
    to = pharmacist_email()
    if not to or len(case.get("receipt_issues") or []) > MAX_PHARMACIST_EMAILS:
        return None
    subject, body = build_issue_email(case, issue)
    return call_tool("send_alert", case_id=case["case_id"], to=to, subject=subject, body=body, channel="email")
