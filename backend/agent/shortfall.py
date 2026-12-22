"""نقص الاستلام: الصيدلي يعتمد الكمية السليمة، ثم يختار خطة تعويض أو إغلاقاً مع نقص مسجل.

كل الحساب هنا بالكود بلا Claude: الاحتياج معروف (الناقص نفسه)، والمصادر بنفس قواعد المخطط
والمدقق. ملفات المخزون لا تتغير بالنقل، فنضيف أثر الجولات السابقة عليها في الذاكرة فقط.
"""
import copy
import math
from datetime import timedelta

from backend.agent import case_store
from backend.agent.alert_guard import build_alert_arguments, list_alerted_sites, list_plan_destinations
from backend.agent.alert_sender import build_alert_facts, deliver
from backend.agent.case_lifecycle import apply_transition, log_case_event, read_inventory_hash
from backend.agent.explanations import build_plan_explanations
from backend.agent.inventory_source import get_inventory_rows
from backend.agent.notice_parser import normalize_lot
from backend.agent.plan_builder import (
    THRESHOLD_DAYS,
    allocate_transfers,
    find_eligible_sources,
    find_quantity_cap,
    is_same_product,
    mark_suspended_rows,
    sort_sources_fefo,
)
from backend.agent.plan_validator import validate_plan_lines
from backend.agent.tool_registry import list_suspended_rows, planning_notice, read_case_date

# ما يخص جولة نقل واحدة: يُحفظ عند بدء التعويض، ويرجع كما هو إن أُلغي
ROUND_KEYS = ("plan", "plan_revision", "impact", "uncovered", "validation", "plan_sources", "plan_review",
              "previous_plan", "previous_plan_revision", "alerts", "received_sites", "accepted_qty",
              "receipt_issues", "explanations", "summaries", "snapshot_hash", "validated_hash", "approved_hash",
              "constraints")


def _expected(plan: list, site: str) -> int:
    return sum(line["qty"] for line in plan if line.get("to") == site)


def _accepted(round_data: dict, site: str) -> int:
    """العلب السليمة التي اعتُمدت لفرع في جولة: العدد المعتمد، أو كامل المطلوب إن أكد الفرع الاستلام."""
    if site not in (round_data.get("received_sites") or []):
        return 0
    return (round_data.get("accepted_qty") or {}).get(site, _expected(round_data["plan"], site))


def list_shortfalls(case: dict) -> list:
    """[{site, missing_qty}] للفروع التي حُسم استلامها وبقي لها نقص عن الخطة الأصلية."""
    rounds = [*(case.get("receipt_rounds") or []), case]
    first_plan = rounds[0].get("plan") or []
    waiting = {line.get("to") for line in case.get("plan") or []} - set(case.get("received_sites") or [])
    result = []
    for site in sorted({line["to"] for line in first_plan if line.get("to")} - waiting):
        if not any(site in (item.get("received_sites") or []) for item in rounds):
            continue
        missing = _expected(first_plan, site) - sum(_accepted(item, site) for item in rounds)
        if missing > 0:
            result.append({"site": site, "missing_qty": missing})
    return result


def _require_decision(case: dict) -> list:
    """القرار بعد أن تُحسم كل الوجهات فقط. يعيد النقص المفتوح."""
    if case["state"] != "awaiting_receipt":
        raise ValueError(f"action needs state awaiting_receipt, case is in {case['state']}")
    if set(list_plan_destinations(case)) - set(case["received_sites"]):
        raise ValueError("some branches have not been settled yet")
    missing = list_shortfalls(case)
    if not missing:
        raise ValueError("there is no open shortfall")
    return missing


