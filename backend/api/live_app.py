"""طبقة HTTP رفيعة فوق الوكيل الحقيقي (العضو 1).

مصدر واحد للحالة: case_store + دوال الوكيل. لا منطق قرار هنا، فقط:
تحميل القضية، تنفيذ قرار الإنسان، ثم استئناف الوكيل في الخلفية.
التشغيل من جذر المشروع:
    .venv/Scripts/python.exe -m uvicorn backend.api.live_app:app
ثم افتح http://127.0.0.1:8000/live.html
"""
import copy
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, StrictInt

from backend.agent import branch_links, case_store, human_actions
from backend.agent.cost_tracker import BudgetExceeded, check_budget
from backend.agent.agent_loop import run_until_wait
from backend.agent.audit_chain import verify_audit_chain
from backend.agent.case_export import export_case
from backend.agent.case_lifecycle import log_case_event, new_case, stop_with_error
from backend.agent.state_rules import WORKING_STATES
from backend.agent.plan_builder import TARGET_DAYS
from backend.data.tools import SAFETY_DAYS

WEB_DIR = Path(__file__).resolve().parents[2] / "web"

app = FastAPI(title="RecallCraft live")

# قفل لكل قضية: قرار الإنسان وعمل الوكيل لا يتداخلان على نفس الملف
_locks: dict = {}
_locks_guard = threading.Lock()
_busy: set = set()  # القضايا التي يعمل عليها الوكيل الآن
_executor = ThreadPoolExecutor(max_workers=2)
MAX_NOTICE_CHARS = 20000  # يحمي الرصيد من لصق ملف كامل بالخطأ؛ أطول بلاغ تجريبي أقل من 3000 حرف
CLIENT = None  # عميل Claude؛ None = الحقيقي (الاختبارات تضع عميلاً وهمياً)


def _lock(case_id: str) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault(case_id, threading.Lock())


def _load(case_id: str) -> dict:
    try:
        return case_store.load_case(case_id)
    except (FileNotFoundError, ValueError):
        raise HTTPException(status_code=404, detail="case not found")


# حدود التغطية من نفس ثوابت الكود، حتى لا تكتبها الواجهة بيدها
COVERAGE_POLICY = {"safety_days": SAFETY_DAYS, "target_days": TARGET_DAYS}


def _view(case: dict) -> dict:
    view = {**case, "busy": case["case_id"] in _busy, "coverage_policy": COVERAGE_POLICY}
    if isinstance(case.get("phone_approval"), dict):  # الـ nonce سرّ موافقة الهاتف، لا يُعرض
        view["phone_approval"] = {k: v for k, v in case["phone_approval"].items() if k != "nonce"}
    return view


def _accepted(case_id: str) -> dict:
    return {"case_id": case_id, "busy": case_id in _busy}


def _resume(case_id: str) -> None:
    """يشغل الوكيل حتى حالة انتظار أو إغلاق أو خطأ، ثم يحفظ."""
    try:
        with _lock(case_id):
            case = case_store.load_case(case_id)
            try:
                run_until_wait(case, CLIENT)
            except Exception as error:  # أي خلل غير متوقع يظهر للمستخدم بدل أن يضيع
                stop_with_error(case, f"agent run failed: {error}")
            case_store.save_case(case)
    finally:
        _busy.discard(case_id)


def _start(case_id: str) -> None:
    _busy.add(case_id)
    _executor.submit(_resume, case_id)


def _act(case_id: str, action) -> dict:
    """ينفذ قرار إنسان تحت القفل؛ الحالة الخاطئة أو المدخل المرفوض = 409."""
    if case_id in _busy:
        raise HTTPException(status_code=409, detail="agent is still working on this case")
    with _lock(case_id):
        case = _load(case_id)
        try:
            action(case)
        except ValueError as error:
            raise HTTPException(status_code=409, detail=str(error))
        case_store.save_case(case)
    _start(case_id)
    return _accepted(case_id)


# ---------------------------------------------------------------------------
# قراءة
# ---------------------------------------------------------------------------


@app.get("/api/cases")
def list_cases():
    return [
        {"case_id": c["case_id"], "state": c["state"], "created_at": c.get("created_at"),
         "close_reason": c.get("close_reason"), "busy": c["case_id"] in _busy}
        for c in case_store.list_cases()
    ]


@app.get("/api/cases/{case_id}")
def get_case(case_id: str):
    # بلا قفل: الوكيل يمسك القفل طوال تشغيله، والحفظ ذري فنقرأ آخر نسخة مكتملة
    return _view(_load(case_id))


# ---------------------------------------------------------------------------
# إنشاء وقرارات الإنسان
# ---------------------------------------------------------------------------


