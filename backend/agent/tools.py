"""أدوات العضو 1: parse_notice (حقيقي) و propose_plan و validate_plan (نسخ وهمية بشكل العقد)."""
from backend.agent.notice_parser import parse_notice as _parse_notice
from backend.shared_sample import load_sample_case


def parse_notice(case_id: str, raw_text: str, client=None) -> dict:
    """يستخرج حقول البلاغ بـ Claude ويتحقق من الاقتباسات (المنطق في notice_parser.py).

    client اختياري: نمرر عميلاً وهمياً في الاختبارات.
    """
    return _parse_notice(case_id, raw_text, client=client)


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
