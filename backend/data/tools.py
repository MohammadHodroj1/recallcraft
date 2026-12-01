"""أدوات العضو 2: find_matches و compute_impact و inventory_snapshot_hash و log_event."""
import hashlib
import json
from datetime import datetime

from backend.shared_sample import load_sample_case

# مخزون وهمي للحالة المرجعية (الأرقام من README)
FAKE_INVENTORY = [
    {"site": "Branch A", "product": "Amoxicillin", "strength": "500 mg", "form": "Capsules", "lot": "B204", "qty": 40, "expiry": "2027-03", "daily_demand": 8},
    {"site": "Branch A", "product": "Amoxicillin", "strength": "500 mg", "form": "Capsules", "lot": "B311", "qty": 15, "expiry": "2027-09", "daily_demand": 8},
    {"site": "Branch B", "product": "Amoxicillin", "strength": "500 mg", "form": "Capsules", "lot": "B204", "qty": 70, "expiry": "2027-03", "daily_demand": 10},
    {"site": "Branch B", "product": "Amoxicillin", "strength": "500 mg", "form": "Capsules", "lot": "B311", "qty": 20, "expiry": "2027-09", "daily_demand": 10},
    {"site": "Branch C", "product": "Amoxicillin", "strength": "250 mg", "form": "Syrup", "lot": "B204", "qty": 30, "expiry": "2027-03", "daily_demand": 0},
    {"site": "Branch C", "product": "Amoxicillin", "strength": "500 mg", "form": "Capsules", "lot": "B311", "qty": 50, "expiry": "2027-09", "daily_demand": 6},
    {"site": "Warehouse", "product": "Amoxicillin", "strength": "500 mg", "form": "Capsules", "lot": "B204", "qty": 60, "expiry": "2027-03", "daily_demand": 0},
    {"site": "Warehouse", "product": "Amoxicillin", "strength": "500 mg", "form": "Capsules", "lot": "B311", "qty": 120, "expiry": "2027-09", "daily_demand": 0},
]

# سجل التدقيق في الذاكرة مؤقتاً (يُستبدل بجدول SQLite للإلحاق فقط)
_EVENTS = []


def find_matches(case_id: str, notice: dict) -> list:
    """STUB: يُستبدل بالمنطق الحقيقي.

    الحقيقي: يقرأ ملفات المخزون، يوحّد صيغة الدفعة (B-204 = B204)، ويقارن الصنف والتركيز
    والشكل والدفعة بقواعد في الكود، ويعيد decision (matched/review/excluded) مع evidence.
    هنا: نعيد أسطر الحالة المرجعية دائماً.
    """
    return load_sample_case()["lines"]


def compute_impact(case_id: str) -> list:
    """STUB: يُستبدل بالمنطق الحقيقي.

    الحقيقي: لكل موقع، المتاح بعد تعليق الدفعة ÷ الاستهلاك اليومي = أيام التغطية،
    ويقارنها بالحد (5 أيام) ويحسب shortage_date.
    هنا: نعيد أرقام الحالة المرجعية.
    """
    return load_sample_case()["impact"]


def inventory_snapshot_hash(case_id: str) -> dict:
    """بصمة sha256 فعلية لصفوف المخزون (هذه الأداة بسيطة فلا تحتاج بديلاً).

    الحقيقي لاحقاً: نفس الفكرة على صفوف قاعدة البيانات الحقيقية. هنا: على FAKE_INVENTORY.
    """
    text = json.dumps(FAKE_INVENTORY, sort_keys=True, ensure_ascii=False)
    return {"hash": hashlib.sha256(text.encode("utf-8")).hexdigest()}


def log_event(case_id: str, actor: str, action: str, details: str) -> dict:
    """STUB: يُستبدل بالمنطق الحقيقي.

    الحقيقي: يكتب صفاً في جدول audit بقاعدة SQLite (إلحاق فقط، لا حذف ولا تعديل).
    هنا: نضيف إلى قائمة في الذاكرة.
    """
    if actor not in ("agent", "user"):
        raise ValueError("actor must be 'agent' or 'user'")
    event = {
        "event_id": len(_EVENTS) + 1,
        "time": datetime.now().isoformat(timespec="seconds"),
        "case_id": case_id,
        "actor": actor,
        "action": action,
        "details": details,
    }
    _EVENTS.append(event)
    return {"event_id": event["event_id"], "time": event["time"]}


def get_events(case_id: str) -> list:
    # مساعد للاختبار والعرض: أحداث قضية واحدة
    return [e for e in _EVENTS if e["case_id"] == case_id]
