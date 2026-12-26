"""أدوات العضو 2: find_matches و compute_impact و inventory_snapshot_hash و log_event."""
import hashlib
import json
import csv
import re
import math
import sqlite3
from contextlib import closing
from datetime import date, datetime, timedelta
from difflib import SequenceMatcher
from pathlib import Path

from backend.agent.arabic_terms import KNOWN_DRUGS, has_arabic, translate_drug
from backend.agent.notice_parser import normalize_lot as shared_normalize_lot
from backend.agent.plan_builder import THRESHOLD_DAYS, has_enough_shelf_life
from backend.agent.product_text import canonical, is_strength_with_extra, strength_key
from backend.agent.drug_names import find_added, mentions, rxcui_of, us_names

INVENTORY_DIR = Path(__file__).resolve().parent / "inventory"
AUDIT_DB = Path(__file__).resolve().parent / "audit.sqlite3"

NEAR_SPELLING_RATIO = 0.85
IDENTITY_FIELDS = ("product", "strength", "form")


def _normalize_text(value: str) -> str:
    return " ".join(value.casefold().split())


def _normalize_lot(value: str) -> str:
    # نفس دالة المحلل: b/204 و B–204 و B 204 كلها B204
    return shared_normalize_lot(value)


def _name_pairs() -> dict:
    return {canonical(name): canonical(us_name) for name, us_name in us_names().items()}


def _known_name(value: str) -> str:
    """اسم المادة وحده بالإنجليزية (بلا تركيز أو شكل) إن كان في القاموس أو في أزواج INN، وإلا نص فارغ."""
    name = canonical(translate_drug(value))
    name = re.sub(r"\d+(?:\.\d+)?(?:mcg|mg|g|ml)|capsules?|tablets?|syrup|suspension", "", name)
    pairs = _name_pairs()
    return name if name in KNOWN_DRUGS or name in pairs or name in pairs.values() else ""


def _compare_known_names(notice_name: str, row_name: str):
    """(ok, detail) لاسم عربي معروف أو اسم أمريكي مقابل INN، أو None إن لم يكن لدينا جواب.

    الاسم الأمريكي هو المفتاح: اسمان لهما المقابل نفسه دواء واحد، والصيدلي يؤكد الصف."""
    pairs, known, row = _name_pairs(), _known_name(notice_name), canonical(row_name)
    row_us = pairs.get(row, row)
    code = rxcui_of(" ".join(str(row_name or "").lower().split()))
    source = f" (RxNorm {code})" if code else ""
    added = canonical(find_added(notice_name))
    if added and pairs.get(added, added) == row_us:
        return None, f"product: {notice_name} هو {row_name} حسب إضافة الصيدلي للقاموس{source}، أكّد الصف"
    if known:
        if pairs.get(known, known) == row_us:
            if known == row and not has_arabic(notice_name):
                return None  # الاسم نفسه: الفحص العادي يكفي
            return None, f"product: {notice_name} هو {row_name} في قاموس الأسماء{source}، أكّد الصف"
        if has_arabic(notice_name) and row in KNOWN_DRUGS:
            return False, f"product: {notice_name} هو {known}، والمخزون {row_name}"
        return None
    # «Acetaminophen Tablets, USP»: المرادف كلمة كاملة ومعه كلام آخر
    text = translate_drug(notice_name)
    for name, us_name in us_names().items():
        if canonical(us_name) == row_us and any(canonical(item) != row and mentions(item, text) for item in (name, us_name)):
            return None, f"product: {notice_name} يذكر مرادف {row_name}{source}، أكّد الصف"
    return None


def _digits(value: str) -> str:
    return "".join(ch for ch in value if ch.isdigit())


# حروف وأرقام تتشابه بالعين: O/0، I وL/1، Z/2، S/5، G/6، B/8. من يكتب من ورقة ممسوحة يخلط بينها
LOOKALIKES = str.maketrans("OILZSGB", "0112568")


