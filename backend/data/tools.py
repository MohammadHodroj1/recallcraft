"""أدوات العضو 2: find_matches و compute_impact و inventory_snapshot_hash و log_event."""
import hashlib
import json
import csv
import re
import math
import sqlite3
import unicodedata
from contextlib import closing
from datetime import date, datetime, timedelta
from difflib import SequenceMatcher
from pathlib import Path

from backend.agent.notice_parser import normalize_lot as shared_normalize_lot
from backend.shared_sample import load_sample_case

INVENTORY_DIR = Path(__file__).resolve().parent / "inventory"
AUDIT_DB = Path(__file__).resolve().parent / "audit.sqlite3"
# أقل من هذا العدد من أيام التغطية = الموقع تحت حدّ الأمان (الواجهة تقرأه من القضية)
SAFETY_DAYS = 5

# كلمات عربية شائعة في البلاغات تقابل صيغة المخزون الإنجليزية
ARABIC_TERMS = {"ملغ": "mg", "مغ": "mg", "ملجم": "mg", "مل": "ml",
                "كبسولات": "capsules", "كبسولة": "capsule", "أقراص": "tablets",
                "قرص": "tablet", "شراب": "syrup", "معلق": "suspension"}
NEAR_SPELLING_RATIO = 0.85


def _normalize_text(value: str) -> str:
    return " ".join(value.casefold().split())


def _normalize_lot(value: str) -> str:
    # نفس دالة المحلل: b/204 و B–204 و B 204 كلها B204
    return shared_normalize_lot(value)


def _canonical(value: str) -> str:
    """يوحّد كتابة الأرقام والوحدات والاختصارات مع الحفاظ على قيمة التركيز."""
    text = unicodedata.normalize("NFKC", value or "").casefold()
    text = "".join(str(unicodedata.digit(ch)) if ch.isdigit() else ch for ch in text)
    text = text.replace("٫", ".")
    text = re.sub(r"\d+\.\d+", lambda m: m.group().rstrip("0").rstrip("."), text)
    text = re.sub(r"(?<=[a-z])\.", "", text)
    for arabic, english in ARABIC_TERMS.items():
        text = text.replace(arabic, english)
    text = re.sub(r"\bcaps?\b", "capsule", text)  # اختصارات شائعة: caps و tabs
    text = re.sub(r"\btabs?\b", "tablet", text)
    # لا نحذف حرفاً من اسم المستحضر عند توحيد جمع الشكل الصيدلاني.
    return re.sub(r"(capsule|tablet)s$", r"\1", re.sub(r"\s+", "", text))


def _has_arabic(value: str) -> bool:
    return any("؀" <= ch <= "ۿ" for ch in value or "")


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
                    canonical = [_canonical(item) for item in alternatives]
                    normalized = _canonical(expected)
                    # جرّب الاسم الكامل مع التركيز والشكل قبل الاسم وحده.
                    contained = next((item for item in reversed(canonical) if item and item in normalized), None)
                    if not expected or not actual:
                        ok, detail = None, f"بيانات {name} ناقصة وتحتاج مراجعة"
                    elif expected in alternatives or normalized in canonical:
                        ok, detail = True, f"{name}: {row[name]} مطابق للبلاغ"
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
                    elif _has_arabic(normalized) and not _has_arabic(row[name]):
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
                elif any(actual_lot.replace("O", "0") == lot.replace("O", "0")
                         for lot in lots):
                    ok, detail = None, "تشابه حرف O مكان صفر في رقم الدفعة"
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
