"""جمل الشرح بالعربية يبنيها الكود من أرقام حقيقية فقط (بلا Claude وبلا I/O)."""
from datetime import date

from backend.agent.case_metrics import (format_duration_ar, time_to_alerts, time_to_close,
                                        time_to_suspension)
from backend.agent.plan_builder import (calculate_usable_quantities, collect_daily_demand,
                                        mark_suspended_rows)
from backend.agent.tool_registry import list_suspended_rows


def is_check_ok(line: dict, check_name: str) -> bool:
    """نتيجة فحص واحد من evidence (الفحص الغائب يعد ناجحاً)."""
    return all(item["ok"] for item in line.get("evidence", []) if item["check"] == check_name)


def describe_product(item: dict, with_name: bool) -> str:
    """وصف المستحضر: الشكل والتركيز، ومعهما الاسم إن كان الاسم هو المختلف."""
    description = f"{item['form']} {item['strength']}"
    return f"{item['product']} {description}" if with_name else description


def explain_excluded_line(line: dict, notice: dict) -> str:
    """سبب الاستبعاد: دفعة مختلفة، أو نفس الدفعة لكن مستحضر مختلف."""
    if not is_check_ok(line, "lot"):
        return f"مستبعد: الدفعة {line['lot']} ليست من دفعات البلاغ."
    with_name = not is_check_ok(line, "product")
    return (f"مستبعد: نفس الدفعة {line['lot']} لكن المستحضر {describe_product(line, with_name)} "
            f"وليس {describe_product(notice, with_name)}.")


def explain_review_line(line: dict) -> str:
    """سبب المراجعة: تفاصيل الفحوص التي لم تنجح."""
    details = [item["detail"] for item in line.get("evidence", []) if not item["ok"]]
    if not details:
        return "يحتاج مراجعة بشرية لأن القرار غير مؤكد."
    return "يحتاج مراجعة بشرية: " + "؛ ".join(details) + "."


def explain_match_line(line: dict, notice: dict) -> str:
    """لماذا اعتُبر سطر المخزون مطابقاً أو للمراجعة أو مستبعداً."""
    if line["decision"] == "matched":
        return (f"مطابق: المستحضر والتركيز والشكل والدفعة {line['lot']} تطابق البلاغ، "
                f"والكمية {line['qty']} علبة.")
    if line["decision"] == "excluded":
        return explain_excluded_line(line, notice)
    return explain_review_line(line)


def explain_matching_summary(lines: list) -> str:
    """عدد المواقع المطابقة ومجموع الكمية الموقوفة."""
    matched = [line for line in lines if line["decision"] == "matched"]
    if not matched:
        return "لا توجد أسطر مطابقة للبلاغ."
    sites = {line["site"] for line in matched}
    total = sum(line["qty"] for line in matched)
    return f"الدفعة موجودة في {len(sites)} مواقع، المجموع {total} علبة موقوفة."


def describe_source(line: dict) -> str:
    """جملة المصدر وسبب اختياره (الأقدم صلاحية أولاً)."""
    return (f"المصدر {line['from']} دفعة {line['lot']} صلاحيتها {line['expiry']} "
            f"وهي أقرب صلاحية متاحة")


def explain_plan_line(line: dict, rows: list, notice: dict, today: date, suspended: list,
                      plan_lines: list = None) -> str:
    """لماذا نقلنا هذه الكمية: أيام تغطية الوجهة قبل النقل وبعده، والمصدر.

    plan_lines: كل أسطر الخطة، لنحسب ما يصل الوجهة من كل أسطرها (بلا قيمة: هذا السطر وحده).
    """
    marked_rows = mark_suspended_rows(rows, suspended)
    usable = calculate_usable_quantities(marked_rows, notice, today).get(line["to"], 0)
    demand = collect_daily_demand(marked_rows, notice).get(line["to"], 0)
    if demand <= 0:
        return f"نقل {line['qty']} علبة إلى {line['to']}؛ {describe_source(line)}."
    received = sum(item["qty"] for item in (plan_lines or [line]) if item["to"] == line["to"])
    days_before = usable / demand
    days_after = (usable + received) / demand
    return (f"{line['to']} تكفيه {days_before:.1f} يوم فقط؛ بعد نقل {line['qty']} علبة "
            f"تصبح التغطية {days_after:.1f} يوم. {describe_source(line)}.")


def explain_uncovered(uncovered: list) -> list:
    """جملة لكل موقع يبقى ناقصاً بعد الخطة."""
    return [f"{item['site']} يبقى ناقصاً {item['missing_qty']} علبة بعد الخطة "
            f"لأنه لا يوجد مصدر مؤهل آخر." for item in uncovered]


def explain_plan_review(review: dict) -> list:
    """ملخص مراجعة الصيدلي الثاني وجملة لكل ملاحظة أكدها الكود."""
    return [review["summary_ar"]] + [f"ملاحظة مؤكدة ({item['concern_type']}): {item['evidence']}"
                                     for item in review.get("confirmed", [])]


def build_matching_explanations(case: dict) -> dict:
    """شرح المطابقة: ملخص عام وجملة لكل سطر مفتاحها row_ref."""
    return {"summary": explain_matching_summary(case["lines"]),
            "lines": {line["row_ref"]: explain_match_line(line, case["notice"])
                      for line in case["lines"]}}


def build_plan_explanations(case: dict, rows: list, today: date) -> dict:
    """شرح الخطة: جملة لكل سطر مفتاحها line_id، وجمل المواقع غير المغطاة."""
    suspended = list_suspended_rows(case)
    explanations = {"lines": {line["line_id"]: explain_plan_line(line, rows, case["notice"], today,
                                                                 suspended, case["plan"])
                              for line in case["plan"]},
                    "uncovered": explain_uncovered(case.get("uncovered", []))}
    if case.get("plan_review"):
        explanations["review"] = explain_plan_review(case["plan_review"])
    return explanations


def build_metrics_explanation(case: dict) -> str:
    """جملة "الوقت للأمان": إيقاف الدفعة والتنبيهات والإغلاق (من سلسلة التدقيق)."""
    return (f"الوقت للأمان: إيقاف الدفعة بعد {format_duration_ar(time_to_suspension(case))}، "
            f"والتنبيهات بعد {format_duration_ar(time_to_alerts(case))}، "
            f"والإغلاق بعد {format_duration_ar(time_to_close(case))}")


def build_explanations(case: dict, rows: list, today: date) -> dict:
    """كل الشروح التي تتوفر بياناتها فقط: {"matching": {...}, "plan": {...}, "metrics": "..."}."""
    explanations = {}
    if time_to_suspension(case) is not None:
        explanations["metrics"] = build_metrics_explanation(case)
    if not case.get("notice"):
        return explanations
    if case.get("lines"):
        explanations["matching"] = build_matching_explanations(case)
    if case.get("plan") or case.get("uncovered"):
        explanations["plan"] = build_plan_explanations(case, rows, today)
    return explanations
