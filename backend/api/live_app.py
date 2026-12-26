"""طبقة HTTP رفيعة فوق الوكيل الحقيقي (العضو 1).

مصدر واحد للحالة: case_store + دوال الوكيل. لا منطق قرار هنا، فقط:
تحميل القضية، تنفيذ قرار الإنسان، ثم استئناف الوكيل في الخلفية.
التشغيل من جذر المشروع:
    .venv/Scripts/python.exe -m uvicorn backend.api.live_app:app
ثم افتح http://127.0.0.1:8000/live.html
"""
import copy
import hmac
import os
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Literal, Optional
from urllib.parse import unquote

from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, StrictInt

from backend.agent import alert_sender, branch_links, case_store, drug_names, human_actions, notice_file, shortfall
from backend.agent.cost_tracker import BudgetExceeded, check_budget
from backend.agent.agent_loop import run_until_wait
from backend.agent.audit_chain import verify_audit_chain
from backend.agent.case_export import export_case
from backend.agent.external_http import ExternalToolError
from backend.agent.case_lifecycle import log_case_event, new_case, stop_with_error
from backend.agent.notice_checks import find_open_twin
from backend.agent.state_rules import WORKING_STATES
from backend.agent.plan_builder import TARGET_DAYS, THRESHOLD_DAYS
from backend.agent.stock_overlap import find_stock_overlap
from backend.agent.url_safety import read_link_result
from backend.api.http_guard import add_http_guard

WEB_DIR = Path(__file__).resolve().parents[2] / "web"

# بلا صفحات /docs: النسخة المستضافة عامة، ووصف المسارات موجود في contracts.md
app = FastAPI(title="RecallCraft live", docs_url=None, redoc_url=None, openapi_url=None)

# مفتاح اختياري: إن ضُبط RECALLCRAFT_PHARMACIST_KEY تحتاجه كل مسارات /api، إلا ما يفتحه رابط الفرع الموقّع
BRANCH_READ = re.compile(r"/api/cases/([^/]+)")
BRANCH_WRITE = re.compile(r"/api/cases/[^/]+/receipt(?:-issue)?")  # يفحصان الرمز بنفسيهما


def _branch_may_read(request: Request) -> bool:
    """صفحة الفرع تقرأ قضيتها فقط، برمز صالح لفرعها ولنسخة الخطة الحالية."""
    match = BRANCH_READ.fullmatch(request.url.path)
    if request.method != "GET" or not match:
        return False
    try:
        case = case_store.load_case(match.group(1))
    except (FileNotFoundError, ValueError):
        return False
    return branch_links.token_problem(request.headers.get("x-branch-token"), case["case_id"],
                                      unquote(request.headers.get("x-branch-site", "")), case.get("plan_revision")) is None


@app.middleware("http")
async def require_pharmacist_key(request: Request, call_next):
    key = os.getenv("RECALLCRAFT_PHARMACIST_KEY", "").strip()
    path = request.url.path
    if key and path.startswith("/api/") and not (request.method == "POST" and BRANCH_WRITE.fullmatch(path)):
        given = unquote(request.headers.get("x-pharmacist-key", ""))
        if not hmac.compare_digest(given.encode(), key.encode()) and not _branch_may_read(request):
            detail = ("رابط الفرع غير صالح لهذه القضية. اطلب الرابط الحالي من الصيدلي." if "x-branch-token" in request.headers
                      else "مفتاح الصيدلي غير صحيح." if given else "هذه الصفحة تحتاج مفتاح الصيدلي.")
            return JSONResponse({"detail": detail}, status_code=401)
    return await call_next(request)


add_http_guard(app)


# قفل لكل قضية: قرار الإنسان وعمل الوكيل لا يتداخلان على نفس الملف
_locks: dict = {}
_locks_guard = threading.Lock()
_create_guard = threading.Lock()  # نقرتان معاً لا تفتحان قضيتين لنفس البلاغ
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
COVERAGE_POLICY = {"safety_days": THRESHOLD_DAYS, "target_days": TARGET_DAYS}


def _stock_overlap(case: dict) -> list:
    """تُحسب وقت العرض لا وقت بناء الخطة: القضية الأخرى قد تُعتمد بينهما."""
    return find_stock_overlap(case, case_store.list_cases()) if case["state"] == "awaiting_plan_approval" else []


def _link_check(case: dict):
    """نتيجة Google تُضاف وقت العرض ما دامت صالحة والقضية مفتوحة. بلا مفتاح unsafe: النتيجة انتهت."""
    if not case.get("link_check"):
        return case.get("link_check")
    shown = {key: value for key, value in case["link_check"].items() if key != "unsafe"}
    unsafe = None if case["state"] == "closed" else read_link_result(case["case_id"])
    return shown if unsafe is None else {**shown, "unsafe": unsafe}


