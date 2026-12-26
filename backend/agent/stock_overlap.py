"""قضيتان مفتوحتان قد تنقلان العلب نفسها: الخطة تقرأ ملف المخزون، والملف لا يعرف نقلاً لم يصل بعد."""
from backend.agent.notice_parser import normalize_lot

# خطة اعتُمد نقلها ولم تُغلق قضيتها، أو خطة أخرى تنتظر الموافقة الآن
HOLDING_STATES = ("awaiting_plan_approval", "executing", "awaiting_receipt")


def _outgoing(case: dict) -> dict:
    """{(الموقع، الدفعة): (رقم الدفعة كما كُتب، مجموع الكمية)} لكل ما تخرجه القضية، ومعه الجولات السابقة."""
    totals = {}
    plans = [case.get("plan") or []] + [item.get("plan") or [] for item in case.get("receipt_rounds") or []]
    for line in (line for plan in plans for line in plan):
        key = (line["from"], normalize_lot(line["lot"]))
        lot, quantity = totals.get(key, (line["lot"], 0))
        totals[key] = (lot, quantity + line["qty"])
    return totals


def find_stock_overlap(case: dict, all_cases: list) -> list:
    """[{case_id, state, site, lot, qty}]: قضايا مفتوحة أخرى تسحب من نفس الموقع ونفس الدفعة. للتنبيه، والصيدلي يقرر."""
    if case.get("state") != "awaiting_plan_approval":
        return []
    mine = _outgoing({"plan": case.get("plan")})
    overlap = []
    for other in all_cases:
        if other.get("case_id") == case.get("case_id") or other.get("state") not in HOLDING_STATES:
            continue
        for (site, lot_key), (lot, quantity) in _outgoing(other).items():
            if (site, lot_key) in mine:
                overlap.append({"case_id": other["case_id"], "state": other["state"],
                                "site": site, "lot": lot, "qty": quantity})
    return overlap
