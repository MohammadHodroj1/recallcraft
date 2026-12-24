"""أدوات العضو 2: find_matches و compute_impact و inventory_snapshot_hash و log_event."""
import hashlib
import json
import csv
import re
import math
import sqlite3
from contextlib import closing
from datetime import date, datetime, timedelta
from decimal import Decimal
from difflib import SequenceMatcher
from pathlib import Path

from backend.agent.arabic_terms import KNOWN_DRUGS, has_arabic, translate_drug, translate_terms
from backend.agent.notice_parser import normalize_lot as shared_normalize_lot
from backend.agent.drug_names import find_added, mentions, rxcui_of, us_names
from backend.shared_sample import load_sample_case

INVENTORY_DIR = Path(__file__).resolve().parent / "inventory"
AUDIT_DB = Path(__file__).resolve().parent / "audit.sqlite3"
# أقل من هذا العدد من أيام التغطية = الموقع تحت حدّ الأمان (الواجهة تقرأه من القضية)
SAFETY_DAYS = 5

NEAR_SPELLING_RATIO = 0.85


def _normalize_text(value: str) -> str:
    return " ".join(value.casefold().split())


def _normalize_lot(value: str) -> str:
    # نفس دالة المحلل: b/204 و B–204 و B 204 كلها B204
    return shared_normalize_lot(value)


def _canonical(value: str) -> str:
    """يوحّد كتابة الأرقام والوحدات والاختصارات مع الحفاظ على قيمة التركيز."""
    text = translate_terms(value)
    text = re.sub(r"\d+\.\d+", lambda m: m.group().rstrip("0").rstrip("."), text)
    text = re.sub(r"(?<=[a-z])\.", "", text)
    text = re.sub(r"\bcaps?\b", "capsule", text)  # اختصارات شائعة: caps و tabs
    text = re.sub(r"\btabs?\b", "tablet", text)
    # لا نحذف حرفاً من اسم المستحضر عند توحيد جمع الشكل الصيدلاني.
    return re.sub(r"(capsule|tablet)s$", r"\1", re.sub(r"\s+", "", text))


_MG_PER_UNIT = {"mg": Decimal(1), "milligram": Decimal(1), "g": Decimal(1000), "gm": Decimal(1000), "gram": Decimal(1000),
                "mcg": Decimal("0.001"), "μg": Decimal("0.001"), "microgram": Decimal("0.001")}
_UNIT = r"(milligram|microgram|gram|mcg|μg|mg|gm|g)s?(?![a-z])"
_STRENGTH_RE = re.compile(rf"\s*(\d+(?:\.\d+)?)\s*-?\s*{_UNIT}(.*)", re.DOTALL)
_PER_VOLUME = re.compile(r"\s*(?:/|per|لكل)\s*(?:\d+(?:\.\d+)?\s*)?ml\s*")
_LIQUID_FORMS = ("syrup", "suspension", "solution", "drops")


def _read_strength(value: str):
    """(التركيز بـ mg، ما بعده) أو None. الفاصلة العشرية العادية مقبولة: 0,5 g."""
    value = value.strip(" ()[]")
    text = re.sub(r"(?<=\d)[,،](?=\d{1,2}(?!\d))|(?<=\b0)[,،](?=\d)", ".", translate_terms(value))
    match = _STRENGTH_RE.fullmatch(text)
    if not match:
        return None
    amount = Decimal(match.group(1)) * _MG_PER_UNIT[match.group(2)]
    return f"{amount.normalize():f}mg", match.group(3).strip()


def _strength_key(value: str) -> str:
    """0.5 g = 500 mg = 500000 mcg: نفس الكمية بوحدة واحدة، حسابياً لا تقريباً."""
    found = _read_strength(value)
    return found[0] if found and not found[1] else _canonical(value)