def _view(case: dict) -> dict:
    view = {**case, "busy": case["case_id"] in _busy, "coverage_policy": COVERAGE_POLICY,
            "shortfalls": shortfall.list_shortfalls(case), "stock_overlap": _stock_overlap(case),
            "link_check": _link_check(case)}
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
    try:
        _executor.submit(_resume, case_id)
    except RuntimeError:  # الخادم يُغلق: بلا هذا تبقى القضية «مشغولة» ولا يعمل عليها أحد
        _busy.discard(case_id)
        raise HTTPException(status_code=503, detail="القرار محفوظ، لكن الخادم يُعاد تشغيله. افتح القضية بعد قليل واضغط متابعة.")


def _refuse_if_busy(case_id: str) -> None:
    if case_id in _busy:
        raise HTTPException(status_code=409, detail="agent is still working on this case")


@contextmanager
def _open_case(case_id: str):
    """القضية تحت قفلها لقرار إنسان. غير الموجودة 404 قبل أن نصنع لها قفلاً، والمرفوض 409."""
    _refuse_if_busy(case_id)
    _load(case_id)
    with _lock(case_id):
        _refuse_if_busy(case_id)  # قد بدأ طلب آخر الوكيل أثناء انتظارنا للقفل
        try:
            yield _load(case_id)
        except ValueError as error:
            raise HTTPException(status_code=409, detail=str(error))
        except OSError:  # ملف غائب أو مقفل: القرار لم يُنفَّذ، والقضية كما كانت
            raise HTTPException(status_code=503, detail="تعذّر الوصول إلى ملفات المخزون أو القضية، فلم يُنفَّذ القرار. جرّب بعد قليل.")


def _act(case_id: str, action) -> dict:
    """ينفذ قرار إنسان تحت القفل، ثم يشغّل الوكيل إن بقي له عمل."""
    with _open_case(case_id) as case:
        action(case)
        case_store.save_case(case)
        # قرار ينتهي عند إنسان أو يغلق القضية لا عمل فيه للوكيل، فلا تظهر «الوكيل يعمل» بلا داعٍ
        needs_agent = case["state"] in WORKING_STATES
        if needs_agent:
            _busy.add(case_id)  # نحجز التشغيل قبل تحرير القفل حتى لا يُجدول مرتين
    if needs_agent:
        _start(case_id)
    return _accepted(case_id)


def _require_revision(case: dict, plan_revision: int) -> None:
    """قرار مبني على نسخة قديمة من الخطة مرفوض: L1 قد يعني سطراً آخر الآن."""
    if plan_revision != case.get("plan_revision"):
        raise ValueError("plan changed since you reviewed it, reload and review again")


def _require_branch_link(case: dict, body) -> None:
    problem = branch_links.token_problem(body.token, case["case_id"], body.site, case.get("plan_revision"))
    if problem:
        raise HTTPException(status_code=403, detail=LINK_PROBLEMS[problem])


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


class SourceFile(BaseModel):
    """الملف الذي جاء منه النص. reviewed إجباري: لا تحليل قبل أن يطابقه الصيدلي مع الأصل."""
    kind: Literal["pdf", "xml"]
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    reviewed: bool
    edited: bool = False


class CreateBody(BaseModel):
    raw_text: str
    source_file: Optional[SourceFile] = None
    as_of: Optional[date] = None  # تاريخ غير صالح = 422 قبل فتح القضية
    duplicate_ok: bool = False  # الصيدلي رأى أن البلاغ مفتوح في قضية أخرى واختار قضية جديدة


class ClarifyBody(BaseModel):
    text: str  # حدّ الطول على البلاغ والتوضيحات معاً، فيُفحص مع القضية


class ConfirmBody(BaseModel):
    row_refs: list[str]


class ApproveBody(BaseModel):
    plan_revision: StrictInt


class RejectBody(BaseModel):
    line_id: str
    constraint: dict
    plan_revision: StrictInt


class RemoveConstraintBody(BaseModel):
    index: StrictInt
    plan_revision: StrictInt
    constraints: list[dict]  # القائمة كما رآها الصيدلي: نقرة مكررة لا تحذف القيد الذي أخذ مكان الأول


class ReceiptBody(BaseModel):
    site: str
    token: Optional[str] = None


class SiteBody(BaseModel):
    site: str


class SettleBody(SiteBody):
    accepted_qty: StrictInt
    plan_revision: StrictInt
    issues_seen: Optional[StrictInt] = None  # عدد بلاغات الاستلام وقت فتح النافذة: بلاغ أحدث يحتاج نظرة جديدة


class RevisionBody(BaseModel):
    plan_revision: StrictInt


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


