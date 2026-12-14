"""تطبيق FastAPI (العضو 3): نقاط القضايا والموافقات العاملة.
التشغيل من جذر المشروع:
    .venv/Scripts/python.exe -m uvicorn backend.api.main:app --reload
"""
from datetime import date, datetime
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from backend.agent.agent import call_tool
from backend.agent.notice_parser import normalize_lot
from backend.api.alerts import SENT_ALERTS, send_alert
from backend.shared_sample import load_sample_case

WEB_DIR = Path(__file__).resolve().parents[2] / "web"

app = FastAPI(title="RecallCraft")

# مخزن القضايا في الذاكرة (يُستبدل بقاعدة بيانات لاحقًا، في المرحلة التالية)
CASES: dict[str, dict] = {}


def _get_case(case_id: str) -> dict:
    if case_id not in CASES:
        sample = load_sample_case()
        if sample["case_id"] != case_id:
            raise HTTPException(status_code=404, detail="case not found")
        case = _fresh_case(sample, case_id)
        CASES[case_id] = case
    return CASES[case_id]


def _fresh_case(sample: dict, case_id: str) -> dict:
    """نسخة جديدة من الحالة المرجعية مع إعادة تعيين case_id والحقول القابلة للتغيير."""
    import copy

    case = copy.deepcopy(sample)
    case["case_id"] = case_id
    case.setdefault("alerts", [])
    case.setdefault("tasks", [])
    case.setdefault("audit", [])
    case.setdefault("constraints", [])
    return case


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _notice_values(case: dict) -> dict:
    """حقول البلاغ كقيم مسطحة كما تطلبها أدوات البيانات والتخطيط.

    حقول العينة بصيغة {value, quote}، وحقول البلاغ الجديد (parse_notice) قيم مباشرة.
    """
    fields = case["notice"]["fields"]
    values = {name: (value.get("value") if isinstance(value, dict) else value)
              for name, value in fields.items()}
    lots = values.get("lots") or []
    return {**values, "lots": lots, "lots_normalized": [normalize_lot(lot) for lot in lots]}


def _plan_inputs(case: dict) -> dict:
    """مدخلات propose_plan وvalidate_plan الإلزامية: البلاغ والدفعات المعلقة والقيود المنظمة."""
    return {
        "notice": _notice_values(case),
        "suspended": case.get("suspended", []),
        # أسباب الرفض النصية تبقى للعرض؛ الأداة تقبل القيود المنظمة فقط
        "constraints": [c for c in case.get("constraints", []) if isinstance(c, dict)],
        "today": date.today(),
    }


def _build_plan(case: dict, approval: str) -> list:
    """يقترح الخطة ويفحصها بالكود، ويعيد الأسطر مع نتيجة الفحص وحالة الموافقة."""
    inputs = _plan_inputs(case)
    proposal = call_tool("propose_plan", case_id=case["case_id"], **inputs)
    plan_lines = proposal["lines"]
    validated = call_tool("validate_plan", plan=plan_lines, **inputs)
    for line, v in zip(plan_lines, validated):
        line["valid"] = v["valid"]
        line["invalid_reason"] = v["invalid_reason"]
        line["approval"] = approval
        line["reject_reason"] = None
    case["uncovered"] = proposal["uncovered"]
    return plan_lines


def _log(case: dict, actor: str, action: str, details: str) -> None:
    """يسجل حدثًا في سجل التدقيق المركزي (via log_event) وفي سجل القضية للعرض."""
    call_tool(
        "log_event",
        case_id=case["case_id"],
        actor=actor,
        action=action,
        details=details,
    )
    case.setdefault("audit", []).append(
        {"time": _now(), "actor": actor, "action": action, "details": details}
    )


# ---------------------------------------------------------------------------
# قضايا
# ---------------------------------------------------------------------------


@app.get("/cases")
def list_cases():
    case = _get_case("CASE-001")
    fields = case["notice"]["fields"]
    return [
        {
            "case_id": case["case_id"],
            "product": fields["product"]["value"],
            "lot": ", ".join(fields["lots"]["value"]),
            "recall_class": fields["recall_class"]["value"],
            "state": case["state"],
        }
    ]


@app.get("/cases/{case_id}")
def get_case(case_id: str):
    return _get_case(case_id)


class CreateCaseBody(BaseModel):
    raw_text: str


@app.post("/cases", status_code=201)
def create_case(body: CreateCaseBody):
    """ينشئ قضية جديدة من نص البلاغ. الحالة تبدأ matching."""
    case_id = f"CASE-{len(CASES) + 1:03d}"
    notice = call_tool("parse_notice", case_id=case_id, raw_text=body.raw_text)
    case = _fresh_case(load_sample_case(), case_id)
    case["state"] = "matching"
    case["notice"]["raw_text"] = body.raw_text
    case["notice"]["fields"] = notice
    lines = call_tool("find_matches", case_id=case_id, notice=notice)
    case["lines"] = lines
    _log(case, "user", "case_created", "رُفع بلاغ سحب دواء جديد")
    _log(case, "agent", "parse_notice", "استُخرجت حقول البلاغ وتحقق الكود من اقتباساتها")
    _log(case, "agent", "find_matches", f"تمت مطابقة {len(lines)} سطرًا من المخزون")
    CASES[case_id] = case
    return case


