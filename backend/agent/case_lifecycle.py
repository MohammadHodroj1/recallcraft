"""دورة حياة القضية: إنشاؤها وتسجيل الأحداث والانتقال بين الحالات (يستخدمها الوكيل والإنسان)."""
import uuid
from datetime import datetime

from backend.agent import case_store
from backend.agent.state_rules import TRANSITIONS
from backend.agent.tool_registry import call_tool

MAX_LOG_DETAILS = 300


def new_case(raw_text: str, case_id: str = None, as_of: str = None) -> dict:
    """ينشئ قضية جديدة بحالة matching ويحفظها. as_of تاريخ ISO للحساب (بلا قيمة: اليوم)."""
    case = {
        "case_id": case_id or f"CASE-{uuid.uuid4().hex[:6]}",
        "state": "matching", "raw_text": raw_text, "notice": None, "lines": [], "impact": [],
        "plan": [], "uncovered": [], "validation": [], "constraints": [], "snapshot_hash": None,
        "validated_hash": None, "approved_hash": None, "confirmed_rows": [], "received_sites": [],
        "alerts": [], "alerts_history": [], "as_of": as_of,
        "close_reason": None, "error": None,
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


def log_case_event(case: dict, actor: str, action: str, details: str) -> None:
    """يسجل حدثاً في سجل التدقيق (الكود وحده يسجل، لا Claude)."""
    call_tool("log_event", case_id=case["case_id"], actor=actor, action=action,
              details=str(details)[:MAX_LOG_DETAILS])


def apply_transition(case: dict, next_state: str, actor: str, reason: str) -> None:
    """ينقل القضية لحالة جديدة ويسجل ويحفظ. الانتقال غير الموجود في TRANSITIONS يرفع ValueError."""
    previous_state = case["state"]
    if next_state not in TRANSITIONS[previous_state]:
        raise ValueError(f"transition {previous_state} -> {next_state} is not allowed")
    case["state"] = next_state
    if next_state == "planning":
        # عمل التخطيط القديم لم يعد صالحاً: نطلب تحققاً وبصمة جديدين
        case["validation"] = []
        case["uncovered"] = []
        case["snapshot_hash"] = None
        case["validated_hash"] = None
        case["impact"] = []
        case["received_sites"] = []
        case["alerts_history"] = case.get("alerts_history", []) + case["alerts"]
        case["alerts"] = []
    log_case_event(case, actor, "transition", f"{previous_state} -> {next_state}: {reason}")
    case_store.save_case(case)