def _is_strength_with_extra(expected: str, actual: str, row_form: str) -> bool:
    """نفس الرقم مع نقص أو زيادة («500»، «500 mg as trihydrate»، «250 mg/5 ml» لشراب مسجّل 250 mg): الصيدلي يقرر."""
    key, bare = _strength_key(actual), _canonical(expected)
    if re.fullmatch(r"\d+(?:\.\d+)?", bare):
        return key == f"{bare}mg"
    found = _read_strength(expected)
    if not found or found[0] != key:
        return False
    if _PER_VOLUME.fullmatch(found[1]):
        return any(form in _canonical(row_form) for form in _LIQUID_FORMS)
    return not re.search(r"[\d%+]", found[1])


def _name_pairs() -> dict:
    return {_canonical(name): _canonical(us_name) for name, us_name in us_names().items()}


def _known_name(value: str) -> str:
    """اسم المادة وحده بالإنجليزية (بلا تركيز أو شكل) إن كان في القاموس أو في أزواج INN، وإلا نص فارغ."""
    name = _canonical(translate_drug(value))
    name = re.sub(r"\d+(?:\.\d+)?(?:mcg|mg|g|ml)|capsules?|tablets?|syrup|suspension", "", name)
    pairs = _name_pairs()
    return name if name in KNOWN_DRUGS or name in pairs or name in pairs.values() else ""


def _compare_known_names(notice_name: str, row_name: str):
    """(ok, detail) لاسم عربي معروف أو اسم أمريكي مقابل INN، أو None إن لم يكن لدينا جواب.

    الاسم الأمريكي هو المفتاح: اسمان لهما المقابل نفسه دواء واحد، والصيدلي يؤكد الصف."""
    pairs, known, row = _name_pairs(), _known_name(notice_name), _canonical(row_name)
    row_us = pairs.get(row, row)
    code = rxcui_of(" ".join(str(row_name or "").lower().split()))
    source = f" (RxNorm {code})" if code else ""
    added = _canonical(find_added(notice_name))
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
        if _canonical(us_name) == row_us and any(_canonical(item) != row and mentions(item, text) for item in (name, us_name)):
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


