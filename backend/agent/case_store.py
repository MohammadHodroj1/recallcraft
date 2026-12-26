"""حفظ القضايا: ملف JSON واحد لكل قضية في مجلد (RECALLCRAFT_CASES_DIR أو runtime/cases)."""
import json
import logging
import os
import time
import uuid
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent


def cases_dir() -> Path:
    # نقرأ المتغير في كل مرة حتى تتحكم به الاختبارات
    folder = Path(os.getenv("RECALLCRAFT_CASES_DIR") or PROJECT_ROOT / "runtime" / "cases")
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _path(case_id: str) -> Path:
    # نمنع أي مسار في الاسم (أحرف وأرقام وشرطات فقط)
    safe = "".join(ch for ch in case_id if ch.isalnum() or ch in "-_")
    if not safe or safe != case_id:
        raise ValueError(f"bad case_id: {case_id!r}")
    return cases_dir() / f"{safe}.json"


def save_case(case: dict) -> None:
    # كتابة ذرية: ملف مؤقت ثم استبدال، فالقارئ لا يرى ملفاً نصف مكتوب
    path = _path(case["case_id"])
    temp_path = path.with_suffix(".json.tmp")
    with open(temp_path, "w", encoding="utf-8") as f:
        json.dump(case, f, ensure_ascii=False, indent=2)
    for attempt in range(10):
        try:
            os.replace(temp_path, path)
            return
        except PermissionError:  # ويندوز: قارئ يفتح الملف لحظتها، ننتظر قليلاً
            if attempt == 9:
                raise
            time.sleep(0.05)


def new_case_id() -> str:
    """رقم قصير يقرأه الإنسان، وغير مستخدم: التصادم نادر لكنه يمحو قضية كاملة بموافقاتها."""
    while True:
        case_id = f"CASE-{uuid.uuid4().hex[:6]}"
        if not _path(case_id).exists():
            return case_id


def load_case(case_id: str) -> dict:
    with open(_path(case_id), encoding="utf-8") as f:
        return json.load(f)


def list_cases() -> list:
    # كل القضايا المحفوظة (الأحدث إنشاءً أولاً). ملف تالف واحد لا يوقف باقي القضايا
    cases = []
    for file in cases_dir().glob("*.json"):
        try:
            with open(file, encoding="utf-8") as f:
                case = json.load(f)
            if not isinstance(case, dict) or not {"case_id", "state"} <= case.keys():
                raise ValueError("not a case file")
        except (OSError, ValueError) as error:
            logging.getLogger(__name__).warning("skipped unreadable case file %s: %s", file.name, error)
            continue
        cases.append(case)
    return sorted(cases, key=lambda c: c.get("created_at", ""), reverse=True)
