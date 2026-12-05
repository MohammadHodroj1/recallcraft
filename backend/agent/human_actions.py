"""قرارات الإنسان: كل دالة تنفذ في حالة انتظار واحدة، وتسجل بـ actor user وتحفظ."""
from backend.agent import case_store
from backend.agent.case_lifecycle import (apply_transition, log_case_event, read_inventory_hash,
                                          stop_with_error)
from backend.agent.plan_builder import CONSTRAINT_TYPES, MAX_QTY


def require_state(case: dict, expected_state: str) -> None:
    """يمنع الإجراء إن لم تكن القضية في الحالة المتوقعة."""
    if case["state"] != expected_state:
        raise ValueError(f"action needs state {expected_state}, case is in {case['state']}")


def clarify(case: dict, extra_text: str) -> dict:
    """المسؤول يضيف توضيحاً للبلاغ فنعيد المطابقة من جديد."""
    require_state(case, "needs_clarification")
    if not isinstance(extra_text, str) or not extra_text.strip():
        raise ValueError("extra_text must be a non-empty string")
    case["raw_text"] += "\n\n" + extra_text
    case["notice"] = None
    apply_transition(case, "matching", "user", "clarification added to the notice")
    return case


def confirm_lines(case: dict, row_refs: list) -> dict:
    """الموافقة 1: أسطر مؤكدة تفتح التخطيط، وبلا أسطر تُغلق القضية no_impact."""
    require_state(case, "awaiting_confirmation")
    known_refs = {line.get("row_ref") for line in case["lines"]}
    unknown_refs = [ref for ref in row_refs if ref not in known_refs]
    if unknown_refs:
        raise ValueError(f"unknown row_ref: {unknown_refs}")
    if not row_refs:
        case["close_reason"] = "no_impact"
        apply_transition(case, "closed", "user", "no affected rows confirmed")
        return case
    case["confirmed_rows"] = list(row_refs)
    apply_transition(case, "planning", "user", f"confirmed rows: {row_refs}")
    return case


def approve_plan(case: dict) -> dict:
    """الموافقة 2: خطة فارغة تُغلق no_transfer، وإلا نربط الموافقة ببصمة المخزون المفحوصة."""
    require_state(case, "awaiting_plan_approval")
    if not case["plan"]:
        case["close_reason"] = "no_transfer"
        apply_transition(case, "closed", "user", "empty plan approved, nothing to transfer")
        return case
    try:
        current_hash = read_inventory_hash(case)
    except Exception as error:
        stop_with_error(case, f"inventory hash check failed: {error}")
        return case
    if current_hash != case.get("validated_hash"):
        apply_transition(case, "planning", "user",
                         "inventory changed since the plan was validated, plan must be rebuilt")
        return case
    case["approved_hash"] = current_hash
    apply_transition(case, "executing", "user", "plan approved")
    return case


def validate_constraint(constraint: dict) -> None:
    """يتحقق من شكل القيد: النوع معروف والقيمة مناسبة له (وإلا ValueError)."""
    kind = constraint.get("type")
    value = constraint.get("value")
    if kind not in CONSTRAINT_TYPES:
        raise ValueError(f"unknown constraint type: {kind}")
    if kind == MAX_QTY and (isinstance(value, bool) or not isinstance(value, int) or value <= 0):
        raise ValueError("max_qty value must be a positive integer")
    if kind != MAX_QTY and not (isinstance(value, str) and value.strip()):
        raise ValueError(f"{kind} value must be a non-empty string")
    if not isinstance(constraint.get("note", ""), str):
        raise ValueError("constraint note must be a string")


def reject_line(case: dict, line_id: str, constraint: dict) -> dict:
    """رفض سطر من الخطة: قيده المنظم يُضاف ونعود للتخطيط."""
    require_state(case, "awaiting_plan_approval")
    if line_id not in {line.get("line_id") for line in case["plan"]}:
        raise ValueError(f"unknown plan line: {line_id}")
    validate_constraint(constraint)
    case["constraints"].append(constraint)
    apply_transition(case, "planning", "user", f"line {line_id} rejected: {constraint}")
    return case


def confirm_receipt(case: dict, site: str) -> dict:
    """تأكيد استلام فرع. عند استلام كل الوجهات تُغلق القضية done."""
    require_state(case, "awaiting_receipt")
    destinations = {line["to"] for line in case["plan"]}
    if site not in destinations:
        raise ValueError(f"{site} is not a destination of the plan")
    if site not in case["received_sites"]:
        case["received_sites"].append(site)
    if destinations <= set(case["received_sites"]):
        case["close_reason"] = "done"
        apply_transition(case, "closed", "user", "all destinations confirmed receipt")
        return case
    log_case_event(case, "user", "receipt_confirmed", site)
    case_store.save_case(case)
    return case
