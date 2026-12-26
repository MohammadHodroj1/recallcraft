"""بروتوكول الموافقة من الهاتف: الكود وحده يقرر (nonce سري، ربط بالحالة والبصمة، استعمال واحد)."""
import secrets
from datetime import datetime

from backend.agent import case_store
from backend.agent.case_lifecycle import log_case_event
from backend.agent.external_http import ExternalToolError
from backend.agent.human_actions import approve_plan
from backend.agent.phone_notifier import (
    publish_notification,
    read_ntfy_settings,
    read_replies,
)
from backend.agent.stock_overlap import find_stock_overlap

MAX_MESSAGE_BYTES = 3500  # حد ntfy نحو 4096 بايت
NOTIFICATION_TITLE = "RecallCraft: plan approval"


def cut_to_bytes(text: str, max_bytes: int) -> str:
    """يقص النص على حد البايتات UTF-8 دون كسر حرف."""
    return text.encode("utf-8")[:max_bytes].decode("utf-8", errors="ignore")


def build_plan_message(case: dict, all_cases: list = ()) -> str:
    """نص عربي قصير للهاتف: القضية والمستحضر وأسطر الخطة والشروح (بلا بيانات شخصية)."""
    notice = case.get("notice") or {}
    lots = "، ".join(notice.get("lots") or [])
    lines = [f"القضية {case['case_id']}: خطة تنتظر موافقتك",
             f"المستحضر: {notice.get('product')} {notice.get('strength')}، الدفعات: {lots}"]
    for line in case.get("plan", []):
        lines.append(f"{line['from']} -> {line['to']} دفعة {line['lot']} كمية {line['qty']}")
    for item in case.get("uncovered", []):
        lines.append(f"غير مغطى: {item['site']} ينقصه {item['missing_qty']}")
    for item in find_stock_overlap(case, all_cases):
        lines.append(f"تنبيه: القضية {item['case_id']} تنقل {item['qty']} من الدفعة {item['lot']} من {item['site']} أيضاً")
    plan_explanations = (case.get("explanations") or {}).get("plan") or {}
    lines.extend(plan_explanations.get("lines", {}).values())
    lines.extend(plan_explanations.get("uncovered", []))
    return cut_to_bytes("\n".join(lines), MAX_MESSAGE_BYTES)


def request_phone_approval(case: dict) -> bool:
    """يرسل طلب الموافقة للهاتف. بلا موضوع أو عند الفشل يسجل ويعيد False ولا يرفع استثناء."""
    if not read_ntfy_settings()["topic"]:
        log_case_event(case, "agent", "phone_skipped", "ntfy topic not configured")
        return False
    nonce = secrets.token_hex(8)
    case["phone_approval"] = {"nonce": nonce, "state": case["state"],
                              "plan_hash": case.get("validated_hash"),
                              "sent_at": datetime.now().isoformat(timespec="seconds"), "used": False}
    buttons = [("Approve", f"approve:{case['case_id']}:{nonce}"),
               ("Reject", f"reject:{case['case_id']}:{nonce}")]
    try:
        publish_notification(NOTIFICATION_TITLE, build_plan_message(case, case_store.list_cases()), buttons)
    except ExternalToolError as error:
        case["phone_approval"] = None
        log_case_event(case, "agent", "phone_error", str(error))
        case_store.save_case(case)
        return False
    log_case_event(case, "agent", "phone_approval_sent", "notification sent to phone")
    case_store.save_case(case)
    return True


def find_phone_decision(case: dict, replies: list):
    """"approve" أو "reject" أو None: رد مطابق تماماً للطلب المعلق الحالي فقط."""
    pending = case.get("phone_approval")
    if not pending or pending.get("used"):
        return None
    if case["state"] != pending["state"] or case.get("validated_hash") != pending["plan_hash"]:
        return None
    for decision in ("approve", "reject"):
        if f"{decision}:{case['case_id']}:{pending['nonce']}" in replies:
            return decision
    return None


def check_phone_approval(case: dict):
    """يقرأ الردود ويطبق القرار: approve يمر عبر approve_plan، وreject يسجل فقط. يعيد القرار أو None."""
    try:
        replies = read_replies()
    except ExternalToolError as error:
        log_case_event(case, "agent", "phone_error", str(error))
        return None
    decision = find_phone_decision(case, replies)
    if decision is None:
        return None
    case["phone_approval"]["used"] = True  # يُحفظ مع القرار نفسه: انقطاع بينهما لا يستهلك الرد بلا أثر
    if decision == "approve":
        approve_plan(case)
        log_case_event(case, "user", "phone_approved", "plan approved from phone")
    else:
        log_case_event(case, "user", "phone_rejected", "rejected from phone, review in dashboard")
        case_store.save_case(case)
    return decision