@app.post("/api/notice-file")
async def read_file(request: Request):
    """نص البلاغ من ملف PDF أو XML (الجسد هو الملف نفسه). لا يفتح قضية ولا يستدعي Claude ولا يحفظ الملف."""
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > notice_file.MAX_FILE_BYTES:
            raise HTTPException(status_code=413, detail="الملف أكبر من 5 ميجابايت. ارفع ملف البلاغ وحده.")
    try:
        result = await run_in_threadpool(notice_file.read_notice_file, bytes(data))
    except notice_file.NoticeFileError as error:
        raise HTTPException(status_code=422, detail=str(error))
    except notice_file.ReaderBusy:
        raise HTTPException(status_code=503, detail="الخادم يقرأ ملفاً آخر الآن. جرّب بعد قليل.")
    if len(result["text"]) > MAX_NOTICE_CHARS:
        raise HTTPException(status_code=422, detail=f"نص الملف أطول من {MAX_NOTICE_CHARS} حرف. الصق نص البلاغ نفسه وحده.")
    return result


@app.post("/api/cases", status_code=202)
def create_case(body: CreateBody):
    if not body.raw_text.strip():
        raise HTTPException(status_code=422, detail="نص البلاغ فارغ. الصق نص البلاغ ثم ابدأ التحليل.")
    if len(body.raw_text) > MAX_NOTICE_CHARS:
        raise HTTPException(status_code=422, detail=f"نص البلاغ أطول من {MAX_NOTICE_CHARS} حرف. "
                            "الصق نص البلاغ نفسه من دون مرفقات أو سلاسل رسائل طويلة.")
    source = body.source_file
    if source and not source.reviewed:
        raise HTTPException(status_code=422, detail="هذا نص مستخرج من ملف. طابقه مع الملف الأصلي وأكّد المراجعة قبل التحليل.")
    with _create_guard:
        twin = find_open_twin(body.raw_text, case_store.list_cases())
        if twin and not body.duplicate_ok:
            return JSONResponse({"detail": f"هذا البلاغ مفتوح في القضية {twin['case_id']}. افتحها بدل تحليله مرة ثانية.",
                                 "open_case": {"case_id": twin["case_id"], "state": twin["state"]}}, status_code=409)
        _refuse_when_over_budget()
        case = new_case(body.raw_text, as_of=body.as_of.isoformat() if body.as_of else None)
        if source:
            log_case_event(case, "user", "notice_from_file", f"{source.kind} sha256={source.sha256}: "
                           + ("edited and reviewed" if source.edited else "reviewed") + " by pharmacist before analysis")
        if twin:
            log_case_event(case, "user", "duplicate_accepted",
                           f"same notice text as open case {twin['case_id']}; pharmacist chose to open a new case")
        if source or twin:
            case_store.save_case(case)
    _start(case["case_id"])
    return _accepted(case["case_id"])


@app.post("/api/cases/{case_id}/clarify", status_code=202)
def clarify(case_id: str, body: ClarifyBody):
    def action(case):
        if len(case["raw_text"]) + len(body.text) > MAX_NOTICE_CHARS:
            raise HTTPException(status_code=422, detail=f"البلاغ مع التوضيح أطول من {MAX_NOTICE_CHARS} حرف. "
                                "اكتب المعلومة الناقصة وحدها.")
        human_actions.clarify(case, body.text)
    return _act(case_id, action)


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
        _require_revision(case, body.plan_revision)
        overlap = _stock_overlap(case)
        human_actions.approve_plan(case)
        if overlap and case["state"] == "executing":
            held = "; ".join(f"{item['case_id']}: {item['site']} {item['lot']} x{item['qty']}" for item in overlap)
            log_case_event(case, "user", "stock_overlap_accepted", held)
    return _act(case_id, action)


@app.post("/api/cases/{case_id}/reject", status_code=202)
def reject(case_id: str, body: RejectBody):
    def action(case):
        _require_revision(case, body.plan_revision)
        human_actions.reject_line(case, body.line_id, body.constraint)
    return _act(case_id, action)


@app.post("/api/cases/{case_id}/constraints/remove", status_code=202)
def remove_constraint(case_id: str, body: RemoveConstraintBody):
    def action(case):
        _require_revision(case, body.plan_revision)
        if body.constraints != (case.get("constraints") or []):
            raise ValueError("constraints changed since you reviewed them, reload and review again")
        human_actions.remove_constraint(case, body.index)
    return _act(case_id, action)


@app.post("/api/cases/{case_id}/receipt")
def receipt(case_id: str, body: ReceiptBody):
    """تأكيد استلام فرع. التكرار لا يغير شيئاً؛ موقع ليس وجهة = 409. لا عمل للوكيل بعده."""
    with _open_case(case_id) as case:
        _require_branch_link(case, body)
        if body.site not in case.get("received_sites", []):
            human_actions.confirm_receipt(case, body.site)
            case_store.save_case(case)
        return _view(case)


