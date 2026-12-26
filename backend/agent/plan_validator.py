"""فحص أسطر خطة النقل بقواعد صافية (بدون I/O): كل قاعدة دالة تعيد None أو سبب الرفض بالعربي."""
from datetime import date

from backend.agent.notice_parser import normalize_lot
from backend.agent.plan_builder import (
    PACK_SIZE,
    THRESHOLD_DAYS,
    WAREHOUSE_MIN_RESERVE,
    WAREHOUSE_SITE,
    calculate_site_surplus,
    calculate_transferable_totals,
    collect_daily_demand,
    find_nearest_expiry,
    find_quantity_cap,
    has_enough_shelf_life,
    is_held_lot,
    is_lot_excluded,
    is_recalled_lot,
    is_same_product,
    list_eligible_rows,
    mark_suspended_rows,
    parse_expiry,
)


def is_valid_quantity(quantity) -> bool:
    """عدد صحيح موجب (وليس bool) من مضاعفات الحزمة."""
    return (isinstance(quantity, int) and not isinstance(quantity, bool)
            and quantity > 0 and quantity % PACK_SIZE == 0)


def find_lot_rows(rows: list, site, lot, notice: dict) -> list:
    """صفوف المخزون لدفعة في موقع من المستحضر نفسه (الدفعة بعد توحيد الصيغة)."""
    return [row for row in rows
            if row["site"] == site and normalize_lot(row["lot"]) == normalize_lot(lot)
            and is_same_product(row, notice)]


def sum_planned_quantity(plan: list, site, lot=None) -> int:
    """مجموع كميات أسطر الخطة من موقع (ومن دفعة محددة إن أُعطيت)."""
    total = 0
    for line in plan:
        if line.get("from") != site or not is_valid_quantity(line.get("qty")):
            continue
        if lot is None or normalize_lot(line.get("lot")) == normalize_lot(lot):
            total += line["qty"]
    return total


def find_source_row(line: dict, context: dict) -> dict | None:
    """سطر المخزون الذي يسحب منه سطر الخطة (أو None). الدفعة على أكثر من صف: الأقرب صلاحية."""
    lot_rows = find_lot_rows(context["rows"], line.get("from"), line.get("lot"), context["notice"])
    return find_nearest_expiry(lot_rows) if lot_rows else None


def check_quantity(line: dict, context: dict) -> str | None:
    """الكمية عدد صحيح موجب ومن مضاعفات الحزمة."""
    if is_valid_quantity(line.get("qty")):
        return None
    return f"الكمية يجب أن تكون عدداً صحيحاً موجباً من مضاعفات {PACK_SIZE}"


def check_different_sites(line: dict, context: dict) -> str | None:
    """المصدر والوجهة مختلفان."""
    if line.get("from") != line.get("to"):
        return None
    return "المصدر والوجهة متطابقان"


def check_known_sites(line: dict, context: dict) -> str | None:
    """المصدر والوجهة موقعان معروفان في المخزون."""
    known_sites = {row["site"] for row in context["rows"]}
    for key, label in (("from", "المصدر"), ("to", "الوجهة")):
        if line.get(key) not in known_sites:
            return f"{label} {line.get(key)} موقع غير معروف"
    return None


def check_source_holds_lot(line: dict, context: dict) -> str | None:
    """يجب أن تغطّي الدفعة مجموع التحويلات منها في الموقع نفسه."""
    lot_rows = find_lot_rows(context["rows"], line["from"], line.get("lot"), context["notice"])
    if not lot_rows:
        return f"الدفعة {line.get('lot')} للمستحضر نفسه غير موجودة في {line['from']}"
    held = sum(row["qty"] for row in lot_rows)
    if held < sum_planned_quantity(context["plan"], line["from"], line["lot"]):
        return f"{line['from']} يحمل {held} فقط من الدفعة {line['lot']}"
    return None


def check_same_product(line: dict, context: dict) -> str | None:
    """مستحضر المصدر هو مستحضر البلاغ نفسه (الاسم والتركيز والشكل)."""
    if is_same_product(find_source_row(line, context), context["notice"]):
        return None
    return "مستحضر المصدر ليس المستحضر نفسه (الاسم أو التركيز أو الشكل مختلف)"


def check_lot_not_recalled(line: dict, context: dict) -> str | None:
    """الدفعة ليست ضمن الدفعات المسحوبة."""
    source = find_source_row(line, context)
    if is_recalled_lot(source, context["notice"]):
        return f"الدفعة {line['lot']} مسحوبة ولا يجوز نقلها"
    if source.get("lot_suspended"):
        return f"الدفعة {line['lot']} معلّقة في موقع آخر من القضية نفسها، فلا تصلح بديلاً"
    if is_held_lot(source, context["notice"]):
        return f"الدفعة {line['lot']} مذكورة في البلاغ ولم يُحسم وضعها، فلا تصلح بديلاً"
    return None