def _looks_like_lot(notice_lot: str, row_lot: str) -> bool:
    """الفرق حرف مكان رقم يشبهه (8-204 وB-204). تشابه فقط: الصيدلي يقرر، ولا يصير تطابقاً."""
    return notice_lot.translate(LOOKALIKES) == row_lot.translate(LOOKALIKES)


def _is_near_lot(notice_lot: str, row_lot: str) -> bool:
    """نفس الرقم مع فرق في الكتابة: حرف ناقص («B203, 204»)، أو أصفار زائدة (B-0204)، أو نقطة وشرطة سفلية.

    قد تكون الدفعة نفسها، فالصيدلي يقرر بدل أن نستبعد الصف بصمت."""
    parts = []
    for lot in (notice_lot, row_lot):
        match = re.fullmatch(r"([A-Z]*)(\d[A-Z\d]*)", re.sub(r"[\W_]", "", lot))
        if not match:
            return False
        parts.append((match.group(1), match.group(2).replace("O", "0").lstrip("0")))
    (letters, number), (row_letters, row_number) = parts
    return bool(number) and number == row_number and (letters == row_letters or not letters or not row_letters)


REQUIRED_COLUMNS = {"site", "product", "strength", "form", "lot", "qty", "expiry"}
IMPACT_COLUMNS = REQUIRED_COLUMNS | {"daily_demand", "dispensed_before_stop"}


def iter_inventory(required: set = REQUIRED_COLUMNS):
    """(مرجع الصف، الصف) من كل ملفات CSV بالترتيب. مصدر واحد للمطابقة والأثر والتخطيط."""
    files = sorted(INVENTORY_DIR.glob("*.csv"))
    if not files:
        raise FileNotFoundError(f"No inventory CSV files in {INVENTORY_DIR}")
    for path in files:
        with path.open(encoding="utf-8-sig", newline="") as source:
            reader = csv.DictReader(source)
            if not required.issubset(reader.fieldnames or []):
                raise ValueError(f"Missing inventory columns in {path.name}")
            for row in reader:
                yield f"{path.name}:{reader.line_num}", row


def _read_notice_fields(notice: dict) -> tuple:
    """(حقول الهوية موحّدة، الدفعات موحّدة) بعد التحقق من أنواعها."""
    if not isinstance(notice, dict):
        raise ValueError("notice must be a dictionary")
    fields = {}
    for name in IDENTITY_FIELDS:
        value = notice.get(name)
        if value is not None and not isinstance(value, str):
            raise ValueError(f"{name} must be a string or null")
        fields[name] = _normalize_text(value or "")
    lots = notice.get("lots") or []
    if not isinstance(lots, list) or any(not isinstance(lot, str) for lot in lots):
        raise ValueError("lots must be a list of strings")
    return fields, [_normalize_lot(lot) for lot in lots if _normalize_lot(lot)]


def _compare_contained(name: str, row: dict, notice_value: str, normalized: str, contained: str) -> tuple:
    """قيمة المخزون جزء من نص البلاغ: مطابقة إن كان الباقي تركيز الصف وشكله فقط، وإلا يراجعها الصيدلي."""
    remainder = normalized.replace(contained, "", 1)
    # تركيز الصف وشكله داخل الاسم (Amoxicillin 500 mg) ليسا كلمات إضافية
    for extra in (canonical(row["strength"] or ""), canonical(row["form"] or "")):
        remainder = remainder.replace(extra, "", 1) if extra else remainder
    if name == "form" and remainder == canonical(row["form"]):
        remainder = ""  # تكرار الشكل بعد توحيده بالعربية والإنجليزية
    if any(ch.isalnum() for ch in remainder):
        return None, f"{name}: توجد معلومات إضافية بجانب {row[name]}، تحتاج مراجعة"
    return True, f"{name}: {row[name]} موجود في نص البلاغ ({notice_value})"


