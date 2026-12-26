"""بناء خطة النقل بقواعد صافية (بدون I/O): الاحتياج ثم المصادر بـ FEFO ثم التوزيع."""
import math
from datetime import date, datetime

from backend.agent.notice_parser import normalize_lot
from backend.agent.product_text import canonical, is_same_name, strength_key

# قواعد الصيدلية (قرار المستخدم)
THRESHOLD_DAYS = 5
TARGET_DAYS = 7
MIN_SHELF_LIFE_MONTHS = 3
PACK_SIZE = 10
WAREHOUSE_SITE = "Warehouse"
WAREHOUSE_MIN_RESERVE = 20

# أنواع القيود المنظمة
EXCLUDE_SOURCE = "exclude_source"
EXCLUDE_LOT = "exclude_lot"
MAX_QTY = "max_qty"
CONSTRAINT_TYPES = (EXCLUDE_SOURCE, EXCLUDE_LOT, MAX_QTY)

# صيغ الصلاحية المقبولة (الشهر وحده يعني أول الشهر)
EXPIRY_FORMATS = ("%Y-%m", "%Y-%m-%d", "%Y/%m", "%m/%Y")


def normalize_text(value) -> str:
    """يوحد النص: مسافات مفردة وأحرف صغيرة (القيمة الفارغة تصبح نصاً فارغاً)."""
    return " ".join(str(value or "").split()).casefold()


def parse_expiry(text) -> date | None:
    """يحول YYYY-MM أو YYYY-MM-DD أو YYYY/MM أو MM/YYYY إلى تاريخ، وغير المفهوم None."""
    for date_format in EXPIRY_FORMATS:
        try:
            return datetime.strptime(str(text), date_format).date()
        except ValueError:
            continue
    return None


def is_same_product(row: dict, notice: dict) -> bool:
    """المستحضر نفسه: الاسم والتركيز والشكل متطابقة بعد توحيدها، بنفس قواعد find_matches."""
    return (is_same_name(row.get("product"), notice.get("product"))
            and strength_key(row.get("strength")) == strength_key(notice.get("strength"))
            and canonical(row.get("form")) == canonical(notice.get("form")))


def mark_suspended_rows(rows: list, suspended: list) -> list:
    """نسخ من الصفوف يوسم فيها suspended كل صف (موقع، دفعة) أكده الإنسان في الموافقة 1.

    lot_suspended: الدفعة نفسها معلقة في أي موقع. رقم الدفعة تشغيلة واحدة، فلا نعوّض فرعاً بما علّقناه عنده."""
    pairs = {(normalize_text(item["site"]), normalize_lot(item["lot"])) for item in suspended or []}
    lots = {lot for _site, lot in pairs}
    return [{**row, "suspended": (normalize_text(row["site"]), normalize_lot(row["lot"])) in pairs,
             "lot_suspended": normalize_lot(row["lot"]) in lots}
            for row in rows]


def is_recalled_lot(row: dict, notice: dict) -> bool:
    """هل الصف معلق: دفعته مسحوبة في البلاغ أو وسمه الإنسان suspended."""
    return bool(row.get("suspended")) or normalize_lot(row["lot"]) in notice["lots_normalized"]


def is_held_lot(row: dict, notice: dict) -> bool:
    """دفعة معلقة في موقع آخر، أو مذكورة في البلاغ ولم يُحسم وضعها: لا تكون مصدراً لبديل، ولا تُحسب معلقة هنا."""
    return bool(row.get("lot_suspended")) or normalize_lot(row["lot"]) in notice.get("held_lots", ())


def has_enough_shelf_life(row: dict, today: date) -> bool:
    """هل تبقى للصلاحية MIN_SHELF_LIFE_MONTHS شهور على الأقل (غير المفهوم يُستبعد)."""
    expiry = parse_expiry(row["expiry"])
    if expiry is None:
        return False
    months = (expiry.year - today.year) * 12 + expiry.month - today.month
    if expiry.day < today.day:
        months -= 1
    return months >= MIN_SHELF_LIFE_MONTHS


def find_nearest_expiry(rows: list) -> dict:
    """الصف الأقرب صلاحية، وغير المفهومة تعد الأقرب لأننا لا نستطيع إثبات عكسها."""
    return min(rows, key=lambda row: parse_expiry(row["expiry"]) or date.min)


def list_usable_rows(rows: list, notice: dict, today: date) -> list:
    """الصفوف الصالحة للصرف أو النقل: المستحضر نفسه، دفعة غير مسحوبة، صلاحية كافية."""
    return [row for row in rows
            if is_same_product(row, notice) and not is_recalled_lot(row, notice)
            and has_enough_shelf_life(row, today)]