def settle_receipt(case: dict, site: str, accepted_qty: int) -> dict:
    """الصيدلي يعتمد عدد العلب السليمة لفرع سجّل مشكلة. لا يُغلق القضية: النقص يحتاج قراراً."""
    if case["state"] != "awaiting_receipt":
        raise ValueError(f"action needs state awaiting_receipt, case is in {case['state']}")
    expected = _expected(case["plan"], site)
    if not expected:
        raise ValueError(f"{site} is not a destination of the plan")
    if site in case["received_sites"]:
        raise ValueError(f"{site} already confirmed full receipt")
    if not any(issue.get("site") == site for issue in case.get("receipt_issues") or []):
        raise ValueError(f"{site} has not reported an issue")
    if isinstance(accepted_qty, bool) or not isinstance(accepted_qty, int) or not 0 <= accepted_qty < expected:
        raise ValueError(f"accepted_qty must be a whole number from 0 to {expected - 1}")
    case.setdefault("accepted_qty", {})[site] = accepted_qty
    case["received_sites"].append(site)
    log_case_event(case, "user", "receipt_settled", f"{site}: {accepted_qty}/{expected}")
    case_store.save_case(case)
    return case


def close_with_shortage(case: dict) -> dict:
    """إغلاق صريح مع نقص معلوم: السبب مختلف عن done حتى لا يظهر كاستلام كامل."""
    missing = _require_decision(case)
    case["close_reason"] = "done_with_shortage"
    details = "، ".join(f"{item['site']}: {item['missing_qty']}" for item in missing)
    apply_transition(case, "closed", "user", f"closed with shortage ({details})")
    return case


def rows_after_rounds(case: dict, rounds: list) -> list:
    """المخزون بعد الجولات السابقة: المصدر نقص بما أُرسل، والوجهة زادت بما اعتُمد سليماً فقط."""
    notice = planning_notice(case)
    rows = [dict(row) for row in get_inventory_rows()]

    def find_rows(site, lot):
        return [row for row in rows if row["site"] == site and is_same_product(row, notice)
                and normalize_lot(row["lot"]) == normalize_lot(lot)]

    for item in rounds:
        left = {site: _accepted(item, site) for site in {line["to"] for line in item["plan"]}}
        for line in item["plan"]:
            sources, to_take = find_rows(line["from"], line["lot"]), line["qty"]
            for source in sources:  # نفس الدفعة قد تكون على أكثر من صف
                taken = min(source["qty"], to_take)
                source["qty"] -= taken
                to_take -= taken
            if to_take:  # المخزون لا يكفي ما أُرسل: لا نخفي الفرق، نوقف التعويض
                raise ValueError("inventory changed since the plan was approved")
            arrived = min(line["qty"], left[line["to"]])
            left[line["to"]] -= arrived
            targets = find_rows(line["to"], line["lot"])
            if targets:
                targets[0]["qty"] += arrived
            elif arrived:
                demand = max((row.get("daily_demand") or 0 for row in rows
                              if row["site"] == line["to"] and is_same_product(row, notice)), default=0)
                rows.append({**sources[0], "site": line["to"], "qty": arrived, "daily_demand": demand})
    return rows


def _impact_after_rounds(case: dict, base_impact: list, rounds: list) -> list:
    """أيام التغطية الحالية: المتاح بعد التعليق ± ما نُقل واعتُمد في الجولات السابقة."""
    today = read_case_date(case)
    result = []
    for item in base_impact:
        site = item["site"]
        shipped = sum(line["qty"] for data in rounds for line in data["plan"] if line["from"] == site)
        available = max(0, item["available"] - shipped + sum(_accepted(data, site) for data in rounds))
        demand = item.get("daily_demand")
        days = available / demand if demand else None
        result.append({**item, "available": available,
                       "days_cover": round(days, 1) if days is not None else None,
                       "below_threshold": days < THRESHOLD_DAYS if days is not None else None,
                       "shortage_date": (today + timedelta(days=math.ceil(days))).isoformat()
                       if days is not None else None})
    return result