def _compare_field(name: str, expected: str, notice_value: str, row: dict) -> tuple:
    """(ok, detail) لاسم المستحضر أو تركيزه أو شكله. ok: نعم، لا، أو None = الصيدلي يقرر."""
    actual = _normalize_text(row[name] or "")
    if not expected or not actual:
        return None, f"بيانات {name} ناقصة وتحتاج مراجعة"
    alternatives = [actual]
    if name == "product":
        alternatives.append(_normalize_text(f"{row['product']} {row['strength']} {row['form']}"))
    make_key = strength_key if name == "strength" else canonical
    candidates = [make_key(item) for item in alternatives]
    normalized = make_key(expected)
    if expected in alternatives or normalized in candidates:
        return True, f"{name}: {row[name]} مطابق للبلاغ"
    known = _compare_known_names(notice_value, row[name]) if name == "product" else None
    if known:
        return known
    if name == "strength" and is_strength_with_extra(expected, actual, row["form"]):
        return None, f"strength: {notice_value} مقابل {row[name]}، الرقم نفسه والوحدة أو الوصف يحتاج مراجعة"
    # جرّب الاسم الكامل مع التركيز والشكل قبل الاسم وحده
    contained = next((item for item in reversed(candidates) if item and item in normalized), None)
    if name != "strength" and contained:
        return _compare_contained(name, row, notice_value, normalized, contained)
    if has_arabic(normalized) and not has_arabic(row[name]):
        # عربي لم يُترجم آلياً مقابل إنجليزي: لا نحكم، الإنسان يقرر
        return None, f"{name}: البلاغ بالعربية ({notice_value}) والمخزون {row[name]}، يحتاج مراجعة"
    # الاسم فقط: التركيز القريب كتابةً (100 و1000) جرعة مختلفة
    if name == "product" and max(SequenceMatcher(None, normalized, item).ratio()
                                 for item in candidates) >= NEAR_SPELLING_RATIO:
        return None, f"{name}: {row[name]} قريب من {notice_value} (اختلاف كتابة)، يحتاج مراجعة"
    return False, f"{name}: {row[name]} مختلف عن {notice_value}"


def _compare_lot(lots: list, row: dict) -> tuple:
    """(ok, detail) لرقم الدفعة. التشابه لا يصير تطابقاً ولا استبعاداً صامتاً: الصيدلي يقرر."""
    actual = _normalize_lot(row["lot"] or "")
    if not lots or not actual:
        return None, "رقم الدفعة ناقص ويحتاج مراجعة"
    if actual in lots:
        return True, f"الدفعة {row['lot']} مطابقة بعد توحيد الصيغة"
    if any(_looks_like_lot(lot, actual) for lot in lots):
        return None, f"رقم الدفعة في البلاغ يشبه {row['lot']}، والفرق حرف مكان رقم مثل O و0 أو B و8. أكّد الصف"
    if any(_is_near_lot(lot, actual) for lot in lots):
        return None, f"رقم الدفعة في البلاغ قريب من {row['lot']} مع فرق في الكتابة، أكّد الصف"
    if any(has_arabic(lot) and _digits(lot) and _digits(lot) == _digits(actual) for lot in lots):
        return None, f"رقم الدفعة في البلاغ بحروف عربية، وأرقامه نفس أرقام {row['lot']}"
    return False, f"الدفعة {row['lot']} مختلفة عن دفعات البلاغ"


def _decide(evidence: list) -> str:
    """فحص واحد فاشل يستبعد الصف، وواحد غير مؤكد يحوّله للصيدلي."""
    checks = [item["ok"] for item in evidence]
    if False in checks:
        return "excluded"
    return "review" if None in checks else "matched"