def calculate_usable_quantities(rows: list, notice: dict, today: date) -> dict:
    """الكمية الصالحة لكل موقع."""
    totals = {}
    for row in list_usable_rows(rows, notice, today):
        totals[row["site"]] = totals.get(row["site"], 0) + row["qty"]
    return totals


def collect_daily_demand(rows: list, notice: dict) -> dict:
    """الاستهلاك اليومي لكل موقع من صفوف المستحضر نفسه."""
    demand = {}
    for row in rows:
        if is_same_product(row, notice):
            demand[row["site"]] = max(demand.get(row["site"], 0), row.get("daily_demand") or 0)
    return demand


def find_sites_in_need(rows: list, notice: dict, today: date) -> list:
    """الفروع التي تغطيتها أقل من الحد، الأكثر استعجالاً أولاً."""
    usable = calculate_usable_quantities(rows, notice, today)
    needs = []
    for site, demand in collect_daily_demand(rows, notice).items():
        quantity = usable.get(site, 0)
        if site == WAREHOUSE_SITE or demand <= 0 or quantity / demand >= THRESHOLD_DAYS:
            continue
        needs.append({"site": site, "days": quantity / demand, "daily_demand": demand,
                      "need": TARGET_DAYS * demand - quantity})
    return sorted(needs, key=lambda need: need["days"])


def calculate_site_surplus(site: str, usable_total: int, demand: float) -> int:
    """الفائض القابل للنقل: المستودع فوق احتياطيه، والفرع فوق حد التغطية."""
    if site == WAREHOUSE_SITE:
        return usable_total - WAREHOUSE_MIN_RESERVE
    return usable_total - THRESHOLD_DAYS * demand


def is_lot_excluded(row: dict, constraints: list) -> bool:
    """هل يمنع قيد exclude_source أو exclude_lot اتخاذ هذا السطر مصدراً."""
    for constraint in constraints:
        if (constraint["type"] == EXCLUDE_SOURCE
                and normalize_text(constraint["value"]) == normalize_text(row["site"])):
            return True
        if (constraint["type"] == EXCLUDE_LOT
                and normalize_lot(constraint["value"]) == normalize_lot(row["lot"])):
            return True
    return False


def list_eligible_rows(rows: list, notice: dict, constraints: list, today: date) -> list:
    """الدفعات الصالحة لتكون مصدراً: صف واحد لكل (موقع، دفعة)، صالحة للصرف وغير ممنوعة بقيد.

    رقم الدفعة تشغيلة واحدة بصلاحية واحدة. إن اختلفت بين الصفوف نعتمد الأقرب، وغير المفهومة تستبعد الدفعة."""
    lots = {}
    for row in rows:
        if (is_same_product(row, notice) and not is_recalled_lot(row, notice)
                and not is_held_lot(row, notice) and not is_lot_excluded(row, constraints)):
            lots.setdefault((row["site"], normalize_lot(row["lot"])), []).append(row)
    return [{**find_nearest_expiry(lot_rows), "qty": sum(row["qty"] for row in lot_rows)}
            for lot_rows in lots.values()
            if has_enough_shelf_life(find_nearest_expiry(lot_rows), today)]


def calculate_transferable_totals(rows: list, notice: dict, today: date) -> dict:
    """ما يستطيع كل موقع صرفه أو نقله فعلاً، ومنه وحده يُحسب احتياطيه.

    دفعة معلقة في موقع آخر أو متضاربة الصلاحية لا تُحسب: لو حسبناها لأخرجنا آخر علب يقدر الموقع يصرفها."""
    totals = {}
    for row in list_eligible_rows(rows, notice, [], today):
        totals[row["site"]] = totals.get(row["site"], 0) + row["qty"]
    return totals


def distribute_surplus_by_expiry(site_rows: list, surplus: float) -> list:
    """يوزع فائض الموقع على دفعاته بترتيب الأقدم صلاحية أولاً."""
    sources = []
    for row in sorted(site_rows, key=lambda item: parse_expiry(item["expiry"])):
        if surplus <= 0:
            break
        share = min(row["qty"], surplus)
        if share <= 0:
            continue  # دفعة فارغة لا تحجب ما بعدها
        sources.append({"site": row["site"], "lot": row["lot"], "expiry": row["expiry"],
                        "surplus": share})
        surplus -= share
    return sources


def find_quantity_cap(constraints: list) -> float:
    """أصغر سقف max_qty لكمية سطر النقل (بلا قيد: لا سقف)."""
    caps = [constraint["value"] for constraint in constraints if constraint["type"] == MAX_QTY]
    return min(caps) if caps else float("inf")


