"""قرارات الإنسان: كل دالة تنفذ في حالة انتظار واحدة، وتسجل بـ actor user وتحفظ."""
import re
from datetime import datetime

from backend.agent import case_store, shortfall
from backend.agent.case_lifecycle import (
    apply_transition,
    log_case_event,
    read_inventory_hash,
    return_to_matching_if_rows_moved,
    stop_with_error,
)
from backend.agent.plan_builder import CONSTRAINT_TYPES, MAX_QTY, is_same_product

IDENTITY_FIELDS = ("product", "strength", "form")


def _rows_moved(case: dict) -> bool:
    """قبل أي موافقة: هل تغير المخزون منذ عرض الصفوف؟ نعم = عادت القضية للمطابقة. فشل الفحص يوقف بخطأ."""
    try:
        return return_to_matching_if_rows_moved(case, "user")
    except Exception as error:
        stop_with_error(case, f"inventory hash check failed: {error}")
        return True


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
    case.setdefault("clarifications", []).append(extra_text)  # التوضيح يحسم فحوص البلاغ التي يذكر موضوعها
    case["notice"] = None
    case["lines"] = []
    case.pop("confirmed_identity", None)
    apply_transition(case, "matching", "user", "clarification added to the notice")
    return case


def _request_identity(case: dict) -> dict:
    case["confirmed_rows"] = []
    case.pop("confirmed_identity", None)
    message = "لم تتحدد هوية واحدة من الصفوف المختارة. وضّح اسم المستحضر وتركيزه وشكله الصيدلاني."
    case.setdefault("summaries", {})["matching"] = message
    apply_transition(case, "needs_clarification", "user", message)
    return case


def confirm_lines(case: dict, row_refs: list) -> dict:
    """الموافقة 1: أسطر مؤكدة تفتح التخطيط، وبلا أسطر تُغلق القضية no_impact."""
    require_state(case, "awaiting_confirmation")
    if _rows_moved(case):
        return case
    row_refs = list(dict.fromkeys(row_refs))  # نقرة مكررة على الصف نفسه قرار واحد
    by_ref = {line["row_ref"]: line for line in case["lines"] if line.get("row_ref")}
    unknown_refs = [ref for ref in row_refs if ref not in by_ref]
    if unknown_refs:
        raise ValueError(f"unknown row_ref: {unknown_refs}")
    if not row_refs:
        case["close_reason"] = "no_impact"
        apply_transition(case, "closed", "user", "no affected rows confirmed")
        return case
    selected = [by_ref[ref] for ref in row_refs]
    if any(row.get("decision") == "excluded" for row in selected):
        raise ValueError("excluded rows cannot be confirmed")
    identities = [{key: (row.get(key) or "").strip() for key in IDENTITY_FIELDS} for row in selected]
    identity = identities[0]
    # «500 mg / Capsules» و«0.5 g / caps» مستحضر واحد بكتابتين: نفس قاعدة المطابقة، لا مقارنة نص بنص
    if any(other != identity and not is_same_product(other, identity) for other in identities):
        return _request_identity(case)
    if all(identity.values()):
        case["confirmed_identity"] = identity
    elif case.get("notice") is not None:
        return _request_identity(case)
    case["confirmed_rows"] = row_refs
    apply_transition(case, "planning", "user", f"confirmed rows: {row_refs}")
    return case


def approve_plan(case: dict) -> dict:
    """الموافقة 2: خطة فارغة تُغلق no_transfer، وإلا نربط الموافقة ببصمة المخزون المفحوصة."""
    require_state(case, "awaiting_plan_approval")
    if case.get("compensation"):
        return shortfall.approve_compensation(case)
    if _rows_moved(case):
        return case
    try:
        current_hash = read_inventory_hash(case)
    except Exception as error:
        stop_with_error(case, f"inventory hash check failed: {error}")
        return case
    # الخطة الفارغة أيضاً قرار مبني على مخزون: قد تكون وصلت كمية تكفي للنقل بعد عرضها
    if current_hash != case.get("validated_hash") and (case["plan"] or case.get("validated_hash")):
        apply_transition(case, "planning", "user",
                         "inventory changed since the plan was validated, plan must be rebuilt")
        return case
    if not case["plan"]:
        identity = case.get("confirmed_identity") if case.get("confirmed_rows") else case.get("notice")
        if not identity or not all(identity.get(key) for key in IDENTITY_FIELDS):
            return _request_identity(case)
        case["close_reason"] = "no_transfer"
        apply_transition(case, "closed", "user", "empty plan approved, nothing to transfer")
        return case
    case["approved_hash"] = current_hash
    apply_transition(case, "executing", "user", "plan approved")
    return case


MAX_CONSTRAINT_TEXT = 300