def find_matches(case_id: str, notice: dict) -> list:
    """يقارن حقول البلاغ بصفوف CSV ويعيد قراراً وأدلة لكل صف."""
    fields, lots = _read_notice_fields(notice)
    results = []
    for ref, row in iter_inventory():
        compared = [(name, _compare_field(name, fields[name], notice.get(name), row)) for name in IDENTITY_FIELDS]
        compared.append(("lot", _compare_lot(lots, row)))
        evidence = [{"check": name, "ok": ok, "detail": detail} for name, (ok, detail) in compared]
        results.append({"row_ref": ref, **{name: row[name] for name in ("site", *IDENTITY_FIELDS, "lot")},
                        "qty": int(row["qty"]), "expiry": row["expiry"], "decision": _decide(evidence),
                        "evidence": evidence})
    return results


def _check_impact_input(notice: dict, confirmed_rows: list, rejected_rows: list, today: date) -> None:
    """يرفض مدخلاً ناقصاً أو متناقضاً قبل أي حساب."""
    if not isinstance(today, date) or isinstance(today, datetime):
        raise ValueError("today must be a date")
    if not isinstance(notice, dict) or not all(
        isinstance(notice.get(name), str) and notice[name].strip() for name in IDENTITY_FIELDS
    ) or not notice.get("lots"):
        raise ValueError("A complete notice is required to compute impact")
    for name, refs in (("confirmed_rows", confirmed_rows), ("rejected_rows", rejected_rows)):
        if not isinstance(refs, list) or any(not isinstance(ref, str) for ref in refs):
            raise ValueError(f"{name} must be a list of row references")
        if len(set(refs)) != len(refs):
            raise ValueError(f"{name} contains duplicate references")
    if set(confirmed_rows) & set(rejected_rows):
        raise ValueError("Row references must be unique and have one decision")


def _read_impact_numbers(row: dict, ref: str) -> tuple:
    """(الكمية، الطلب اليومي، المصروف قبل الإيقاف)، وأي رقم سالب أو غير مفهوم يوقف الحساب."""
    try:
        qty, demand, dispensed = int(row["qty"]), float(row["daily_demand"]), int(row["dispensed_before_stop"])
    except (ValueError, TypeError) as exc:
        raise ValueError(f"Invalid inventory numbers at {ref}") from exc
    if qty < 0 or dispensed < 0 or not math.isfinite(demand) or demand < 0:
        raise ValueError(f"Invalid inventory numbers at {ref}")
    return qty, demand, dispensed


def _sum_by_site(by_ref: dict, confirmed: set, rejected: set, today: date) -> dict:
    """لكل موقع: الطلب اليومي، والمتاح بعد التعليق، والمصروف من الدفعة قبل إيقافها."""
    sites = {}
    for ref, row in iter_inventory(IMPACT_COLUMNS):
        matched_row = by_ref.get(ref)
        if matched_row is None:
            raise ValueError("Inventory changed during impact calculation")
        if any(check["ok"] is not True for check in matched_row["evidence"][:3]):
            continue  # مستحضر آخر
        qty, demand, dispensed = _read_impact_numbers(row, ref)
        site = sites.setdefault(row["site"], {"daily_demand": demand, "available": 0, "dispensed_before_stop": 0})
        if site["daily_demand"] != demand:
            raise ValueError(f"Inconsistent daily demand at {row['site']}")
        if ref in confirmed:
            site["dispensed_before_stop"] += dispensed
        elif matched_row["decision"] == "review" and ref not in rejected:
            raise ValueError(f"Unresolved inventory row requires review: {ref}")
        elif matched_row["decision"] != "matched" and has_enough_shelf_life(row, today):
            # الدفعة المسحوبة لا تُحسب متاحة حتى لو لم تُؤكَّد، ولا قصيرة الصلاحية (نفس سياسة المخطط)
            site["available"] += qty
    return sites