def check_shelf_life(line: dict, context: dict) -> str | None:
    """تبقى للصلاحية المدة الدنيا، والصلاحية المكتوبة في السطر هي صلاحية المخزون (يقرأها الفرع في التنبيه)."""
    source = find_source_row(line, context)
    if not has_enough_shelf_life(source, context["today"]):
        return f"صلاحية الدفعة {line['lot']} قصيرة جداً"
    if line.get("expiry") and parse_expiry(line["expiry"]) != parse_expiry(source["expiry"]):
        return f"صلاحية الدفعة {line['lot']} في الخطة {line['expiry']} وفي المخزون {source['expiry']}"
    return None


def has_reached_cap(lot_row: dict, destination, context: dict) -> bool:
    """هل سقف الصيدلي هو ما منع سحب حزمة أخرى من هذه الدفعة إلى الوجهة نفسها."""
    cap = find_quantity_cap(context["constraints"])
    return any(line.get("from") == lot_row["site"] and line.get("to") == destination
               and normalize_lot(line.get("lot")) == normalize_lot(lot_row["lot"])
               and is_valid_quantity(line.get("qty")) and line["qty"] + PACK_SIZE > cap
               for line in context["plan"])


def check_fefo(line: dict, context: dict) -> str | None:
    """لا توجد في المصدر دفعة صالحة أقدم صلاحية يمكن أن تُسحب منها حزمة كاملة أخرى."""
    source_expiry = parse_expiry(find_source_row(line, context)["expiry"])
    eligible = list_eligible_rows(context["rows"], context["notice"], context["constraints"],
                                  context["today"])
    for row in eligible:
        if row["site"] != line["from"] or parse_expiry(row["expiry"]) >= source_expiry:
            continue
        left = row["qty"] - sum_planned_quantity(context["plan"], row["site"], row["lot"])
        if left >= PACK_SIZE and not has_reached_cap(row, line["to"], context):
            return f"مخالفة FEFO: الدفعة {row['lot']} في {row['site']} أقدم صلاحية وما زال فيها مخزون"
    return None


def check_source_not_drained(line: dict, context: dict) -> str | None:
    """مجموع أسطر الخطة من المصدر لا يستهلك احتياطيه (المستودع حده الأدنى، والفرع أيام التغطية)."""
    site = line["from"]
    rows, notice, today = context["rows"], context["notice"], context["today"]
    total = calculate_transferable_totals(rows, notice, today).get(site, 0)
    demand = collect_daily_demand(rows, notice).get(site, 0)
    surplus = calculate_site_surplus(site, total, demand)
    planned = sum_planned_quantity(context["plan"], site)
    if planned <= surplus:
        return None
    reserve = WAREHOUSE_MIN_RESERVE if site == WAREHOUSE_SITE else THRESHOLD_DAYS * demand
    return f"الخطة تستنفد احتياطي {site} (المطلوب نقله {planned} والمتاح {max(surplus, 0)} فوق احتياطي {reserve})"


def check_constraints(line: dict, context: dict) -> str | None:
    """السطر يحترم القيود المنظمة (exclude_source وexclude_lot وmax_qty)."""
    if is_lot_excluded(find_source_row(line, context), context["constraints"]):
        return f"قيد مرفوض يمنع استخدام {line['from']} أو الدفعة {line['lot']} مصدراً"
    if line["qty"] > find_quantity_cap(context["constraints"]):
        return f"الكمية تتجاوز سقف القيد max_qty ({find_quantity_cap(context['constraints'])})"
    return None


# الفحوص بالترتيب: أول فحص يفشل يحدد السبب
LINE_CHECKS = (check_quantity, check_different_sites, check_known_sites, check_source_holds_lot,
               check_same_product, check_lot_not_recalled, check_shelf_life, check_fefo,
               check_source_not_drained, check_constraints)


def find_invalid_reason(line: dict, context: dict) -> str | None:
    """سبب أول فحص يفشل لسطر واحد، أو None إن صلح."""
    for check in LINE_CHECKS:
        reason = check(line, context)
        if reason:
            return reason
    return None


def validate_plan_lines(plan: list, rows: list, notice: dict, constraints: list,
                        today: date, suspended: list = None) -> list:
    """نتيجة كل سطر بترتيب الخطة: [{line_id, valid, invalid_reason}]."""
    context = {"plan": plan, "rows": mark_suspended_rows(rows, suspended), "notice": notice,
               "constraints": constraints or [], "today": today}
    results = []
    for number, line in enumerate(plan, start=1):
        reason = find_invalid_reason(line, context)
        results.append({"line_id": line.get("line_id", f"L{number}"),
                        "valid": reason is None, "invalid_reason": reason})
    return results
