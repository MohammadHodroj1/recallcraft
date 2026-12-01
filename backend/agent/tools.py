"""أدوات العضو 1: parse_notice و propose_plan و validate_plan (نسخ وهمية بشكل العقد)."""
from backend.agent.verify_quotes import verify_quotes
from backend.shared_sample import load_sample_case

# الحقول التي يعيدها parse_notice حسب العقد (reason خارجها)
CONTRACT_FIELDS = ["product", "strength", "form", "manufacturer", "lots", "expiry", "recall_class"]
# الحقول التي بدونها يحتاج البلاغ توضيحاً
REQUIRED_FIELDS = ["product", "lots"]


def parse_notice(case_id: str, raw_text: str) -> dict:
    """STUB: يُستبدل بالمنطق الحقيقي.

    الحقيقي: يرسل raw_text إلى Claude كبيانات داخل رسالة المستخدم (لا في تعليمات النظام)،
    ويطلب كل حقل مع اقتباس حرفي، ثم يمرر النتيجة على verify_quotes ويقبل المتحقَّق منه فقط.
    هنا: نأخذ حقول case1 الجاهزة ونمررها على verify_quotes فعلاً.
    """
    fields = load_sample_case()["notice"]["fields"]  # بدل استدعاء النموذج
    checked = verify_quotes(raw_text, fields)
    accepted = checked["accepted"]

    result = {}
    for name in CONTRACT_FIELDS:
        if name in accepted:
            result[name] = accepted[name]["value"]
        else:
            result[name] = [] if name == "lots" else None
    result["quotes"] = {name: accepted[name]["quote"] for name in CONTRACT_FIELDS if name in accepted}
    result["missing"] = [name for name in REQUIRED_FIELDS if name not in accepted]
    result["needs_clarification"] = len(result["missing"]) > 0
    return result


def propose_plan(case_id: str, constraints: list) -> list:
    """STUB: يُستبدل بالمنطق الحقيقي.

    الحقيقي: يبني خطة نقل من المخزون المتاح للمستحضر نفسه فقط (الاسم + التركيز + الشكل)
    بقاعدة FEFO، ويحترم constraints (أسباب رفض سابقة)، ويكتب الخطة بحالة pending.
    هنا: نعيد سطري الحالة المرجعية دائماً.
    """
    lines = load_sample_case()["plan"]["lines"]
    keys = ["line_id", "from", "to", "lot", "qty", "expiry", "reason"]
    return [{k: line[k] for k in keys} for line in lines]


def validate_plan(plan: list) -> list:
    """STUB: يُستبدل بالمنطق الحقيقي.

    الحقيقي: يفحص كل سطر بالكود: المصدر عنده الكمية، المستحضر نفسه، FEFO،
    والمستودع يبقى فوق حدّه الأدنى. يعيد سبب الرفض لكل سطر غير صالح.
    هنا: فحصان بسيطان فقط (الكمية موجبة، والمصدر غير الوجهة).
    """
    results = []
    for i, line in enumerate(plan, start=1):
        reason = None
        if line.get("qty", 0) <= 0:
            reason = "الكمية يجب أن تكون أكبر من صفر"
        elif line.get("from") == line.get("to"):
            reason = "المصدر والوجهة متطابقان"
        results.append({
            "line_id": line.get("line_id", f"L{i}"),
            "valid": reason is None,
            "invalid_reason": reason,
        })
    return results