# ---------------------------------------------------------------------------
# موافقة 1: تأكيد الأسطر وتعليق الدفعة
# ---------------------------------------------------------------------------


@app.post("/cases/{case_id}/confirm-lines")
def confirm_lines(case_id: str, confirmed_line_ids: Optional[list[str]] = None):
    """موافقة 1: تأكيد الأسطر المطابقة وتعليق الدفعة.

    awaiting_confirmation → awaiting_plan_approval.
    إن لم يُؤكَّد أي سطر → closed (close_reason=no_impact).
    """
    case = _get_case(case_id)
    if case["state"] != "awaiting_confirmation":
        raise HTTPException(
            status_code=400, detail=f"لا يمكن تأكيد الأسطر في حالة {case['state']}"
        )

    # المطابقة على المخزون الحالي: أسطر العينة المحفوظة قد تحمل مراجع قديمة
    notice = _notice_values(case)
    lines = call_tool("find_matches", case_id=case_id, notice=notice)
    case["lines"] = lines
    confirmed = [
        line
        for line in lines
        if line.get("decision") == "matched"
        and (
            confirmed_line_ids is None
            or line.get("row_ref") in confirmed_line_ids
            or line.get("line_id") in confirmed_line_ids
        )
    ]

    if not confirmed:
        case["state"] = "closed"
        case["close_reason"] = "no_impact"
        _log(case, "user", "confirm_lines", "لم يُؤكَّد أي سطر مطابق، أُغلقت القضية بدون أثر")
        return case

    # مرحلة التخطيط: حساب الأثر، اقتراح الخطة، التحقق، بصمة المخزون
    confirmed_rows = [line["row_ref"] for line in confirmed]
    # صفوف review لم يؤكدها المسؤول: قراره أنها غير متأثرة (compute_impact يشترط حسمها)
    rejected_rows = [line["row_ref"] for line in lines
                     if line.get("decision") == "review" and line["row_ref"] not in confirmed_rows]
    case["confirmed_rows"] = confirmed_rows
    case["suspended"] = [{"site": line["site"], "lot": line["lot"]} for line in confirmed]
    case["impact"] = call_tool("compute_impact", case_id=case_id, notice=notice,
                               confirmed_rows=confirmed_rows, rejected_rows=rejected_rows,
                               today=date.today())
    case["plan"] = {"lines": _build_plan(case, "pending")}

    case["snapshot_hash"] = call_tool("inventory_snapshot_hash", case_id=case_id)

    case["state"] = "awaiting_plan_approval"
    _log(case, "user", "confirm_lines", f"تم تأكيد {len(confirmed)} سطرًا وتعليق الدفعة")
    _log(case, "agent", "compute_impact", "تم حساب أيام التغطية لكل موقع بعد تعليق الدفعة")
    _log(case, "agent", "propose_plan", "تم اقتراح خطة إعادة توزيع حسبFEFO")
    _log(case, "agent", "validate_plan", "تم التحقق من صحة أسطر الخطة بالكود")
    _log(case, "agent", "inventory_snapshot_hash", "تم أخذ بصمة المخزون قبل الموافقة 2")
    return case


# ---------------------------------------------------------------------------
# موافقة 2: خطة إعادة التوزيع
# ---------------------------------------------------------------------------