class CreateBody(BaseModel):
    raw_text: str
    as_of: Optional[str] = None


class ClarifyBody(BaseModel):
    text: str


class ConfirmBody(BaseModel):
    row_refs: list[str]


class ApproveBody(BaseModel):
    plan_revision: int


class RejectBody(BaseModel):
    line_id: str
    constraint: dict
    plan_revision: int


class RemoveConstraintBody(BaseModel):
    index: int
    plan_revision: int


class ReceiptBody(BaseModel):
    site: str
    token: Optional[str] = None


class ReceiptIssueBody(ReceiptBody):
    received_qty: StrictInt  # لا نقبل true أو "5" أو 5.0 ككمية
    kind: str = "short"
    note: str = Field(default="", max_length=human_actions.MAX_ISSUE_NOTE)


# رسائل رفض رابط الفرع: بلا تسجيل في سجل القضية، حتى لا يُغرَق السجل بمحاولات خاطئة
LINK_PROBLEMS = {
    "missing": "هذا الرابط بلا توقيع. افتح رابط الفرع من إيميل التنبيه أو من صفحة الصيدلي.",
    "malformed": "توقيع الرابط تالف. افتح رابط الفرع من إيميل التنبيه من جديد.",
    "invalid": "هذا الرابط لفرع آخر أو لنسخة خطة قديمة. اطلب الرابط الحالي من الصيدلي.",
    "expired": "انتهت صلاحية هذا الرابط. اطلب رابطاً جديداً من الصيدلي.",
}


def _refuse_when_over_budget() -> None:
    """لا نفتح قضية حية جديدة إن بلغ مصروف اليوم السقف (التشغيل المسجل لا يكلّف)."""
    try:
        check_budget({"case_id": None}, case_store.list_cases())
    except BudgetExceeded as error:
        raise HTTPException(status_code=429, detail="بلغ استهلاك اليوم سقف الرصيد المحدد، فأوقفنا التحليل الحي الجديد. "
                            "القضايا المحفوظة ما زالت متاحة، ويمكن تجربة المحاكاة. (" + str(error) + ")")


@app.post("/api/cases", status_code=202)
def create_case(body: CreateBody):
    if not body.raw_text.strip():
        raise HTTPException(status_code=422, detail="نص البلاغ فارغ. الصق نص البلاغ ثم ابدأ التحليل.")
    if len(body.raw_text) > MAX_NOTICE_CHARS:
        raise HTTPException(status_code=422, detail=f"نص البلاغ أطول من {MAX_NOTICE_CHARS} حرف. "
                            "الصق نص البلاغ نفسه من دون مرفقات أو سلاسل رسائل طويلة.")
    _refuse_when_over_budget()
    case = new_case(body.raw_text, as_of=body.as_of)
    _start(case["case_id"])
    return _accepted(case["case_id"])


@app.post("/api/cases/{case_id}/clarify", status_code=202)
def clarify(case_id: str, body: ClarifyBody):
    return _act(case_id, lambda case: human_actions.clarify(case, body.text))


@app.post("/api/cases/{case_id}/confirm", status_code=202)
def confirm(case_id: str, body: ConfirmBody):
    def action(case):
        # البوابة 1: صف مستبعد لا يُؤكَّد (compute_impact يرفضه أصلاً)
        excluded = {l.get("row_ref") for l in case.get("lines", []) if l.get("decision") == "excluded"}
        bad = [ref for ref in body.row_refs if ref in excluded]
        if bad:
            raise ValueError(f"excluded rows cannot be confirmed: {bad}")
        human_actions.confirm_lines(case, body.row_refs)
    return _act(case_id, action)


@app.post("/api/cases/{case_id}/approve", status_code=202)
def approve(case_id: str, body: ApproveBody):
    def action(case):
        # موافقة على نسخة قديمة من الخطة مرفوضة
        if body.plan_revision != case.get("plan_revision"):
            raise ValueError("plan changed since you reviewed it, reload and review again")
        human_actions.approve_plan(case)
    return _act(case_id, action)


@app.post("/api/cases/{case_id}/reject", status_code=202)
def reject(case_id: str, body: RejectBody):
    def action(case):
        # رفض مبني على نسخة قديمة (L1 قد يعني سطراً آخر الآن) مرفوض
        if body.plan_revision != case.get("plan_revision"):
            raise ValueError("plan changed since you reviewed it, reload and review again")
        human_actions.reject_line(case, body.line_id, body.constraint)
    return _act(case_id, action)


