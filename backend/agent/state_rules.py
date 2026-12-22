"""قواعد الحالات الصافية: الانتقالات والأدوات المسموحة والحراس. لا I/O ولا Claude."""
from backend.agent.notice_parser import normalize_lot

# الانتقالات المسموحة بين الحالات (من README). الأسماء ثابتة بالإنجليزي
TRANSITIONS = {
    "matching": ["awaiting_confirmation", "needs_clarification"],
    "needs_clarification": ["matching"],
    "awaiting_confirmation": ["planning", "needs_clarification", "closed"],  # closed هنا = no_impact
    "planning": ["awaiting_plan_approval"],
    # planning عند رفض سطر، closed عند خطة فارغة (no_transfer)
    "awaiting_plan_approval": ["executing", "planning", "needs_clarification", "closed",
                               "awaiting_receipt"],  # awaiting_receipt: إلغاء خطة تعويض
    "executing": ["awaiting_receipt", "planning"],  # planning إن تغيرت بصمة المخزون
    # closed هنا = done أو done_with_shortage، وawaiting_plan_approval = خطة تعويض للنقص
    "awaiting_receipt": ["closed", "awaiting_plan_approval"],
    "closed": [],
}

# حالات يعمل فيها Claude، وحالات ينتظر فيها إنساناً
WORKING_STATES = ["matching", "planning", "executing"]
WAITING_STATES = ["needs_clarification", "awaiting_confirmation", "awaiting_plan_approval",
                  "awaiting_receipt"]

# الأدوات المسموحة لـ Claude في كل حالة (log_event لا يُعطى له أبداً)
ALLOWED_TOOLS_BY_STATE = {
    "matching": ["parse_notice", "find_matches", "lookup_drug_identity", "search_fda_recalls",
                 "check_notice_links"],
    "planning": ["compute_impact", "propose_plan", "validate_plan", "review_plan",
                 "inventory_snapshot_hash"],
    "executing": ["send_alert"],
}


def check_tool_allowed(state: str, tool_name: str) -> tuple:
    """يتحقق أن الأداة مسموحة في هذه الحالة. يعيد (ok, reason)."""
    if tool_name in ALLOWED_TOOLS_BY_STATE.get(state, []):
        return True, None
    return False, f"tool {tool_name} is not allowed in state {state}"


def list_foreign_matched_lots(case: dict) -> list:
    """دفعات أسطر matched غير الموجودة في دفعات البلاغ (حماية من مطابقة خاطئة)."""
    notice_lots = {normalize_lot(lot) for lot in case["notice"].get("lots") or []}
    return sorted({line.get("lot") for line in case["lines"] if line.get("decision") == "matched"
                   and normalize_lot(line.get("lot")) not in notice_lots})


def _check_matching_to_confirmation(case: dict, tools_called: set) -> str:
    """حارس: لا نطلب تأكيد الأسطر قبل تحليل البلاغ ومطابقته."""
    if case["notice"] is None:
        return "parse_notice has not been run"
    if case["notice"]["needs_clarification"]:
        return "the notice needs clarification, use needs_clarification instead"
    if "find_matches" not in tools_called:
        return "find_matches has not been run"
    foreign = list_foreign_matched_lots(case)
    if foreign:
        return (f"matched lines have lots that are not in the notice: {foreign}. "
                "Do not ask the admin to confirm them; report the problem in summary_ar")
    return None


def _check_matching_to_clarification(case: dict, tools_called: set) -> str:
    """حارس: نطلب التوضيح فقط إذا حلل الكود البلاغ فوجده ناقصاً."""
    if case["notice"] is None:
        return "parse_notice has not been run"
    if not case["notice"]["needs_clarification"]:
        return "the notice does not need clarification"
    return None


def _check_planning_to_approval(case: dict, tools_called: set) -> str:
    """حارس: لا نعرض الخطة قبل اقتراحها في هذه الجولة وفحصها ومعها بصمة المخزون.

    الخطة الفارغة مسموحة إن اقترحت وفحصت (فحص فارغ) وثبتت البصمة.
    """
    plan_ids = {line.get("line_id") for line in case["plan"]}
    validated_ids = {result["line_id"] for result in case["validation"]}
    if plan_ids != validated_ids:
        return "the current plan has not been validated, call validate_plan"
    if not all(result["valid"] for result in case["validation"]):
        return "some plan lines are invalid, fix the plan first"
    if not case.get("validated_hash"):
        return "validate_plan has not been run on the current plan"
    if not case["snapshot_hash"]:
        return "inventory_snapshot_hash has not been run"
    if case["snapshot_hash"] != case["validated_hash"]:
        return "the inventory changed since validate_plan, run inventory_snapshot_hash and validate_plan again"
    if "propose_plan" not in tools_called:
        return "propose_plan has not been run in this step, call propose_plan"
    return None


def _check_executing_to_receipt(case: dict, tools_called: set) -> str:
    """حارس: لا ننتظر الاستلام قبل تنبيه كل موقع من وجهات الخطة."""
    destinations = {line.get("to") for line in case["plan"]}
    alerted = {alert.get("site") for alert in case["alerts"]}
    if alerted != destinations:
        return f"alerts are missing for sites: {sorted(destinations - alerted)}"
    return None


# حارس اختياري لكل انتقال (بدون حارس = مسموح)
TRANSITION_GUARDS = {
    ("matching", "awaiting_confirmation"): _check_matching_to_confirmation,
    ("matching", "needs_clarification"): _check_matching_to_clarification,
    ("planning", "awaiting_plan_approval"): _check_planning_to_approval,
    ("executing", "awaiting_receipt"): _check_executing_to_receipt,
}


def check_transition_allowed(case: dict, next_state: str, tools_called: set = frozenset()) -> tuple:
    """يتحقق أن الانتقال مسموح وأن شروطه محققة. يعيد (ok, reason)."""
    state = case["state"]
    if next_state not in TRANSITIONS.get(state, []):
        return False, f"transition {state} -> {next_state} is not allowed"
    guard = TRANSITION_GUARDS.get((state, next_state))
    reason = guard(case, tools_called) if guard else None
    return reason is None, reason