def compute_impact(case_id: str, notice: dict = None, confirmed_rows: list = None,
                   rejected_rows: list = None, today: date = None) -> list:
    """احسب أثر الصفوف التي أكدها المسؤول، باستخدام بيانات المخزون الحالية."""
    today = date.today() if today is None else today
    rejected_rows = [] if rejected_rows is None else rejected_rows
    _check_impact_input(notice, confirmed_rows, rejected_rows, today)

    by_ref = {row["row_ref"]: row for row in find_matches(case_id, notice)}
    if any(ref not in by_ref or by_ref[ref]["decision"] == "excluded" for ref in confirmed_rows):
        raise ValueError("confirmed_rows contains an unknown or excluded row")
    if any(ref not in by_ref or by_ref[ref]["decision"] != "review" for ref in rejected_rows):
        raise ValueError("rejected_rows must contain review row references")

    impact = []
    for site_name, values in _sum_by_site(by_ref, set(confirmed_rows), set(rejected_rows), today).items():
        demand = values["daily_demand"]
        coverage = values["available"] / demand if demand else None
        impact.append({
            "site": site_name,
            "daily_demand": demand,
            "available": values["available"],
            "days_cover": round(coverage, 1) if coverage is not None else None,
            "dispensed_before_stop": values["dispensed_before_stop"],
            "below_threshold": coverage < THRESHOLD_DAYS if coverage is not None else None,
            "shortage_date": (today + timedelta(days=math.ceil(coverage))).isoformat()
            if coverage is not None else None,
        })
    return impact


def inventory_snapshot_hash(case_id: str) -> dict:
    """بصمة أسماء ملفات المخزون ومحتوياتها، مشتركة لكل الحالات."""
    files = sorted(INVENTORY_DIR.glob("*.csv"))
    if not files:
        raise FileNotFoundError(f"No inventory CSV files in {INVENTORY_DIR}")
    snapshot = [(path.name, hashlib.sha256(path.read_bytes()).hexdigest()) for path in files]
    text = json.dumps(snapshot, ensure_ascii=False, separators=(",", ":"))
    return {"hash": hashlib.sha256(text.encode("utf-8")).hexdigest()}


def _initialize_audit(connection):
    connection.execute("""CREATE TABLE IF NOT EXISTS audit (
        event_id INTEGER PRIMARY KEY AUTOINCREMENT,
        time TEXT NOT NULL,
        case_id TEXT NOT NULL,
        actor TEXT NOT NULL CHECK(actor IN ('agent', 'user')),
        action TEXT NOT NULL,
        details TEXT NOT NULL
    )""")
    connection.execute("""CREATE TRIGGER IF NOT EXISTS audit_no_update
        BEFORE UPDATE ON audit BEGIN
            SELECT RAISE(ABORT, 'audit is append-only');
        END""")
    connection.execute("""CREATE TRIGGER IF NOT EXISTS audit_no_delete
        BEFORE DELETE ON audit BEGIN
            SELECT RAISE(ABORT, 'audit is append-only');
        END""")


def log_event(case_id: str, actor: str, action: str, details: str) -> dict:
    """أضف حدثاً دائماً إلى سجل التدقيق."""
    if actor not in ("agent", "user"):
        raise ValueError("actor must be 'agent' or 'user'")
    event_time = datetime.now().astimezone().isoformat(timespec="seconds")
    with closing(sqlite3.connect(AUDIT_DB, timeout=30)) as connection:
        with connection:
            _initialize_audit(connection)
            cursor = connection.execute(
                "INSERT INTO audit (time, case_id, actor, action, details) VALUES (?, ?, ?, ?, ?)",
                (event_time, case_id, actor, action, details),
            )
            event_id = cursor.lastrowid
    return {"event_id": event_id, "time": event_time}


def get_events(case_id: str) -> list:
    """اقرأ أحداث قضية واحدة بترتيب إضافتها."""
    with closing(sqlite3.connect(AUDIT_DB, timeout=30)) as connection:
        connection.row_factory = sqlite3.Row
        with connection:
            _initialize_audit(connection)
            rows = connection.execute(
                "SELECT event_id, time, case_id, actor, action, details FROM audit "
                "WHERE case_id = ? ORDER BY event_id", (case_id,),
            ).fetchall()
    return [dict(row) for row in rows]