def _build_lines(case: dict, rounds: list, missing: list, constraints: list) -> dict:
    """أسطر التعويض: الناقص فقط، من فائض المصادر بـ FEFO، ثم فحص كل سطر بقواعد المدقق نفسها."""
    notice, today, suspended = planning_notice(case), read_case_date(case), list_suspended_rows(case)
    rows = rows_after_rounds(case, rounds)
    marked = mark_suspended_rows(rows, suspended)
    short_sites = {item["site"] for item in missing}
    # فرع وصله بديل في جولة سابقة لا يصير مصدراً: لا نسحب منه ما أرسلناه إليه قبل قليل
    past_destinations = {line["to"] for data in rounds for line in data["plan"]}
    cover = {item["site"]: item.get("days_cover") or 0
             for item in _impact_after_rounds(case, rounds[0]["impact"] or [], rounds)}
    needs = sorted(({"site": item["site"], "need": item["missing_qty"], "days": cover.get(item["site"], 0)}
                    for item in missing), key=lambda need: need["days"])  # الأقل تغطية أولاً
    sources = sort_sources_fefo([source for source in find_eligible_sources(marked, notice, constraints, today)
                                 if source["site"] not in past_destinations])
    lines, _ = allocate_transfers(needs, sources, find_quantity_cap(constraints))
    if not lines:
        raise ValueError("no eligible source can cover a full pack of the shortfall")
    lines = [{"line_id": f"L{number}", **line, "reason": f"تعويض نقص الاستلام في {line['to']}"}
             for number, line in enumerate(lines, start=1)]
    validation = validate_plan_lines(lines, rows, notice, constraints, today, suspended)
    if not all(item["valid"] for item in validation):
        raise ValueError("the compensation plan did not pass the plan checks")
    planned = {site: _expected(lines, site) for site in short_sites}
    # عجز الخطة الأصلية يبقى ظاهراً، ومعه ما لم تغطه خطة التعويض
    left = {item["site"]: item["missing_qty"] for item in rounds[0].get("uncovered") or []}
    for item in missing:
        left[item["site"]] = left.get(item["site"], 0) + item["missing_qty"] - planned[item["site"]]
    uncovered = [{"site": site, "missing_qty": quantity} for site, quantity in left.items() if quantity > 0]
    return {"plan": lines, "validation": validation, "uncovered": uncovered, "rows": rows}


def _show_plan(case: dict, built: dict, inventory_hash: str) -> None:
    """يضع خطة التعويض في القضية بنسخة جديدة، فتموت أي موافقة على نسخة أقدم."""
    case["plan"], case["validation"], case["uncovered"] = built["plan"], built["validation"], built["uncovered"]
    case["plan_revision"] = case.get("plan_revision", 0) + 1
    case["snapshot_hash"] = case["validated_hash"] = inventory_hash
    case["approved_hash"] = None
    case["phone_approval"] = None  # إشعار هاتف عن الخطة السابقة لا يعتمد هذه الخطة
    case["explanations"] = {**(case.get("explanations") or {}),
                            "plan": build_plan_explanations(case, built["rows"], read_case_date(case))}


def start_compensation(case: dict) -> dict:
    """يبني خطة تعويض للناقص ويعرضها للموافقة. لا يتحرك شيء قبل موافقة الصيدلي."""
    missing = _require_decision(case)
    inventory_hash = read_inventory_hash(case)
    if inventory_hash != case.get("approved_hash"):
        # الملف الجديد قد يشمل ما نُقل أصلاً، فإضافة أثر النقل فوقه تعدّه مرتين
        raise ValueError("inventory changed since the plan was approved")
    current = copy.deepcopy({key: case.get(key) for key in ROUND_KEYS})
    rounds = [*(case.get("receipt_rounds") or []), current]
    built = _build_lines(case, rounds, missing, case["constraints"])  # يفشل قبل أي تعديل على القضية
    case["receipt_rounds"] = rounds
    case["compensation"] = {"missing": missing}
    case.update({"alerts": [], "received_sites": [], "accepted_qty": {}, "receipt_issues": [],
                 "plan_review": None, "plan_sources": [], "previous_plan": None, "previous_plan_revision": None,
                 "impact": _impact_after_rounds(case, rounds[0]["impact"] or [], rounds)})
    case["summaries"] = {**(case.get("summaries") or {}),
                         "planning": "خطة تعويض بناها النظام للكمية الناقصة فقط، بنفس قواعد خطة النقل. بانتظار موافقتك."}
    _show_plan(case, built, inventory_hash)
    apply_transition(case, "awaiting_plan_approval", "user", "compensation plan requested for the shortfall")
    return case