def validate_constraint(constraint: dict) -> None:
    """يتحقق من شكل القيد: النوع معروف والقيمة مناسبة له (وإلا ValueError)."""
    unknown = set(constraint) - {"type", "value", "note"}
    if unknown:
        raise ValueError(f"unknown constraint fields: {sorted(unknown)}")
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
    if any(len(str(text)) > MAX_CONSTRAINT_TEXT for text in constraint.values()):
        raise ValueError(f"constraint text is longer than {MAX_CONSTRAINT_TEXT} characters")


def reject_line(case: dict, line_id: str, constraint: dict) -> dict:
    """رفض سطر من الخطة: قيده المنظم يُضاف ونعود للتخطيط."""
    require_state(case, "awaiting_plan_approval")
    if line_id not in {line.get("line_id") for line in case["plan"]}:
        raise ValueError(f"unknown plan line: {line_id}")
    validate_constraint(constraint)
    if case.get("compensation"):
        shortfall.rebuild_compensation(case, [*case["constraints"], constraint])
        return case
    case["constraints"].append(constraint)
    apply_transition(case, "planning", "user", f"line {line_id} rejected: {constraint}")
    return case


def remove_constraint(case: dict, index: int) -> dict:
    """الصيدلي يتراجع عن قيد سابق (مثلاً سقف صغير): يُحذف ونعيد التخطيط بالقيود الباقية."""
    if case["state"] != "awaiting_receipt":
        require_state(case, "awaiting_plan_approval")
    constraints = case.get("constraints") or []
    if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < len(constraints):
        raise ValueError(f"unknown constraint index: {index}")
    if case["state"] == "awaiting_receipt":  # فقط مع نقص مفتوح
        shortfall.drop_constraint(case, index)
        return case
    if case.get("compensation"):
        shortfall.rebuild_compensation(case, constraints[:index] + constraints[index + 1:])
        return case
    removed = constraints.pop(index)
    apply_transition(case, "planning", "user", f"constraint removed: {removed}")
    return case


MAX_ISSUE_NOTE = 300
MAX_ISSUES_PER_SITE = 5  # يمنع إغراق القضية والسجل من رابط فرع واحد
# short: عدد أقل. wrong_lot: دفعة أو صلاحية غير المكتوبة (قد يكون العدد كاملاً). damaged: علب تالفة.
ISSUE_KINDS = ("short", "wrong_lot", "damaged")


def report_receipt_issue(case: dict, site: str, received_qty: int, note: str = "", kind: str = "short") -> dict:
    """الفرع يسجّل مشكلة بالشحنة. لا تُحسب استلاماً، ولا تغيّر الحالة: الصيدلي يقرر ما بعدها."""
    if kind not in ISSUE_KINDS:
        raise ValueError(f"kind must be one of {', '.join(ISSUE_KINDS)}")
    require_state(case, "awaiting_receipt")
    expected = sum(line["qty"] for line in case["plan"] if line["to"] == site)
    if not expected:
        raise ValueError(f"{site} is not a destination of the plan")
    if site in case["received_sites"]:
        raise ValueError(f"{site} already confirmed full receipt")
    if sum(issue.get("site") == site for issue in case.get("receipt_issues") or []) >= MAX_ISSUES_PER_SITE:
        raise ValueError(f"{site} already reported {MAX_ISSUES_PER_SITE} issues; call the pharmacist")
    top = expected - 1 if kind == "short" else expected  # الدفعة الخطأ أو التالف قد يصل بعدد كامل
    if not isinstance(received_qty, int) or isinstance(received_qty, bool) or not 0 <= received_qty <= top:
        raise ValueError(f"received_qty must be a whole number from 0 to {top}")
    note = " ".join(str(note or "").split())[:MAX_ISSUE_NOTE]
    note = re.sub(r"\b\d{6,12}\.[0-9a-f]{32}\b", "[رمز محذوف]", note)  # لا يُعرض رمز رابط في القضية
    issue = {"site": site, "kind": kind, "expected_qty": expected, "received_qty": received_qty, "note": note,
             "at": datetime.now().isoformat(timespec="seconds")}
    case.setdefault("receipt_issues", []).append(issue)
    log_case_event(case, "user", "receipt_issue", f"{site}: {kind} {received_qty}/{expected}")
    case_store.save_case(case)
    return case


def confirm_receipt(case: dict, site: str) -> dict:
    """تأكيد استلام فرع. عند استلام كل الوجهات بلا نقص مفتوح تُغلق القضية done."""
    require_state(case, "awaiting_receipt")
    destinations = {line["to"] for line in case["plan"]}
    if site not in destinations:
        raise ValueError(f"{site} is not a destination of the plan")
    if site not in case["received_sites"]:
        case["received_sites"].append(site)
    if destinations <= set(case["received_sites"]) and not shortfall.list_shortfalls(case):
        case["close_reason"] = "done"
        apply_transition(case, "closed", "user", "all destinations confirmed receipt")
        return case
    log_case_event(case, "user", "receipt_confirmed", site)
    case_store.save_case(case)
    return case