@app.post("/api/cases/{case_id}/receipt-issue")
def receipt_issue(case_id: str, body: ReceiptIssueBody):
    """الفرع يبلّغ أن الشحنة ناقصة. يحتاج رابط الفرع الموقّع، ولا يُحسب استلاماً."""
    with _open_case(case_id) as case:
        _require_branch_link(case, body)
        human_actions.report_receipt_issue(case, body.site, body.received_qty, body.note, body.kind)
        view = _view(case)
    if alert_sender.pharmacist_email():
        _executor.submit(_email_pharmacist, case_id, case["receipt_issues"][-1])  # الفرع لا ينتظر خادم البريد
    return view


def _email_pharmacist(case_id: str, issue: dict) -> None:
    """الإرسال خارج القفل، ثم تسجيل النتيجة في القضية."""
    try:
        result = alert_sender.notify_pharmacist(case_store.load_case(case_id), issue)
    except Exception as error:  # فشل الإيميل لا يمس المشكلة المسجلة
        result = {"status": "queued", "error": type(error).__name__}
    if result is None:
        return
    with _lock(case_id):
        case = case_store.load_case(case_id)
        log_case_event(case, "agent", "pharmacist_emailed",
                       f"{issue['site']}: {result['status']} {result.get('error', '')}".strip())
        case_store.save_case(case)


def _decide(case_id: str, plan_revision: int, action) -> dict:
    """قرار صيدلي على شاشة الاستلام، مربوط بنسخة الخطة المعروضة."""
    def checked(case):
        _require_revision(case, plan_revision)
        action(case)
    return _act(case_id, checked)


@app.post("/api/cases/{case_id}/receipt-settle", status_code=202)
def settle_receipt(case_id: str, body: SettleBody):
    """الصيدلي يعتمد العلب السليمة لفرع سجّل مشكلة."""
    def settle(case):
        if body.issues_seen is not None and body.issues_seen != len(case.get("receipt_issues") or []):
            raise ValueError("the branch reported again since you opened this, reload and review")
        shortfall.settle_receipt(case, body.site, body.accepted_qty)
    return _decide(case_id, body.plan_revision, settle)


@app.post("/api/cases/{case_id}/compensate", status_code=202)
def compensate(case_id: str, body: RevisionBody):
    """خطة تعويض للناقص، تحتاج موافقة قبل أي تنبيه."""
    return _decide(case_id, body.plan_revision, shortfall.start_compensation)


@app.post("/api/cases/{case_id}/compensate/cancel", status_code=202)
def cancel_compensation(case_id: str, body: RevisionBody):
    return _decide(case_id, body.plan_revision,
                   lambda case: shortfall.cancel_compensation(case, "user", "cancelled by the pharmacist"))


@app.post("/api/cases/{case_id}/close-short", status_code=202)
def close_short(case_id: str, body: RevisionBody):
    """إغلاق مع نقص مسجل."""
    return _decide(case_id, body.plan_revision, shortfall.close_with_shortage)


@app.post("/api/cases/{case_id}/alerts/resend", status_code=202)
def resend_alert(case_id: str, body: SiteBody):
    """إعادة إرسال تنبيه لم يخرج."""
    return _act(case_id, lambda case: alert_sender.resend_alert(case, body.site))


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


class NameBody(BaseModel):
    name: str = Field(max_length=60)
    arabic: str = Field(default="", max_length=60)


@app.get("/api/drug-names")
def list_drug_names():
    return drug_names.list_names()


@app.post("/api/drug-names")
def add_drug_name(body: NameBody):
    """يضيف الصيدلي اسماً، وRxNorm يحدد المقابل الأمريكي. فشل الاتصال = لا حفظ."""
    try:
        return drug_names.add_name(body.name, body.arabic)
    except ValueError as error:
        return JSONResponse({"detail": str(error), "suggestion": getattr(error, "suggestion", "")}, status_code=409)
    except ExternalToolError:
        raise HTTPException(status_code=503, detail="تعذّر التحقق من الاسم في RxNorm، فلم نحفظ شيئاً. جرّب بعد قليل.")


@app.post("/api/drug-names/remove")
def remove_drug_name(body: NameBody):
    try:
        drug_names.remove_name(body.name)
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error))
    return {"removed": body.name}


@app.get("/dashboard.html", include_in_schema=False)
def old_dashboard():
    """الواجهة القديمة ببيانات عينة: نحوّل الزائر للواجهة الحالية."""
    return RedirectResponse("/live.html")


# الصفحات (بعد مسارات /api حتى لا تغطيها)
app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