@app.post("/cases/{case_id}/approve-plan")
def approve_plan(case_id: str, line_id: Optional[str] = None):
    """موافقة 2: اعتماد سطر واحد أو كل أسطر الخطة.

    - مع line_id: يعتمد السطر فقط ويبقى في awaiting_plan_approval.
    - بدون line_id: إن اعتمد كل الأسطر → executing ثم awaiting_receipt
      (إرسال التنبيهات وإنشاء مهام الاستلام).
    - من حالة planning (بعد رفض): يعيد الاقتراح بالقيود ثم ينفّذ.
    """
    case = _get_case(case_id)
    plan_lines = case.get("plan", {}).get("lines", [])
    if not plan_lines:
        raise HTTPException(status_code=400, detail="لا توجد خطة للمراجعة")

    if line_id:
        for line in plan_lines:
            if line.get("line_id") == line_id:
                line["approval"] = "approved"
                line["reject_reason"] = None
                _log(case, "user", "approve_plan_line", f"تم اعتماد السطر {line_id}")
                return case
        raise HTTPException(status_code=404, detail="السطر غير موجود")

    # اعتماد كل الأسطر والتنفيذ
    for line in plan_lines:
        line["approval"] = "approved"
        line["reject_reason"] = None

    if case["state"] == "planning":
        # إعادة التخطيط بعد رفض: اقترح خطة جديدة تراعي القيود
        plan_lines = _build_plan(case, "approved")
        case["plan"] = {"lines": plan_lines}

    # فحص بصمة المخزون قبل التنفيذ
    current_hash = call_tool("inventory_snapshot_hash", case_id=case_id)
    if case.get("snapshot_hash") and current_hash["hash"] != case["snapshot_hash"]["hash"]:
        case["state"] = "planning"
        _log(
            case,
            "agent",
            "execute_blocked",
            "تغيّرت بصمة المخزون منذ الموافقة 2، أُلغيت الموافقة وأُعيد التخطيط",
        )
        return case

    case["state"] = "executing"
    # إرسال التنبيهات (إيميل + لوحة معلومات) لكل وجهة في الخطة
    branches = {l.get("to") for l in plan_lines if l.get("to")}
    product = case["notice"]["fields"].get("product", {}).get("value", "")
    for branch in branches:
        to_addr = f"{branch.lower().replace(' ', '_')}@example.com"
        email_status = send_alert(
            to=to_addr,
            subject=f"تنبيه سحب وتوزيع - {case['case_id']}",
            body=(
                f"يرجى إيقاف صرف الدفعة المستدعاة وتوزيع الكميات المعتمدة "
                f"من {product} إلى فرع {branch}."
            ),
            case_id=case_id,
            channel="email",
        )
        dash_status = send_alert(
            to=to_addr,
            subject=f"تنبيه لوحة المعلومات - {case['case_id']}",
            body=f"مهمة توزيع معتمدة إلى فرع {branch}. راجع شاشة الاستلام.",
            case_id=case_id,
            channel="dashboard",
        )
        case.setdefault("alerts", []).append(
            {"to": to_addr, "subject": f"تنبيه سحب وتوزيع - {case['case_id']}",
             "channel": "email", "status": email_status["status"]}
        )
        case.setdefault("alerts", []).append(
            {"to": to_addr, "subject": f"تنبيه لوحة المعلومات - {case['case_id']}",
             "channel": "dashboard", "status": dash_status["status"]}
        )
    # إنشاء مهام الاستلام لكل فرع
    case["tasks"] = [
        {
            "task_id": f"T{i + 1}",
            "branch": b,
            "description": f"استلام الدفعة المعاد توزيعها إلى {b}",
            "status": "pending",
        }
        for i, b in enumerate(sorted(branches))
    ]
    case["state"] = "awaiting_receipt"
    _log(case, "agent", "execute", "تم تنفيذ الخطة وإرسال التنبيهات وإنشاء مهام الاستلام")
    _log(case, "agent", "send_alert", "أُرسلت تنبيهات الإيميل واللوحة للفروع المستلمة")
    return case


# ---------------------------------------------------------------------------
# رفض سطر
# ---------------------------------------------------------------------------


@app.post("/cases/{case_id}/reject-line")
def reject_line(case_id: str, line_id: str, reason: str):
    """رفض سطر من الخطة مع السبب. awaiting_plan_approval → planning."""
    case = _get_case(case_id)
    if case["state"] != "awaiting_plan_approval":
        raise HTTPException(
            status_code=400, detail=f"لا يمكن رفض سطر في حالة {case['state']}"
        )

    plan_lines = case.get("plan", {}).get("lines", [])
    for line in plan_lines:
        if line.get("line_id") == line_id:
            line["approval"] = "rejected"
            line["reject_reason"] = reason
            case.setdefault("constraints", []).append(reason)
            case["state"] = "planning"
            _log(case, "user", "reject_line", f"رُفض السطر {line_id}: {reason}")
            _log(case, "agent", "reject_line", "أُعيدت الخطة إلى التخطيط بقيد جديد")
            return case

    raise HTTPException(status_code=404, detail="السطر غير موجود")


# ---------------------------------------------------------------------------
# تأكيد استلام مهمة (شاشة الفرع)
# ---------------------------------------------------------------------------


class ConfirmTaskBody(BaseModel):
    pass


@app.post("/tasks/{task_id}/confirm")
def confirm_task(task_id: str):
    """تأكيد استلام مهمة من شاشة الفرع.

    awaiting_receipt → closed (close_reason=done) عند تأكيد كل المهام.
    """
    for case in CASES.values():
        for task in case.get("tasks", []):
            if task.get("task_id") == task_id:
                if case["state"] not in ("executing", "awaiting_receipt"):
                    raise HTTPException(
                        status_code=400,
                        detail=f"لا يمكن تأكيد المهمة في حالة {case['state']}",
                    )
                task["status"] = "confirmed"
                _log(case, "user", "confirm_task", f"تم تأكيد استلام المهمة {task_id}")
                if all(t.get("status") == "confirmed" for t in case["tasks"]):
                    case["state"] = "closed"
                    case["close_reason"] = "done"
                    _log(
                        case,
                        "user",
                        "close_case",
                        "تأكيد كل الفروع للاستلام، أُغلقت الخدمة",
                    )
                return case

    raise HTTPException(status_code=404, detail="المهمة غير موجودة")


# ---------------------------------------------------------------------------
# تنبيهات معروضة للواجهة (لل.panel الخاص بالتسليم)
# ---------------------------------------------------------------------------


@app.get("/alerts")
def list_alerts():
    """إرجاع كل التنبيهات المسجلة (للواجهة/التدقيق)."""
    return list(SENT_ALERTS)


# الواجهة الثابتة تُركّب أخيرًا حتى لا تغطي مسارات API
app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
