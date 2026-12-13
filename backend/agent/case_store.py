"""حفظ القضايا: ملف JSON واحد لكل قضية في مجلد (RECALLCRAFT_CASES_DIR أو runtime/cases)."""
import json
import os
import time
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


def load_case(case_id: str) -> dict:
    with open(_path(case_id), encoding="utf-8") as f:
        return json.load(f)


def list_cases() -> list:
    # كل القضايا المحفوظة (الأحدث إنشاءً أولاً)
    cases = []
    for file in cases_dir().glob("*.json"):
        with open(file, encoding="utf-8") as f:
            cases.append(json.load(f))
    return sorted(cases, key=lambda c: c.get("created_at", ""), reverse=True)
