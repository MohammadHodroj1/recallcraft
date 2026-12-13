"""طبقة HTTP رفيعة فوق الوكيل الحقيقي (العضو 1).

مصدر واحد للحالة: case_store + دوال الوكيل. لا منطق قرار هنا، فقط:
تحميل القضية، تنفيذ قرار الإنسان، ثم استئناف الوكيل في الخلفية.
التشغيل من جذر المشروع:
    .venv/Scripts/python.exe -m uvicorn backend.api.live_app:app
ثم افتح http://127.0.0.1:8000/live.html
"""
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from backend.agent import case_store, human_actions
from backend.agent.agent_loop import run_until_wait
from backend.agent.case_lifecycle import new_case, stop_with_error

WEB_DIR = Path(__file__).resolve().parents[2] / "web"

app = FastAPI(title="RecallCraft live")

# قفل لكل قضية: قرار الإنسان وعمل الوكيل لا يتداخلان على نفس الملف
_locks: dict = {}
_locks_guard = threading.Lock()
_busy: set = set()  # القضايا التي يعمل عليها الوكيل الآن
_executor = ThreadPoolExecutor(max_workers=2)
CLIENT = None  # عميل Claude؛ None = الحقيقي (الاختبارات تضع عميلاً وهمياً)


def _lock(case_id: str) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault(case_id, threading.Lock())


def _load(case_id: str) -> dict:
    try:
        return case_store.load_case(case_id)
    except (FileNotFoundError, ValueError):
        raise HTTPException(status_code=404, detail="case not found")


def _view(case: dict) -> dict:
    return {**case, "busy": case["case_id"] in _busy}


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


class ReceiptBody(BaseModel):
    site: str


@app.post("/api/cases", status_code=202)
def create_case(body: CreateBody):
    if not body.raw_text.strip():
        raise HTTPException(status_code=422, detail="raw_text is empty")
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
    return _act(case_id, lambda case: human_actions.reject_line(case, body.line_id, body.constraint))


@app.post("/api/cases/{case_id}/receipt")
def receipt(case_id: str, body: ReceiptBody):
    """تأكيد استلام فرع. التكرار لا يغير شيئاً؛ موقع ليس وجهة = 409. لا عمل للوكيل بعده."""
    if case_id in _busy:
        raise HTTPException(status_code=409, detail="agent is still working on this case")
    with _lock(case_id):
        case = _load(case_id)
        if body.site in case.get("received_sites", []):
            return _view(case)
        try:
            human_actions.confirm_receipt(case, body.site)
        except ValueError as error:
            raise HTTPException(status_code=409, detail=str(error))
        case_store.save_case(case)
        return _view(case)


# الصفحات (بعد مسارات /api حتى لا تغطيها)
app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