def drop_constraint(case: dict, index: int) -> None:
    """قيد من الخطة الأصلية قد يمنع التعويض: الصيدلي يزيله وهو يقرر في النقص، بلا إعادة بناء."""
    _require_decision(case)
    removed = case["constraints"].pop(index)
    log_case_event(case, "user", "constraint_removed", str(removed))
    case_store.save_case(case)


def rebuild_compensation(case: dict, constraints: list) -> None:
    """يعيد بناء خطة التعويض بقيود جديدة. بلا مصدر مؤهل يرفع ValueError وتبقى الخطة كما هي."""
    inventory_hash = read_inventory_hash(case)
    if inventory_hash != case.get("validated_hash"):
        raise ValueError("inventory changed since the plan was approved")
    old_plan, old_revision = case["plan"], case["plan_revision"]
    built = _build_lines(case, case["receipt_rounds"], case["compensation"]["missing"], constraints)
    case["constraints"] = constraints
    _show_plan(case, built, inventory_hash)
    case["previous_plan"], case["previous_plan_revision"] = old_plan, old_revision
    log_case_event(case, "user", "compensation_rebuilt", f"constraints: {constraints}")
    case_store.save_case(case)


def cancel_compensation(case: dict, actor: str, reason: str) -> dict:
    """يرجع لقرار النقص كما كان. رقم النسخة لا يرجع للخلف حتى لا تُقبل موافقة أو رابط قديم."""
    if not case.get("compensation"):
        raise ValueError("there is no compensation plan")
    if case["state"] not in ("awaiting_plan_approval", "executing") or case["alerts"]:
        raise ValueError("the compensation plan is already being carried out")
    revision = case["plan_revision"]
    case.update(case["receipt_rounds"].pop())
    case["plan_revision"] = revision + 1  # رابط الشحنة الملغاة يموت معها
    case["compensation"] = None
    apply_transition(case, "awaiting_receipt", actor, f"compensation plan cancelled: {reason}")
    return case


def approve_compensation(case: dict) -> dict:
    """موافقة الصيدلي على خطة التعويض، مربوطة ببصمة المخزون كأي خطة."""
    current_hash = read_inventory_hash(case)
    if current_hash != case.get("validated_hash"):
        return cancel_compensation(case, "user", "inventory changed")
    case["approved_hash"] = current_hash
    apply_transition(case, "executing", "user", "compensation plan approved")
    return case


def send_compensation_alerts(case: dict) -> None:
    """يرسل تنبيهات التعويض بنص يبنيه الكود، ثم ينتظر الاستلام. الاستئناف لا يكرر تنبيهاً أُرسل."""
    if not case["alerts"] and read_inventory_hash(case) != case["approved_hash"]:
        cancel_compensation(case, "agent", "inventory changed")
        return
    for site in list_plan_destinations(case):
        if site in list_alerted_sites(case):
            continue
        arguments = build_alert_arguments(case, {
            "site": site, "subject": f"RecallCraft {case['case_id']}: شحنة تعويض النقص",
            "body": "اعتمد الصيدلي شحنة إضافية لتعويض النقص الذي سجّلتموه. طابقوا الشحنة ثم أكّدوا الاستلام.\n\n"
                    + build_alert_facts(case, site)})
        # نسجل المحاولة قبل الإرسال: انقطاع بعد خروج الإيميل يظهر «غير مؤكد» ولا يرسله مرتين
        alert = {**arguments, "status": "queued", "error": "unconfirmed"}
        case["alerts"].append(alert)
        case_store.save_case(case)
        result = deliver(case, arguments)
        alert.pop("error")
        alert.update(result)
        log_case_event(case, "agent", "alert_by_code", f"{site}: {result['status']}")
        case_store.save_case(case)
    apply_transition(case, "awaiting_receipt", "agent", "compensation alerts sent")
