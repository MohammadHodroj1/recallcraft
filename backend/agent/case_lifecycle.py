"""دورة حياة القضية: إنشاؤها وتسجيل الأحداث والانتقال بين الحالات (يستخدمها الوكيل والإنسان)."""
import hashlib
import json
import os
import uuid
from datetime import datetime

from backend.agent import case_store
from backend.agent.audit_chain import append_chained_entry
from backend.agent.cost_tracker import build_empty_usage
from backend.agent.state_rules import TRANSITIONS
from backend.agent.tool_registry import call_tool

MAX_LOG_DETAILS = 300


def new_case(raw_text: str, case_id: str = None, as_of: str = None) -> dict:
    """ينشئ قضية جديدة بحالة matching ويحفظها. as_of تاريخ ISO للحساب (بلا قيمة: اليوم)."""
    case = {
        "case_id": case_id or f"CASE-{uuid.uuid4().hex[:6]}",
        "state": "matching", "raw_text": raw_text, "notice": None, "drug_identity": None, "fda_check": None, "link_check": None, "audit_chain": [], "lines": [], "impact": [],
        "plan": [], "plan_revision": 0, "previous_plan": None, "previous_plan_revision": None, "uncovered": [], "plan_review": None, "validation": [], "constraints": [], "snapshot_hash": None,
        "rows_fingerprint": None, "validated_hash": None, "approved_hash": None, "confirmed_rows": [], "received_sites": [], "receipt_issues": [],
        "accepted_qty": {}, "receipt_rounds": [], "compensation": None,
        "alerts": [], "alerts_history": [], "as_of": as_of, "explanations": {}, "summaries": {}, "phone_approval": None,
        "close_reason": None, "error": None, "usage": build_empty_usage(),
        "demo_mode": "recorded" if os.getenv("RECALLCRAFT_OFFLINE") == "1" else "live",
        "created_at": datetime.now().isoformat(timespec="seconds"),
    }
    case_store.save_case(case)
    return case


def stop_with_error(case: dict, message: str) -> None:
    """يوقف الخطوة بخطأ واضح دون تغيير الحالة، ويسجل ويحفظ."""
    case["error"] = message
    log_case_event(case, "agent", "error", message)
    case_store.save_case(case)


def read_inventory_hash(case: dict) -> str:
    """بصمة المخزون الحالية (الأداة تعيد {"hash"}؛ أي خلل يرفع استثناء للمستدعي)."""
    return call_tool("inventory_snapshot_hash", case_id=case["case_id"])["hash"]


# حالات تعتمد على row_ref (اسم الملف:رقم السطر) منذ عرض الصفوف على المسؤول
ROWS_IN_USE_STATES = ("awaiting_confirmation", "planning", "awaiting_plan_approval")
# ما يعنيه كل مرجع: لا الكميات (تغيرها يعيد التخطيط فقط عبر validated_hash وapproved_hash)
ROW_MEANING_FIELDS = ("row_ref", "site", "product", "strength", "form", "lot", "decision")


def fingerprint_rows(rows: list) -> str:
    """بصمة معنى الصفوف غير المستبعدة: أي مرجع صار يشير لدواء أو دفعة أخرى، أو صف جديد مطابق، يغيرها."""
    meaning = sorted([str(row.get(field) or "") for field in ROW_MEANING_FIELDS]
                     for row in rows if row.get("decision") != "excluded")
    return hashlib.sha256(json.dumps(meaning, ensure_ascii=False).encode("utf-8")).hexdigest()


def read_rows_fingerprint(case: dict) -> str:
    """نعيد المطابقة على المخزون الحالي بالبلاغ نفسه، ونحسب بصمة معنى الصفوف."""
    return fingerprint_rows(call_tool("find_matches", case_id=case["case_id"], notice=case["notice"]))


def return_to_matching_if_rows_moved(case: dict, actor: str) -> bool:
    """إن تغير معنى الصفوف منذ عرضها، فقد يشير row_ref لصف آخر: نمسح كل ما بني عليه ونعيد المطابقة.

    انتقال يفرضه الكود وحده، وليس في TRANSITIONS حتى لا يعرضه finish_step على Claude.
    قضية بلا rows_fingerprint (أنشئت قبل هذا الفحص) لا تُفحص هنا، وتبقى عليها فحوص الخطة.
    """
    saved = case.get("rows_fingerprint")
    if not saved or case["state"] not in ROWS_IN_USE_STATES:
        return False
    if read_rows_fingerprint(case) == saved:
        return False
    previous_state = case["state"]
    case.update({
        "state": "matching", "lines": [], "confirmed_rows": [], "rows_fingerprint": None,
        "impact": [], "plan": [], "previous_plan": None, "previous_plan_revision": None,
        "uncovered": [], "validation": [], "plan_review": None,
        "snapshot_hash": None, "validated_hash": None, "approved_hash": None,
        "explanations": {}, "phone_approval": None,
        "alerts_history": case.get("alerts_history", []) + case.get("alerts", []), "alerts": [],
    })
    case.pop("confirmed_identity", None)
    log_case_event(case, actor, "transition",
                   f"{previous_state} -> matching: inventory changed after rows were shown, "
                   "rows must be matched and confirmed again")
    case_store.save_case(case)
    return True


def log_case_event(case: dict, actor: str, action: str, details: str) -> None:
    """يسجل حدثاً في سجل التدقيق (الكود وحده يسجل، لا Claude)."""
    details = str(details)[:MAX_LOG_DETAILS]
    call_tool("log_event", case_id=case["case_id"], actor=actor, action=action, details=details)
    append_chained_entry(case, {"actor": actor, "action": action, "details": details})


def apply_transition(case: dict, next_state: str, actor: str, reason: str) -> None:
    """ينقل القضية لحالة جديدة ويسجل ويحفظ. الانتقال غير الموجود في TRANSITIONS يرفع ValueError."""
    previous_state = case["state"]
    if next_state not in TRANSITIONS[previous_state]:
        raise ValueError(f"transition {previous_state} -> {next_state} is not allowed")
    case["state"] = next_state
    if next_state == "planning":
        # نحفظ النسخة المعروضة قبل إعادة التخطيط، لتقارن الواجهة النسخة الجديدة بها
        if case.get("plan"):
            case["previous_plan"] = case["plan"]
            case["previous_plan_revision"] = case.get("plan_revision")
        # عمل التخطيط القديم لم يعد صالحاً: نطلب تحققاً وبصمة جديدين
        case["validation"] = []
        case["uncovered"] = []
        case["plan_review"] = None
        case["snapshot_hash"] = None
        case["validated_hash"] = None
        case["impact"] = []
        case["received_sites"] = []
        case["accepted_qty"] = {}
        case["receipt_issues"] = []  # النقص المبلّغ يخص الخطة القديمة؛ السجل يحتفظ به
        case["alerts_history"] = case.get("alerts_history", []) + case["alerts"]
        case["alerts"] = []
        case["phone_approval"] = None  # أزرار الهاتف القديمة تموت
    log_case_event(case, actor, "transition", f"{previous_state} -> {next_state}: {reason}")
    case_store.save_case(case)