def find_matches(case_id: str, notice: dict) -> list:
    """يقارن حقول البلاغ بصفوف CSV ويعيد قراراً وأدلة لكل صف."""
    if not isinstance(notice, dict):
        raise ValueError("notice must be a dictionary")
    fields = {}
    for name in ("product", "strength", "form"):
        value = notice.get(name)
        if value is not None and not isinstance(value, str):
            raise ValueError(f"{name} must be a string or null")
        fields[name] = _normalize_text(value or "")

    lots = notice.get("lots") or []
    if not isinstance(lots, list) or any(not isinstance(lot, str) for lot in lots):
        raise ValueError("lots must be a list of strings")
    lots = [_normalize_lot(lot) for lot in lots if _normalize_lot(lot)]

    files = sorted(INVENTORY_DIR.glob("*.csv"))
    if not files:
        raise FileNotFoundError(f"No inventory CSV files in {INVENTORY_DIR}")

    results = []
    for path in files:
        with path.open(encoding="utf-8-sig", newline="") as source:
            reader = csv.DictReader(source)
            required = {"site", "product", "strength", "form", "lot", "qty", "expiry"}
            if not required.issubset(reader.fieldnames or []):
                raise ValueError(f"Missing inventory columns in {path.name}")
            for row in reader:
                evidence = []
                for name in ("product", "strength", "form"):
                    expected = fields[name]
                    actual = _normalize_text(row[name] or "")
                    alternatives = [actual]
                    if name == "product":
                        alternatives.append(_normalize_text(
                            f"{row['product']} {row['strength']} {row['form']}"))
                    make_key = _strength_key if name == "strength" else _canonical
                    canonical = [make_key(item) for item in alternatives]
                    normalized = make_key(expected)
                    known = _compare_known_names(notice[name], row[name]) if name == "product" and expected and actual else None
                    # جرّب الاسم الكامل مع التركيز والشكل قبل الاسم وحده.
                    contained = next((item for item in reversed(canonical) if item and item in normalized), None)
                    if not expected or not actual:
                        ok, detail = None, f"بيانات {name} ناقصة وتحتاج مراجعة"
                    elif expected in alternatives or normalized in canonical:
                        ok, detail = True, f"{name}: {row[name]} مطابق للبلاغ"
                    elif known:
                        ok, detail = known
                    elif name == "strength" and _is_strength_with_extra(expected, actual, row["form"]):
                        ok, detail = None, f"strength: {notice[name]} مقابل {row[name]}، الرقم نفسه والوحدة أو الوصف يحتاج مراجعة"
                    elif name != "strength" and contained:
                        remainder = normalized.replace(contained, "", 1)
                        # تركيز الصف وشكله داخل الاسم (Amoxicillin 500 mg) ليسا كلمات إضافية
                        for extra in (_canonical(row["strength"] or ""), _canonical(row["form"] or "")):
                            remainder = remainder.replace(extra, "", 1) if extra else remainder
                        if name == "form" and remainder == _canonical(row["form"]):
                            remainder = ""  # تكرار الشكل بعد توحيده بالعربية والإنجليزية
                        if any(ch.isalnum() for ch in remainder):
                            ok, detail = None, f"{name}: توجد معلومات إضافية بجانب {row[name]}، تحتاج مراجعة"
                        else:
                            ok, detail = True, f"{name}: {row[name]} موجود في نص البلاغ ({notice[name]})"
                    elif has_arabic(normalized) and not has_arabic(row[name]):
                        # عربي لم يُترجم آلياً مقابل إنجليزي: لا نحكم، الإنسان يقرر
                        ok, detail = None, f"{name}: البلاغ بالعربية ({notice[name]}) والمخزون {row[name]}، يحتاج مراجعة"
                    elif name == "product" and max(
                            SequenceMatcher(None, normalized, item).ratio()
                            for item in canonical) >= NEAR_SPELLING_RATIO:
                        # الاسم فقط: التركيز القريب كتابةً (100 و1000) جرعة مختلفة
                        ok, detail = None, f"{name}: {row[name]} قريب من {notice[name]} (اختلاف كتابة)، يحتاج مراجعة"
                    else:
                        ok, detail = False, f"{name}: {row[name]} مختلف عن {notice[name]}"
                    evidence.append({"check": name, "ok": ok, "detail": detail})

                actual_lot = _normalize_lot(row["lot"] or "")
                if not lots or not actual_lot:
                    ok, detail = None, "رقم الدفعة ناقص ويحتاج مراجعة"
                elif actual_lot in lots:
                    ok, detail = True, f"الدفعة {row['lot']} مطابقة بعد توحيد الصيغة"
                elif any(_looks_like_lot(lot, actual_lot) for lot in lots):
                    ok, detail = None, f"رقم الدفعة في البلاغ يشبه {row['lot']}، والفرق حرف مكان رقم مثل O و0 أو B و8. أكّد الصف"
                elif any(_is_near_lot(lot, actual_lot) for lot in lots):
                    ok, detail = None, f"رقم الدفعة في البلاغ قريب من {row['lot']} مع فرق في الكتابة، أكّد الصف"
                elif any(has_arabic(lot) and _digits(lot) and _digits(lot) == _digits(actual_lot) for lot in lots):
                    ok, detail = None, f"رقم الدفعة في البلاغ بحروف عربية، وأرقامه نفس أرقام {row['lot']}"
                else:
                    ok, detail = False, f"الدفعة {row['lot']} مختلفة عن دفعات البلاغ"
                evidence.append({"check": "lot", "ok": ok, "detail": detail})

                checks = [item["ok"] for item in evidence]
                if False in checks:
                    decision = "excluded"
                elif None in checks:
                    decision = "review"
                else:
                    decision = "matched"
                results.append({
                    "row_ref": f"{path.name}:{reader.line_num}",
                    "site": row["site"], "product": row["product"],
                    "strength": row["strength"], "form": row["form"],
                    "lot": row["lot"], "qty": int(row["qty"]),
                    "expiry": row["expiry"], "decision": decision,
                    "evidence": evidence,
                })
    return results


