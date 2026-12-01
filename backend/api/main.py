"""تطبيق FastAPI الأدنى (العضو 3). التشغيل من جذر المشروع:
.venv\\Scripts\\python.exe -m uvicorn backend.api.main:app --reload
"""
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles

from backend.shared_sample import load_sample_case

WEB_DIR = Path(__file__).resolve().parents[2] / "web"

app = FastAPI(title="RecallCraft")


def _get_case(case_id: str) -> dict:
    # حالياً قضية واحدة وهمية؛ العضو 3 يستبدلها بقاعدة البيانات
    case = load_sample_case()
    if case["case_id"] != case_id:
        raise HTTPException(status_code=404, detail="case not found")
    return case


def _not_implemented():
    raise HTTPException(status_code=501, detail="not implemented yet")


@app.get("/cases")
def list_cases():
    case = _get_case("CASE-001")
    fields = case["notice"]["fields"]
    return [{
        "case_id": case["case_id"],
        "product": fields["product"]["value"],
        "lot": ", ".join(fields["lots"]["value"]),
        "recall_class": fields["recall_class"]["value"],
        "state": case["state"],
    }]


@app.get("/cases/{case_id}")
def get_case(case_id: str):
    return _get_case(case_id)


# --- نقاط الموافقة: للعضو 3 (تعيد 501 حتى تُكتب) ---

@app.post("/cases")
def create_case():
    _not_implemented()


@app.post("/cases/{case_id}/confirm-lines")
def confirm_lines(case_id: str):
    _not_implemented()


@app.post("/cases/{case_id}/approve-plan")
def approve_plan(case_id: str):
    _not_implemented()


@app.post("/cases/{case_id}/reject-line")
def reject_line(case_id: str):
    _not_implemented()


@app.post("/tasks/{task_id}/confirm")
def confirm_task(task_id: str):
    _not_implemented()


# الواجهة الثابتة تُركَّب أخيراً حتى لا تغطي مسارات API
app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