@app.post("/api/cases/{case_id}/constraints/remove", status_code=202)
def remove_constraint(case_id: str, body: RemoveConstraintBody):
    def action(case):
        # الحذف مبني على ما رآه الصيدلي في نسخة الخطة هذه
        if body.plan_revision != case.get("plan_revision"):
            raise ValueError("plan changed since you reviewed it, reload and review again")
        human_actions.remove_constraint(case, body.index)
    return _act(case_id, action)


@app.post("/api/cases/{case_id}/receipt")
def receipt(case_id: str, body: ReceiptBody):
    """تأكيد استلام فرع. التكرار لا يغير شيئاً؛ موقع ليس وجهة = 409. لا عمل للوكيل بعده."""
    if case_id in _busy:
        raise HTTPException(status_code=409, detail="agent is still working on this case")
    with _lock(case_id):
        case = _load(case_id)
        problem = branch_links.token_problem(body.token, case_id, body.site, case.get("plan_revision"))
        if problem:
            raise HTTPException(status_code=403, detail=LINK_PROBLEMS[problem])
        if body.site in case.get("received_sites", []):
            return _view(case)
        try:
            human_actions.confirm_receipt(case, body.site)
        except ValueError as error:
            raise HTTPException(status_code=409, detail=str(error))
        case_store.save_case(case)
        return _view(case)


@app.post("/api/cases/{case_id}/receipt-issue")
def receipt_issue(case_id: str, body: ReceiptIssueBody):
    """الفرع يبلّغ أن الشحنة ناقصة. يحتاج رابط الفرع الموقّع، ولا يُحسب استلاماً."""
    if case_id in _busy:
        raise HTTPException(status_code=409, detail="agent is still working on this case")
    with _lock(case_id):
        case = _load(case_id)
        problem = branch_links.token_problem(body.token, case_id, body.site, case.get("plan_revision"))
        if problem:
            raise HTTPException(status_code=403, detail=LINK_PROBLEMS[problem])
        try:
            human_actions.report_receipt_issue(case, body.site, body.received_qty, body.note, body.kind)
        except ValueError as error:
            raise HTTPException(status_code=409, detail=str(error))
        return _view(case)


@app.get("/api/cases/{case_id}/branch-links")
def branch_link_list(case_id: str):
    """روابط الوجهات الموقّعة لنسخة الخطة الحالية. تُصنع عند الطلب ولا تُحفظ في القضية."""
    case = _load(case_id)
    if case["state"] not in ("executing", "awaiting_receipt", "closed") or not case.get("plan"):
        return []
    sites = sorted({line["to"] for line in case["plan"] if line.get("to")})
    return [{"site": site, "url": branch_links.branch_url(case_id, site, case.get("plan_revision"), base="")}
            for site in sites]


@app.post("/api/cases/{case_id}/resume", status_code=202)
def resume(case_id: str):
    """يستأنف قضية توقفت بخطأ أو بإعادة تشغيل الخادم (حالة عمل بلا وكيل شغّال)."""
    def action(case):
        if case["state"] not in WORKING_STATES and not case.get("error"):
            raise ValueError(f"nothing to resume in state {case['state']}")
        previous_error = case.get("error")
        case["error"] = None
        log_case_event(case, "user", "resume", previous_error or "resume after interruption")
    return _act(case_id, action)


@app.get("/api/cases/{case_id}/audit-check")
def audit_check(case_id: str):
    """فحص حي لسلسلة التدقيق: الأصل، ثم نسخة عميقة بعد تغيير قيمة واحدة، ثم الأصل مرة أخرى."""
    case = _load(case_id)
    chain = case.get("audit_chain") or []
    if not chain:
        return {"available": False, "reason": "case has no audit chain"}
    original = verify_audit_chain(case)
    tampered = copy.deepcopy(case)
    index = len(chain) // 2
    tampered["audit_chain"][index]["details"] = str(tampered["audit_chain"][index].get("details", "")) + " [edited]"
    return {"available": True, "tampered_index": index, "original": original,
            "tampered_copy": verify_audit_chain(tampered), "original_again": verify_audit_chain(case)}


@app.get("/api/cases/{case_id}/export/{fmt}")
def export(case_id: str, fmt: str):
    """تقرير القضية للتحميل (pdf أو xml)، يُكتب في runtime/exports."""
    if fmt not in ("pdf", "xml"):
        raise HTTPException(status_code=404, detail="format must be pdf or xml")
    case = _load(case_id)
    try:
        path = export_case(case, fmt)
    except RuntimeError as error:  # مثلاً لا يوجد خط عربي لـ PDF
        raise HTTPException(status_code=503, detail=str(error))
    media = "application/pdf" if fmt == "pdf" else "application/xml"
    return FileResponse(path, media_type=media, filename=path.name)


# الصفحات (بعد مسارات /api حتى لا تغطيها)
app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