def compute_impact(case_id: str, notice: dict = None, confirmed_rows: list = None,
                   rejected_rows: list = None, today: date = None) -> list:
    """احسب أثر الصفوف التي أكدها المسؤول، باستخدام بيانات المخزون الحالية."""
    if today is None:
        today = date.today()
    if not isinstance(today, date) or isinstance(today, datetime):
        raise ValueError("today must be a date")
    if not isinstance(notice, dict) or not all(
        isinstance(notice.get(name), str) and notice[name].strip()
        for name in ("product", "strength", "form")
    ) or not notice.get("lots"):
        raise ValueError("A complete notice is required to compute impact")
    if not isinstance(confirmed_rows, list) or any(not isinstance(ref, str) for ref in confirmed_rows):
        raise ValueError("confirmed_rows must be a list of row references")
    if len(set(confirmed_rows)) != len(confirmed_rows):
        raise ValueError("confirmed_rows contains duplicate references")
    if rejected_rows is None:
        rejected_rows = []
    if not isinstance(rejected_rows, list) or any(not isinstance(ref, str) for ref in rejected_rows):
        raise ValueError("rejected_rows must be a list of row references")
    if len(set(rejected_rows)) != len(rejected_rows) or set(confirmed_rows) & set(rejected_rows):
        raise ValueError("Row references must be unique and have one decision")

    matches = find_matches(case_id, notice)
    by_ref = {row["row_ref"]: row for row in matches}
    confirmed = set(confirmed_rows)
    if any(ref not in by_ref or by_ref[ref]["decision"] == "excluded" for ref in confirmed):
        raise ValueError("confirmed_rows contains an unknown or excluded row")
    if any(ref not in by_ref or by_ref[ref]["decision"] != "review" for ref in rejected_rows):
        raise ValueError("rejected_rows must contain review row references")

    sites = {}
    for path in sorted(INVENTORY_DIR.glob("*.csv")):
        with path.open(encoding="utf-8-sig", newline="") as source:
            reader = csv.DictReader(source)
            required = {"site", "product", "strength", "form", "lot", "qty", "expiry",
                        "daily_demand", "dispensed_before_stop"}
            if not required.issubset(reader.fieldnames or []):
                raise ValueError(f"Missing inventory columns in {path.name}")
            for row in reader:
                ref = f"{path.name}:{reader.line_num}"
                matched_row = by_ref.get(ref)
                if matched_row is None:
                    raise ValueError("Inventory changed during impact calculation")
                product_checks = matched_row["evidence"][:3]
                if any(check["ok"] is not True for check in product_checks):
                    continue
                try:
                    qty = int(row["qty"])
                    demand = float(row["daily_demand"])
                    dispensed = int(row["dispensed_before_stop"])
                except (ValueError, TypeError) as exc:
                    raise ValueError(f"Invalid inventory numbers at {ref}") from exc
                if qty < 0 or dispensed < 0 or not math.isfinite(demand) or demand < 0:
                    raise ValueError(f"Invalid inventory numbers at {ref}")
                site = sites.setdefault(row["site"], {"daily_demand": demand, "available": 0,
                                                      "dispensed_before_stop": 0})
                if site["daily_demand"] != demand:
                    raise ValueError(f"Inconsistent daily demand at {row['site']}")
                if ref in confirmed:
                    site["dispensed_before_stop"] += dispensed
                elif matched_row["decision"] == "review" and ref not in rejected_rows:
                    raise ValueError(f"Unresolved inventory row requires review: {ref}")
                elif matched_row["decision"] == "matched":
                    # الدفعة المسحوبة لا تُحسب متاحة حتى لو لم تُؤكَّد (نفس سياسة المخطط)
                    continue
                else:
                    site["available"] += qty

    impact = []
    for site_name, values in sites.items():
        demand = values["daily_demand"]
        coverage = values["available"] / demand if demand else None
        impact.append({
            "site": site_name,
            "daily_demand": demand,
            "available": values["available"],
            "days_cover": round(coverage, 1) if coverage is not None else None,
            "dispensed_before_stop": values["dispensed_before_stop"],
            "below_threshold": coverage < SAFETY_DAYS if coverage is not None else None,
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
