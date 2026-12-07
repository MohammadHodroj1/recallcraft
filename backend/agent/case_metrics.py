"""مقاييس "الوقت للأمان" من سلسلة التدقيق: متى أُوقفت الدفعة وأُرسلت التنبيهات وأُغلقت القضية."""
from datetime import datetime

from backend.agent.audit_chain import verify_audit_chain

SUSPENSION_MARK = "awaiting_confirmation -> planning"  # confirm_lines بأسطر مؤكدة
ALERTS_MARK = "-> awaiting_receipt"  # بعد نجاح تنبيهات كل الوجهات
CLOSE_MARK = "-> closed"
NOT_REACHED_AR = "لم يحدث بعد"


def find_first_event_time(case: dict, actions: list, details_mark: str = None):
    """وقت أول حدث في السلسلة فعله ضمن actions (وتفاصيله تحوي details_mark إن وُجد)، أو None."""
    for entry in case.get("audit_chain") or []:
        if entry.get("action") in actions and (details_mark is None
                                               or details_mark in str(entry.get("details", ""))):
            return entry.get("time")
    return None


def seconds_since_creation(case: dict, event_time):
    """الثواني بين created_at ووقت الحدث (int، لا تقل عن صفر)، أو None إن غاب أحدهما."""
    if not event_time or not case.get("created_at"):
        return None
    try:
        delta = datetime.fromisoformat(event_time) - datetime.fromisoformat(case["created_at"])
    except ValueError:
        return None
    return max(0, int(delta.total_seconds()))


def time_to_suspension(case: dict):
    """الثواني حتى تأكيد الأسطر (إيقاف الدفعة)."""
    return seconds_since_creation(case, find_first_event_time(case, ["transition"], SUSPENSION_MARK))


def time_to_alerts(case: dict):
    """الثواني حتى إرسال آخر تنبيه للوجهات (الانتقال إلى awaiting_receipt)."""
    return seconds_since_creation(case, find_first_event_time(case, ["transition"], ALERTS_MARK))


def time_to_close(case: dict):
    """الثواني حتى إغلاق القضية."""
    return seconds_since_creation(case, find_first_event_time(case, ["transition"], CLOSE_MARK))


def build_case_metrics(case: dict) -> dict:
    """كل المقاييس مع سلامة السلسلة."""
    return {"time_to_suspension_s": time_to_suspension(case),
            "time_to_alerts_s": time_to_alerts(case),
            "time_to_close_s": time_to_close(case),
            "chain_valid": verify_audit_chain(case)["valid"]}


def format_unit_ar(count: int, one: str, two: str, few: str, many: str) -> str:
    """رقم مع وحدته بصيغة العدد العربية: 1 مفرد، 2 مثنى، 3-10 جمع، غير ذلك مفرد."""
    if count == 1:
        return one
    if count == 2:
        return two
    return f"{count} {few if 3 <= count <= 10 else many}"


def format_duration_ar(seconds) -> str:
    """مدة بالعربية مثل "3 دقائق 42 ثانية"؛ بلا قيمة تعطي "لم يحدث بعد"."""
    if seconds is None:
        return NOT_REACHED_AR
    hours, rest = divmod(int(seconds), 3600)
    minutes, secs = divmod(rest, 60)
    parts = []
    if hours:
        parts.append(format_unit_ar(hours, "ساعة", "ساعتان", "ساعات", "ساعة"))
    if minutes:
        parts.append(format_unit_ar(minutes, "دقيقة", "دقيقتان", "دقائق", "دقيقة"))
    if secs or not parts:
        parts.append(format_unit_ar(secs, "ثانية", "ثانيتان", "ثوان", "ثانية"))
    return " ".join(parts)
