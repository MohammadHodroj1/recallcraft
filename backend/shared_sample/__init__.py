"""تحميل الحالة المرجعية المشتركة."""
import json
from pathlib import Path

SAMPLE_PATH = Path(__file__).resolve().parent / "sample_case.json"


def load_sample_case() -> dict:
    # نقرأ الملف في كل مرة حتى لا يعدّل أحد النسخة المشتركة بالخطأ
    with open(SAMPLE_PATH, encoding="utf-8") as f:
        return json.load(f)