def find_eligible_sources(rows: list, notice: dict, constraints: list, today: date) -> list:
    """مصادر النقل لكل (موقع، دفعة) بعد الفائض والقيود؛ الفرع المحتاج لا يكون مصدراً."""
    eligible_rows = list_eligible_rows(rows, notice, constraints, today)
    totals = calculate_transferable_totals(rows, notice, today)
    demand = collect_daily_demand(rows, notice)
    sites_in_need = {need["site"] for need in find_sites_in_need(rows, notice, today)}
    sources = []
    for site, total in totals.items():
        surplus = calculate_site_surplus(site, total, demand.get(site, 0))
        if site in sites_in_need or surplus <= 0:
            continue
        site_rows = [row for row in eligible_rows if row["site"] == site]
        sources.extend(distribute_surplus_by_expiry(site_rows, surplus))
    return sources


def describe_sources(rows: list, notice: dict, today: date) -> list:
    """ما يملكه كل موقع غير محتاج من المستحضر الصالح، وما يجب أن يبقى عنده، وما يمكن نقله.

    للشاشة فقط: يشرح للصيدلي لماذا كمية السطر بهذا الحجم. لا يغير التوزيع.
    """
    totals = calculate_transferable_totals(rows, notice, today)
    demand = collect_daily_demand(rows, notice)
    sites_in_need = {need["site"] for need in find_sites_in_need(rows, notice, today)}
    sources = []
    for site, total in sorted(totals.items()):
        if site in sites_in_need:
            continue
        keep = total - calculate_site_surplus(site, total, demand.get(site, 0))
        sources.append({"site": site, "stock": total, "keep": round(keep, 1),
                        "movable": max(0, int(total - keep) // PACK_SIZE * PACK_SIZE)})
    return sources


def sort_sources_fefo(sources: list) -> list:
    """الأقدم صلاحية أولاً، وعند التعادل المستودع ثم الفائض الأكبر."""
    return sorted(sources, key=lambda source: (parse_expiry(source["expiry"]),
                                               source["site"] != WAREHOUSE_SITE,
                                               -source["surplus"]))


def describe_reason(need: dict, source: dict) -> str:
    """جملة سبب قصيرة يصنعها الكود لسطر النقل."""
    return (f"{need['site']} ينفد بعد {need['days']:.1f} يوم؛ "
            f"أقرب صلاحية متاحة من {source['site']}")


def allocate_for_need(need: dict, sources: list, quantity_cap: float) -> tuple:
    """يغطي احتياج فرع واحد من المصادر بالترتيب. يعيد (الأسطر, المتبقي من الاحتياج)."""
    lines = []
    left = need["need"]
    for source in sources:
        quantity = int(min(left, source["surplus"], quantity_cap) // PACK_SIZE * PACK_SIZE)
        if quantity <= 0:
            continue
        source["surplus"] -= quantity
        left -= quantity
        lines.append({"from": source["site"], "to": need["site"], "lot": source["lot"],
                      "qty": quantity, "expiry": source["expiry"],
                      "reason": describe_reason(need, source)})
    return lines, left


def allocate_transfers(needs: list, sources: list, quantity_cap: float = float("inf")) -> tuple:
    """يوزع المصادر على الاحتياجات بالترتيب. يعيد (الأسطر, الفروع غير المغطاة).

    نقص أقل من حزمة كاملة لا يُنقل، لكنه يُعلن إن بقي الفرع تحت حد التغطية."""
    remaining = [dict(source) for source in sources]
    lines, uncovered = [], []
    for need in needs:
        need_lines, left = allocate_for_need(need, remaining, quantity_cap)
        lines.extend(need_lines)
        still_short = left > (TARGET_DAYS - THRESHOLD_DAYS) * need.get("daily_demand", 0)
        if left >= PACK_SIZE or still_short:
            uncovered.append({"site": need["site"], "missing_qty": math.ceil(left)})
    return lines, uncovered


def build_plan(rows: list, notice: dict, constraints: list, today: date,
               suspended: list = None) -> dict:
    """الخطة الكاملة: {"lines": [...], "uncovered": [{site, missing_qty}], "sources": [...]}.

    sources: مخزون كل مصدر وحدّه الأدنى وما يمكن نقله (لشرح الكميات للصيدلي).

    suspended: [{site, lot}] أسطر أكدها الإنسان فتعد معلقة كالدفعات المسحوبة.
    """
    rows = mark_suspended_rows(rows, suspended)
    needs = find_sites_in_need(rows, notice, today)
    sources = sort_sources_fefo(find_eligible_sources(rows, notice, constraints, today))
    lines, uncovered = allocate_transfers(needs, sources, find_quantity_cap(constraints))
    numbered = [{"line_id": f"L{number}", **line} for number, line in enumerate(lines, start=1)]
    return {"lines": numbered, "uncovered": uncovered,
            "sources": describe_sources(rows, notice, today)}
