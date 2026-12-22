"""تصدير قضية واحدة إلى XML أو PDF (للأرشفة والتدقيق)، مع بصمة تثبت أن المحتوى لم يتغير."""
import glob
import hashlib
import json
import os
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from backend.agent.case_metrics import build_case_metrics, format_duration_ar
from backend.agent.case_store import PROJECT_ROOT
from backend.agent.shortfall import list_shortfalls

EXPORT_FORMATS = ("xml", "pdf")
FONT_ENV_NAME = "RECALLCRAFT_PDF_FONT"
FONT_CANDIDATES = [
    "C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/tahoma.ttf", "C:/Windows/Fonts/segoeui.ttf",
    "/usr/share/fonts/**/DejaVuSans.ttf", "/usr/share/fonts/**/NotoNaskhArabic-Regular.ttf",
    "/usr/share/fonts/**/NotoSansArabic-Regular.ttf",
    "/Library/Fonts/Arial Unicode.ttf", "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
]
ARABIC_PATTERN = re.compile("[\u0600-\u06ff\u0750-\u077f\ufb50-\ufdff\ufe70-\ufeff]")
NOTICE_FIELDS = ["product", "strength", "form", "manufacturer", "lots", "expiry", "recall_class",
                 "reason"]
MATCHING_COLUMNS = ["site", "lot", "qty", "decision"]
PLAN_COLUMNS = ["line_id", "from", "to", "lot", "expiry", "qty"]
ALERT_COLUMNS = ["site", "channel", "status", "subject"]  # بلا "to": لا نكشف عناوين البريد
EVENT_COLUMNS = ["time", "actor", "action", "details"]
PDF_TITLE = "RecallCraft \u2014 Case closure report"
QUOTE_COLUMNS = ["field", "value", "quote"]
REJECTED_COLUMNS = ["field", "reason", "value"]
CONCERN_COLUMNS = ["concern_type", "line_id", "site", "detail", "evidence"]
DISMISSED_COLUMNS = ["concern_type", "line_id", "site", "detail", "reason"]
CHAIN_COLUMNS = ["index", "time", "actor", "action", "details", "hash"]
RECEIPT_COLUMNS = ["site", "received_at"]
UNCOVERED_COLUMNS = ["site", "missing_qty"]
EXCLUDED_COLUMNS = ["row_ref", "site", "lot", "decision"]
RECORDED_NOTE = "RECORDED DEMO: external answers are replayed from saved recordings, not live"
NOT_REACHED = "not reached"


def to_text(value) -> str:
    """قيمة للعرض: القوائم تُدمج بفاصلة، والقواميس بصيغة key=value، وبلا قيمة تصبح فارغة."""
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        return ", ".join(to_text(item) for item in value)
    if isinstance(value, dict):
        return "; ".join(f"{key}={to_text(item)}" for key, item in value.items())
    return str(value)


def make_fields(source: dict, keys: list) -> list:
    """أزواج (الاسم، القيمة) لمفاتيح محددة (المفتاح الغائب يعطي قيمة فارغة)."""
    return [(key, to_text(source.get(key))) for key in keys]


def make_table(rows: list, columns: list) -> dict:
    """جدول بسيط: أعمدة وصفوف نصية."""
    return {"columns": columns,
            "rows": [[to_text(row.get(column)) for column in columns] for row in rows]}


def make_section(name: str, title: str, fields=None, table=None, paragraphs=None) -> dict:
    """قسم واحد: حقول وجدول وفقرات (كلها اختيارية)."""
    return {"name": name, "title": title, "fields": fields or [], "table": table,
            "paragraphs": paragraphs or []}


def load_case_events(case: dict) -> list:
    """أحداث القضية: من الحالة إن وُجدت، وإلا من سجل البيانات."""
    if case.get("events"):
        return case["events"]
    from backend.data.tools import (
        get_events,  # استيراد متأخر: مصدر البيانات خارج الوكيل
    )
    return get_events(case["case_id"])


def verify_case_audit_chain(case: dict):
    """نتيجة فحص سلسلة التدقيق، أو None إن لم تتوفر الوحدة أو لا توجد سلسلة."""
    if not case.get("audit_chain"):
        return None
    try:
        from backend.agent.audit_chain import verify_audit_chain
    except ImportError:
        return None
    return verify_audit_chain(case)


def build_header_section(case: dict) -> dict:
    keys = ["case_id", "state", "close_reason", "created_at", "as_of"]
    return make_section("case", "Case", make_fields(case, keys))


def build_matching_section(case: dict) -> dict:
    explanations = case.get("explanations", {}).get("matching", {})
    paragraphs = [explanations["summary"]] if explanations.get("summary") else []
    lines_text = explanations.get("lines", {})
    paragraphs += [f"{ref}: {text}" for ref, text in lines_text.items()]
    return make_section("matching", "Matching lines",
                        table=make_table(case.get("lines", []), MATCHING_COLUMNS),
                        paragraphs=paragraphs)


def build_plan_section(case: dict) -> dict:
    explanations = case.get("explanations", {}).get("plan", {})
    paragraphs = [f"{line_id}: {text}" for line_id, text in explanations.get("lines", {}).items()]
    paragraphs += explanations.get("uncovered", [])
    return make_section("plan", "Transfer plan",
                        table=make_table(case.get("plan", []), PLAN_COLUMNS),
                        paragraphs=paragraphs)


def build_approval_section(case: dict) -> dict:
    keys = ["snapshot_hash", "validated_hash", "approved_hash"]
    return make_section("approval", "Approval and hashes", make_fields(case, keys))


def build_summaries_section(case: dict) -> dict:
    summaries = case.get("summaries", {})
    notes = [f"{name}: {to_text(text)}" for name, text in summaries.items()]
    if notes:  # الملخص نص كتبه النموذج وقتها؛ الحالة الفعلية في الجداول
        notes.append("Note: these summaries are the model's own words at the time. "
                     "The actual delivery state of each alert is the Status column in Alerts.")
    return make_section("summaries", "Summaries", paragraphs=notes)


def build_events_section(case: dict) -> dict:
    return make_section("events", "Events",
                        table=make_table(load_case_events(case), EVENT_COLUMNS))


def build_audit_section(case: dict):
    result = verify_case_audit_chain(case)
    if result is None:
        return None
    fields = [(key, to_text(value)) for key, value in result.items()]
    chain = [{**entry, "hash": str(entry.get("hash", ""))[:16]} for entry in case["audit_chain"]]
    return make_section("audit_chain", "Audit chain verification", fields,
                        table=make_table(chain, CHAIN_COLUMNS))


def build_metrics_section(case: dict) -> dict:
    """قسم "Time to safety": الثواني والنص العربي لكل مقياس، وسلامة السلسلة."""
    metrics = build_case_metrics(case)
    fields = []
    for key in ("time_to_suspension_s", "time_to_alerts_s", "time_to_close_s"):
        fields.append((key, to_text(metrics[key])))
        fields.append((key[:-2] + "_ar", format_duration_ar(metrics[key])))
    fields.append(("chain_valid", to_text(metrics["chain_valid"])))
    return make_section("time_to_safety", "Time to safety", fields)


def chain_entries(case: dict, action: str, mark: str = None) -> list:
    """أحداث السلسلة بفعل محدد (وتفاصيلها تحوي mark إن وُجد)، بترتيبها."""
    return [entry for entry in case.get("audit_chain") or []
            if entry.get("action") == action
            and (mark is None or mark in str(entry.get("details", "")))]


def describe_demo_mode(case: dict) -> str:
    mode = case.get("demo_mode") or "unknown"
    return f"{mode} ({RECORDED_NOTE})" if mode == "recorded" else mode


def build_overview_section(case: dict) -> dict:
    """رأس التقرير: الحالة ووضع العرض (live/recorded) بوضوح."""
    keys = ["case_id", "state", "close_reason", "created_at", "as_of"]
    fields = [("demo_mode", describe_demo_mode(case))] + make_fields(case, keys)
    return make_section("case", "Case", fields)


def build_cost_section(case: dict) -> dict:
    usage = case.get("usage") or {}
    fields = [(key, to_text(usage.get(key, 0))) for key in
              ("calls", "input_tokens", "output_tokens", "cache_creation_input_tokens",
               "cache_read_input_tokens")]
    try:
        from backend.agent.cost_tracker import estimate_case_cost
        from backend.agent.notice_parser import get_model
        model = get_model()
        cost = estimate_case_cost(case, model)
        fields += [("model", model)] + [(key, to_text(value)) for key, value in cost.items()]
    except Exception as error:  # التقرير لا ينهار بسبب التكلفة
        fields.append(("cost", f"not available ({type(error).__name__})"))
    return make_section("cost", "Cost", fields)


def build_notice_sections(case: dict) -> list:
    """البلاغ: الحقول المقبولة بنصها الحرفي، والمرفوضة بأسبابها، والناقصة."""
    notice = case.get("notice") or {}
    fields = make_fields(notice, NOTICE_FIELDS)
    fields += [("missing", to_text(notice.get("missing"))),
               ("absent_optional", to_text(notice.get("absent_optional"))),
               ("needs_clarification", to_text(notice.get("needs_clarification")))]
    quotes = notice.get("quotes") or {}
    quote_rows = [{"field": name, "value": notice.get(name), "quote": quote}
                  for name, quote in quotes.items()]
    return [make_section("notice", "Notice", fields),
            make_section("notice_quotes", "Notice - accepted fields with verbatim quotes",
                         table=make_table(quote_rows, QUOTE_COLUMNS)),
            make_section("notice_rejected", "Notice - rejected fields",
                         table=make_table(notice.get("rejected") or [], REJECTED_COLUMNS))]


def build_external_checks_section(case: dict) -> dict:
    """ملخص الفحوص الخارجية الثلاثة: RxNorm وFDA وفحص الروابط."""
    identity, fda, links = (case.get(name) or {} for name in ("drug_identity", "fda_check",
                                                              "link_check"))
    fields = []
    if identity:
        fields += [("rxnorm_found", to_text(identity.get("found"))),
                   ("rxnorm_rxcui", to_text(identity.get("rxcui"))),
                   ("rxnorm_official_name", to_text(identity.get("official_name"))),
                   ("rxnorm_source", to_text(identity.get("source")))]
    else:
        fields.append(("rxnorm", "not run"))
    if fda:
        fields += [("fda_total_found", to_text(fda.get("total_found"))),
                   ("fda_lot_found", to_text(fda.get("lot_found"))),
                   ("fda_matching_lots", to_text(fda.get("matching_lots"))),
                   ("fda_source", to_text(fda.get("source")))]
    else:
        fields.append(("fda", "not run"))
    if links:
        fields += [("links_checked", to_text(links.get("urls_checked"))),
                   ("links_unsafe", to_text(len(links.get("unsafe") or []))),
                   ("links_skipped", to_text(links.get("skipped"))),
                   ("links_source", to_text(links.get("source")))]
    else:
        fields.append(("link_check", "not run"))
    return make_section("external_checks", "External checks", fields)


def build_approval_1_section(case: dict) -> dict:
    """الموافقة 1: من أكد أي أسطر ومتى (من سلسلة التدقيق)، والأسطر المستبعدة."""
    entries = [entry for entry in chain_entries(case, "transition", "awaiting_confirmation -> ")
               if "-> needs_clarification" not in entry["details"]]
    confirmed = case.get("confirmed_rows") or []
    fields = []
    for entry in entries:
        fields += [("confirmed_by", to_text(entry.get("actor"))),
                   ("confirmed_at", to_text(entry.get("time"))),
                   ("decision", to_text(entry.get("details")))]
    if not entries:
        fields.append(("confirmation", NOT_REACHED))
    fields.append(("confirmed_rows", to_text(confirmed)))
    excluded = [line for line in case.get("lines") or [] if line.get("row_ref") not in confirmed]
    return make_section("approval_1", "Approval 1 - rows confirmed", fields,
                        table=make_table(excluded, EXCLUDED_COLUMNS) if excluded else None,
                        paragraphs=["Excluded rows (not confirmed) are listed in the table."]
                        if excluded else [])


def build_plan_review_sections(case: dict) -> list:
    """الصيدلي المتشكك: الملاحظات المؤكدة والمرفوضة، وما بقي غير مغطى."""
    review = case.get("plan_review")
    sections = []
    if review:
        fields = [("concerns_raised", to_text(review.get("concerns_raised"))),
                  ("summary", to_text(review.get("summary_ar")))]
        sections.append(make_section("plan_review", "Skeptical pharmacist review - confirmed concerns",
                                     fields, table=make_table(review.get("confirmed") or [],
                                                              CONCERN_COLUMNS)))
        sections.append(make_section("plan_review_dismissed",
                                     "Skeptical pharmacist review - dismissed concerns",
                                     table=make_table(review.get("dismissed") or [],
                                                      DISMISSED_COLUMNS)))
    else:
        sections.append(make_section("plan_review", "Skeptical pharmacist review",
                                     [("review", "not run")]))
    sections.append(make_section("uncovered", "Uncovered shortages",
                                 table=make_table(case.get("uncovered") or [], UNCOVERED_COLUMNS),
                                 paragraphs=[] if case.get("uncovered") else ["None"]))
    return sections


def build_approval_2_section(case: dict) -> dict:
    """الموافقة 2: متى اعتُمدت الخطة وبأي بصمة، وهل استُعملت موافقة الهاتف (بلا nonce)."""
    approvals = chain_entries(case, "transition", "-> executing")
    earlier = [to_text(entry.get("time")) for entry in approvals[:-1]]
    fields = [*([("earlier_approvals_at", to_text(earlier))] if earlier else []),
              ("approved_at", to_text(approvals[-1].get("time")) if approvals else NOT_REACHED),
              ("approved_by", to_text(approvals[-1].get("actor")) if approvals else NOT_REACHED),
              ("approved_hash", to_text(case.get("approved_hash")))]
    sent = chain_entries(case, "phone_approval_sent")
    approved = chain_entries(case, "phone_approved")
    fields.append(("phone_approval_used", "yes" if approved else "no"))
    fields.append(("phone_request_sent_at", to_text(sent[-1].get("time")) if sent else "none"))
    fields.append(("phone_approved_at", to_text(approved[-1].get("time")) if approved else "none"))
    return make_section("approval_2", "Approval 2 - plan approved", fields)


def build_receipts_section(case: dict) -> dict:
    """استلام الفروع: وقت كل تأكيد من السلسلة (آخر فرع يُسجَّل وقت الإغلاق)."""
    rounds = [*(case.get("receipt_rounds") or []), case]
    logged = {}  # الفرع قد يُحسم مرة في كل جولة: أوقاته بالترتيب
    for entry in case.get("audit_chain") or []:
        if entry.get("action") in ("receipt_confirmed", "receipt_settled"):
            logged.setdefault(str(entry.get("details")).split(":")[0], []).append(entry.get("time"))
    closing = chain_entries(case, "transition", "all destinations confirmed receipt")
    closed_at = closing[-1].get("time") if closing else None
    rows = [{"site": site, "received_at": logged[site].pop(0) if logged.get(site) else closed_at}
            for data in rounds for site in data.get("received_sites") or []]
    destinations = sorted({line.get("to") for line in case.get("plan") or [] if line.get("to")})
    pending = [site for site in destinations if site not in (case.get("received_sites") or [])]
    return make_section("receipts", "Branch receipts",
                        [("received_sites", to_text(case.get("received_sites"))),
                         ("pending_sites", to_text(pending)),
                         ("receipt_issues", to_text([f"{i.get('site')}: {i.get('received_qty')}/{i.get('expected_qty')}"
                                                     for data in [*(case.get("receipt_rounds") or []), case]
                                                     for i in data.get("receipt_issues") or []])),
                         ("accepted_quantities", to_text([f"{site}: {qty}"
                                                          for data in [*(case.get("receipt_rounds") or []), case]
                                                          for site, qty in (data.get("accepted_qty") or {}).items()])),
                         ("open_shortfall", to_text([f"{item['site']}: {item['missing_qty']}"
                                                     for item in list_shortfalls(case)]))],
                        table=make_table(rows, RECEIPT_COLUMNS))


def build_export_sections(case: dict) -> list:
    """أقسام التقرير مرتبة كبيانات عادية، يستخدمها XML وPDF معاً."""
    sections = [build_overview_section(case), build_metrics_section(case), build_cost_section(case)]
    sections += build_notice_sections(case)
    sections.append(build_external_checks_section(case))
    for name, title in (("drug_identity", "Drug identity"), ("fda_check", "FDA check"),
                        ("link_check", "Link check")):
        if case.get(name):
            sections.append(make_section(name, title, [(key, to_text(value))
                                                       for key, value in case[name].items()]))
    sections += [build_matching_section(case),
                 build_approval_1_section(case),
                 make_section("confirmed_rows", "Confirmed rows",
                              paragraphs=[to_text(case.get("confirmed_rows", []))]),
                 build_plan_section(case)]
    sections += build_plan_review_sections(case)
    sections += [make_section("constraints", "Constraints",
                              paragraphs=[to_text(item) for item in case.get("constraints", [])]),
                 build_approval_section(case),
                 build_approval_2_section(case),
                 make_section("alerts", "Alerts",
                              table=make_table([alert for data in [*(case.get("receipt_rounds") or []), case]
                                                for alert in data.get("alerts") or []], ALERT_COLUMNS)),
                 *([make_section("earlier_rounds", "Earlier transfer rounds",
                                 table=make_table([line for data in case["receipt_rounds"] for line in data["plan"]],
                                                  PLAN_COLUMNS))] if case.get("receipt_rounds") else []),
                 build_receipts_section(case),
                 build_summaries_section(case),
                 build_events_section(case)]
    audit = build_audit_section(case)
    return sections + ([audit] if audit else [])


def compute_export_fingerprint(case: dict) -> str:
    """بصمة sha256 للقضية كلها (JSON قانوني بمفاتيح مرتبة) ليتحقق القارئ من سلامتها."""
    canonical = json.dumps(case, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def add_table_element(parent: ET.Element, table: dict) -> None:
    table_element = ET.SubElement(parent, "table")
    for row in table["rows"]:
        row_element = ET.SubElement(table_element, "row")
        for column, value in zip(table["columns"], row):
            ET.SubElement(row_element, "cell", name=column).text = value


def export_case_xml(case: dict) -> str:
    """نص XML بترميز UTF-8؛ ElementTree يهرّب الرموز الخاصة تلقائياً."""
    root = ET.Element("recall_case", id=str(case["case_id"]),
                      fingerprint=compute_export_fingerprint(case))
    for section in build_export_sections(case):
        element = ET.SubElement(root, "section", name=section["name"], title=section["title"])
        for name, value in section["fields"]:
            ET.SubElement(element, "field", name=name).text = value
        if section["table"]:
            add_table_element(element, section["table"])
        for paragraph in section["paragraphs"]:
            ET.SubElement(element, "paragraph").text = paragraph
    ET.indent(root)
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode")


def find_arabic_font() -> str:
    """مسار خط يدعم العربية: RECALLCRAFT_PDF_FONT أولاً ثم مسارات النظام المعروفة."""
    configured = os.getenv(FONT_ENV_NAME)
    if configured and Path(configured).is_file():
        return configured
    for pattern in FONT_CANDIDATES:
        found = sorted(glob.glob(pattern, recursive=True))
        if found:
            return found[0]
    raise RuntimeError(f"No Arabic-capable font found; set {FONT_ENV_NAME} to a .ttf file path")


def find_bold_font(regular: str) -> str | None:
    """النسخة العريضة من نفس الخط إن وُجدت بجانبه (arial -> arialbd ...)، وإلا None."""
    path = Path(regular)
    stem = path.stem
    for name in (stem + "bd", stem + "b", stem + "-Bold", stem.replace("-Regular", "-Bold"), stem + " Bold"):
        candidate = path.with_name(name + path.suffix)
        if name != stem and candidate.is_file():
            return str(candidate)
    return None


# ---------------------------------------------------------------------------
# تصميم PDF: نفس بيانات build_export_sections، بعرض مرتب (ألوان الموقع نفسها)
# ---------------------------------------------------------------------------
GREEN = (0, 69, 53)
GREEN_SOFT = (232, 244, 238)
ZEBRA = (246, 250, 248)
RULE = (212, 228, 221)
MUTED = (96, 112, 106)
INK = (24, 38, 33)
AMBER_SOFT = (253, 242, 222)
AMBER_INK = (138, 75, 6)

SECTION_AR = {
    "case": "القضية", "time_to_safety": "زمن الوصول للأمان", "cost": "تكلفة النموذج",
    "notice": "البلاغ", "notice_quotes": "حقول البلاغ مع الاقتباس الحرفي",
    "notice_rejected": "حقول مرفوضة من البلاغ", "external_checks": "التحقق الخارجي",
    "drug_identity": "هوية الدواء (RxNorm)", "fda_check": "سجلات openFDA", "link_check": "فحص الروابط",
    "matching": "مطابقة المخزون", "approval_1": "الموافقة الأولى: تعليق الأسطر",
    "confirmed_rows": "الأسطر المؤكدة", "plan": "خطة النقل", "uncovered": "العجز المتبقي",
    "plan_review": "مراجعة الصيدلي المتشكك", "constraints": "قيود الصيدلي",
    "approval": "الموافقة والبصمات", "approval_2": "الموافقة الثانية: اعتماد الخطة",
    "alerts": "التنبيهات", "earlier_rounds": "جولات النقل السابقة", "receipts": "استلام الفروع", "summaries": "ملخصات الوكيل",
    "events": "سجل الأحداث", "audit_chain": "التحقق من سلسلة التدقيق",
}
CLOSE_AR = {"done": "أُغلقت: استلمت كل الفروع", "no_impact": "أُغلقت: لا أسطر مؤكدة",
            "no_transfer": "أُغلقت: لا تحويلات",
            "done_with_shortage": "أُغلقت مع نقص مسجل في الاستلام"}


def has_arabic(text: str) -> bool:
    return bool(ARABIC_PATTERN.search(text))


def pretty_label(name: str) -> str:
    """case_id -> Case id: أسماء الحقول تُقرأ كعناوين لا كمفاتيح برمجية."""
    text = str(name).replace("_", " ").strip()
    return text[:1].upper() + text[1:]


def shape(pdf, text: str) -> str:
    """يضبط اتجاه التشكيل حسب النص ويعيد المحاذاة المناسبة."""
    arabic = has_arabic(text)
    pdf.set_text_shaping(use_shaping_engine=True, direction="rtl" if arabic else "ltr",
                         script="arab" if arabic else None, language="ara" if arabic else None)
    return "R" if arabic else "L"


def bold(pdf, on: bool = True) -> None:
    pdf.set_font("CaseFont", style="B" if on and pdf.has_bold else "")


def arabic_sites(text: str) -> str:
    """في الجمل العربية فقط: أسماء المواقع بالعربي حتى لا يتقطع اتجاه السطر."""
    if not has_arabic(text):
        return text
    text = re.sub(r"\bWarehouse\b", "المستودع", text)
    return re.sub(r"\bBranch ([A-Z])\b", r"الفرع \1", text)


def write_pdf_text(pdf, text: str, height: float = 6) -> None:
    """فقرة بسطر جديد: عربية من اليمين لليسار، وغيرها من اليسار لليمين."""
    text = arabic_sites(text)
    align = shape(pdf, text)
    pdf.multi_cell(0, height, text, align=align, new_x="LMARGIN", new_y="NEXT")


def compute_column_widths(table: dict, total: float, pdf=None) -> list:
    """عرض كل عمود بنسبة أطول نص فيه (بحد أدنى وأقصى) ليتسع النص الطويل.

    مع pdf: العمود القصير (قيم حتى 24 حرفاً مثل البصمة والوقت) يأخذ عرض أطول قيمة
    فيه كاملاً فلا ينكسر، والباقي يتوزع على الأعمدة الطويلة."""
    if pdf is not None:
        fixed, flexible = {}, []
        for index, column in enumerate(table["columns"]):
            values = [pretty_label(column)] + [row[index] for row in table["rows"]]
            if max(len(v) for v in values) <= 24:
                # حشوة الخلية 1.6 من كل جهة + هامش fpdf الداخلي، و10% احتياط لعنوان عريض
                widest = max(pdf.get_string_width(v) for v in values) * 1.1
                fixed[index] = widest + 2 * 1.6 + 2 * pdf.c_margin + 1
            else:
                flexible.append(index)
        rest = total - sum(fixed.values())
        if flexible and rest >= 30 * len(flexible):
            base = compute_column_widths({"columns": [table["columns"][i] for i in flexible],
                                          "rows": [[r[i] for i in flexible] for r in table["rows"]]},
                                         rest)
            widths = list(fixed.get(i, 0) for i in range(len(table["columns"])))
            for i, width in zip(flexible, base):
                widths[i] = width
            return widths
    weights = []
    for index, column in enumerate(table["columns"]):
        longest = max([len(column)] + [len(row[index]) for row in table["rows"]])
        # عرض لا يقل عن العنوان نفسه، حتى لا تنقسم كلمة مثل Actor أو Index
        weights.append(min(max(longest, len(pretty_label(column)) + 3, 7), 40))
    return [total * weight / sum(weights) for weight in weights]


def set_cell_shaping(pdf, text: str) -> None:
    shape(pdf, text)


def measure_lines(pdf, width: float, height: float, text: str) -> int:
    shape(pdf, text)
    return max(1, len(pdf.multi_cell(width, height, text, dry_run=True, output="LINES")))


def draw_row(pdf, widths: list, values: list, line_height: float, fill=None, color=INK,
             padding: float = 1.6, on_break=None) -> None:
    """صف بخلايا ملتفة وارتفاع موحد وحشوة داخلية، مع خلفية اختيارية وخط فاصل سفلي."""
    values = [arabic_sites(value) for value in values]
    inner = [max(width - 2 * padding, 4) for width in widths]
    rows_needed = max(measure_lines(pdf, w, line_height, v) for w, v in zip(inner, values))
    height = rows_needed * line_height + 2 * padding
    if pdf.get_y() + height > pdf.page_break_trigger:
        pdf.add_page()
        if on_break:  # جدول يكمل في صفحة جديدة: نعيد رأس الأعمدة
            on_break()
    left, top = pdf.l_margin, pdf.get_y()
    if fill:
        pdf.set_fill_color(*fill)
        pdf.rect(left, top, sum(widths), height, style="F")
    pdf.set_text_color(*color)
    x = left
    for width, value in zip(widths, values):
        align = shape(pdf, value)
        pdf.set_xy(x + padding, top + padding)
        pdf.multi_cell(width - 2 * padding, line_height, value, align=align,
                       new_x="RIGHT", new_y="TOP", max_line_height=line_height)
        x += width
    pdf.set_draw_color(*RULE)
    pdf.line(left, top + height, left + sum(widths), top + height)
    pdf.set_xy(left, top + height)
    pdf.set_text_color(*INK)


def write_pdf_table(pdf, table: dict) -> None:
    """جدول: رأس أخضر بنص أبيض، وصفوف متناوبة الخلفية، وخطوط فاصلة خفيفة."""
    if not table["columns"]:
        return
    pdf.set_font_size(7.5)
    widths = compute_column_widths(table, pdf.epw, pdf)
    if pdf.get_y() + 20 > pdf.page_break_trigger:  # لا رأس جدول وحيد في أسفل الصفحة
        pdf.add_page()

    def header():
        bold(pdf)
        draw_row(pdf, widths, [pretty_label(c) for c in table["columns"]], 4.2, fill=GREEN,
                 color=(255, 255, 255))
        bold(pdf, False)

    header()
    for index, row in enumerate(table["rows"]):
        draw_row(pdf, widths, row, 4.2, fill=ZEBRA if index % 2 else None, on_break=header)
    pdf.set_font_size(10)
    pdf.ln(2)


def write_pdf_fields(pdf, fields: list) -> None:
    """الحقول كجدول من عمودين: الاسم باهت والقيمة واضحة."""
    label_width = 46
    widths = [label_width, pdf.epw - label_width]
    pdf.set_font_size(9)
    for index, (name, value) in enumerate(fields):
        pdf.set_text_color(*MUTED)
        draw_row(pdf, widths, [pretty_label(name), str(value).strip() or "—"], 4.6,
                 fill=ZEBRA if index % 2 else None)
    pdf.set_font_size(10)
    pdf.ln(1.5)


def write_section_title(pdf, section: dict) -> None:
    """شريط عنوان: إنجليزي يساراً وعربي يميناً، بخلفية خضراء فاتحة وحد أخضر."""
    if pdf.get_y() > pdf.page_break_trigger - 38:  # لا عنوان يتيم في أسفل الصفحة
        pdf.add_page()
    top, left = pdf.get_y(), pdf.l_margin
    pdf.set_fill_color(*GREEN_SOFT)
    pdf.rect(left, top, pdf.epw, 9, style="F")
    pdf.set_fill_color(*GREEN)
    pdf.rect(left, top, 1.4, 9, style="F")
    pdf.set_text_color(*GREEN)
    pdf.set_font_size(11.5)
    bold(pdf)
    pdf.set_xy(left + 4, top + 1.6)
    shape(pdf, section["title"])
    pdf.cell(pdf.epw / 2, 6, section["title"], align="L")
    arabic = SECTION_AR.get(section["name"])
    if arabic:
        pdf.set_xy(left + pdf.epw / 2, top + 1.6)
        shape(pdf, arabic)
        pdf.cell(pdf.epw / 2 - 3, 6, arabic, align="R")
    bold(pdf, False)
    pdf.set_text_color(*INK)
    pdf.set_font_size(10)
    pdf.set_xy(left, top + 11)


def write_pdf_section(pdf, section: dict) -> None:
    write_section_title(pdf, section)
    if section["fields"]:
        write_pdf_fields(pdf, section["fields"])
    if section["table"] and section["table"]["rows"]:
        write_pdf_table(pdf, section["table"])
    elif section["table"] and not section["fields"] and not section["paragraphs"]:
        pdf.set_text_color(*MUTED)
        write_pdf_text(pdf, "—  No entries", 5)
        pdf.set_text_color(*INK)
    has_table = bool(section["table"] and section["table"]["rows"])
    if not section["fields"] and not has_table and not section["paragraphs"] and not section["table"]:
        pdf.set_text_color(*MUTED)  # قسم فارغ: نقولها صراحة بدل عنوان وحيد
        write_pdf_text(pdf, "None", 5)
        pdf.set_text_color(*INK)
    pdf.set_font_size(9.5)
    for paragraph in section["paragraphs"]:
        write_pdf_text(pdf, paragraph, 5.2)
    pdf.set_font_size(10)
    pdf.ln(4)


def summary_tiles(case: dict) -> list:
    """أرقام الصفحة الأولى، من بيانات القضية فقط: (عنوان عربي، قيمة، عنوان إنجليزي)."""
    notice = case.get("notice") or {}
    lines = {line.get("row_ref"): line for line in case.get("lines") or []}
    suspended = sum(int(lines[ref].get("qty") or 0) for ref in case.get("confirmed_rows") or []
                    if ref in lines and isinstance(lines[ref].get("qty"), (int, float)))
    plan = [line for data in [*(case.get("receipt_rounds") or []), case] for line in data.get("plan") or []]
    moved = sum(int(line.get("qty") or 0) for line in plan if isinstance(line.get("qty"), (int, float)))
    destinations = sorted({line.get("to") for line in plan if line.get("to")})
    # بعد التعويض: الفرع المنتظر في الجولة الحالية لا يُعد مستلماً
    waiting = {line.get("to") for line in case.get("plan") or []} - set(case.get("received_sites") or [])
    settled = {site for data in [*(case.get("receipt_rounds") or []), case] for site in data.get("received_sites") or []}
    received = [site for site in destinations if site in settled - waiting]
    lots = ", ".join(to_text(lot) for lot in notice.get("lots") or []) or NOT_REACHED
    return [
        ("الدواء", to_text(notice.get("product")) or NOT_REACHED, "Product"),
        ("الدفعة المسحوبة", lots, "Recalled lot"),
        ("علب معلّقة", str(suspended), "Packs suspended"),
        ("علب في الخطة", str(moved), "Packs in plan"),
        ("استلام الفروع", f"{len(received)} / {len(destinations)}", "Receipts"),
    ]


def write_cover(pdf, case: dict) -> None:
    """رأس الصفحة الأولى: شريط بالعلامة، ثم بطاقات الأرقام الأساسية وحالة الإغلاق."""
    pdf.set_fill_color(*GREEN)
    pdf.rect(0, 0, pdf.w, 36, style="F")
    pdf.set_text_color(255, 255, 255)
    bold(pdf)
    pdf.set_font_size(22)
    pdf.set_xy(pdf.l_margin, 9)
    shape(pdf, "RecallCraft")
    pdf.cell(90, 10, "RecallCraft", align="L")
    pdf.set_font_size(10)
    bold(pdf, False)
    pdf.set_xy(pdf.l_margin, 20)
    shape(pdf, "Case closure report")
    pdf.cell(90, 6, "Case closure report  ·  PillDealers", align="L")
    title = "تقرير إغلاق قضية سحب دواء"
    pdf.set_xy(pdf.w - pdf.r_margin - 100, 10)
    shape(pdf, title)
    bold(pdf)
    pdf.set_font_size(13)
    pdf.cell(100, 8, title, align="R")
    bold(pdf, False)
    pdf.set_font_size(10)
    pdf.set_xy(pdf.w - pdf.r_margin - 100, 20)
    case_id = to_text(case.get("case_id"))
    shape(pdf, case_id)
    pdf.cell(100, 6, case_id, align="R")

    # حالة الإغلاق
    pdf.set_xy(pdf.l_margin, 44)
    reason = case.get("close_reason")
    status = CLOSE_AR.get(reason) or f"الحالة: {to_text(case.get('state'))}"
    done = reason == "done"
    pdf.set_fill_color(*(GREEN_SOFT if done else AMBER_SOFT))
    pdf.set_text_color(*(GREEN if done else AMBER_INK))
    bold(pdf)
    pdf.set_font_size(11)
    shape(pdf, status)
    pdf.cell(pdf.epw, 9, status, align="C", fill=True, new_x="LMARGIN", new_y="NEXT")
    bold(pdf, False)
    if case.get("demo_mode") == "recorded":
        pdf.set_text_color(*AMBER_INK)
        pdf.set_font_size(8.5)
        write_pdf_text(pdf, RECORDED_NOTE, 5)

    # بطاقات الأرقام
    tiles = summary_tiles(case)
    gap = 3
    width = (pdf.epw - gap * (len(tiles) - 1)) / len(tiles)
    top = pdf.get_y() + 4
    for index, (arabic, value, english) in enumerate(reversed(tiles)):  # من اليمين لليسار
        left = pdf.l_margin + index * (width + gap)
        pdf.set_draw_color(*RULE)
        pdf.set_fill_color(255, 255, 255)
        pdf.rect(left, top, width, 24, style="DF")
        pdf.set_text_color(*MUTED)
        pdf.set_font_size(8)
        pdf.set_xy(left, top + 2.5)
        shape(pdf, arabic)
        pdf.cell(width, 5, arabic, align="C")
        pdf.set_text_color(*GREEN)
        bold(pdf)
        if len(value) < 14:
            pdf.set_font_size(12)
            pdf.set_xy(left + 1, top + 8.5)
            shape(pdf, value)
            pdf.cell(width - 2, 7, value, align="C")
        else:  # اسم طويل: سطران بخط أصغر داخل البطاقة
            pdf.set_font_size(8)
            pdf.set_xy(left + 1.5, top + 7.5)
            shape(pdf, value)
            pdf.multi_cell(width - 3, 3.8, value, align="C", max_line_height=3.8)
        bold(pdf, False)
        pdf.set_text_color(*MUTED)
        pdf.set_font_size(7)
        pdf.set_xy(left, top + 17)
        shape(pdf, english)
        pdf.cell(width, 4, english, align="C")
    pdf.set_text_color(*INK)
    pdf.set_font_size(10)
    pdf.set_xy(pdf.l_margin, top + 31)


def create_pdf_document(fingerprint: str, font_path: str, case_id: str = ""):
    """مستند fpdf2 برأس صغير في الصفحات التالية وتذييل (البصمة ورقم الصفحة) في كل صفحة."""
    from fpdf import FPDF

    class CasePdf(FPDF):
        def header(self):
            if self.page_no() == 1:
                return
            self.set_font_size(8)
            self.set_text_color(*MUTED)
            self.set_text_shaping(use_shaping_engine=True, direction="ltr")
            self.set_xy(self.l_margin, 7)
            self.cell(0, 5, f"RecallCraft  ·  {case_id}", align="L")
            self.set_draw_color(*RULE)
            self.line(self.l_margin, 14, self.w - self.r_margin, 14)
            self.set_xy(self.l_margin, 20)
            self.set_text_color(*INK)
            self.set_font_size(10)

        def footer(self):
            self.set_y(-14)
            self.set_draw_color(*RULE)
            self.line(self.l_margin, self.get_y(), self.w - self.r_margin, self.get_y())
            self.set_font_size(6.5)
            self.set_text_color(*MUTED)
            self.set_text_shaping(use_shaping_engine=True, direction="ltr")
            self.cell(0, 7, f"sha256: {fingerprint}", align="L")
            self.set_x(self.l_margin)
            self.cell(0, 7, f"Page {self.page_no()}/{{nb}}", align="R")

    pdf = CasePdf()
    pdf.add_font("CaseFont", fname=font_path)
    bold_path = find_bold_font(font_path)
    pdf.has_bold = bool(bold_path)
    if bold_path:
        pdf.add_font("CaseFont", style="B", fname=bold_path)
    pdf.set_font("CaseFont", size=10)
    pdf.set_margins(14, 14, 14)
    pdf.alias_nb_pages()
    pdf.set_auto_page_break(auto=True, margin=18)
    pdf.set_title(f"{PDF_TITLE} {case_id}".strip())
    pdf.set_author("RecallCraft")
    return pdf


def export_case_pdf(case: dict, path) -> None:
    """يكتب تقرير PDF؛ العربية تُشكَّل وتُكتب من اليمين لليسار بمحرك HarfBuzz."""
    pdf = create_pdf_document(compute_export_fingerprint(case), find_arabic_font(),
                              to_text(case.get("case_id")))
    pdf.add_page()
    write_cover(pdf, case)
    for section in build_export_sections(case):
        write_pdf_section(pdf, section)
    pdf.output(str(path))


def export_dir() -> Path:
    folder = PROJECT_ROOT / "runtime" / "exports"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def check_export_case_id(case_id: str) -> str:
    """نفس قاعدة case_store: أحرف وأرقام وشرطات فقط، منعاً لأي مسار في الاسم."""
    safe = "".join(ch for ch in str(case_id) if ch.isalnum() or ch in "-_")
    if not safe or safe != case_id:
        raise ValueError(f"bad case_id: {case_id!r}")
    return safe


def export_case(case: dict, fmt: str, out_dir=None) -> Path:
    """يصدّر القضية بصيغة xml أو pdf ويعيد مسار الملف (الافتراضي runtime/exports)."""
    if fmt not in EXPORT_FORMATS:
        raise ValueError(f"unsupported export format: {fmt!r}")
    case_id = check_export_case_id(case["case_id"])
    folder = Path(out_dir) if out_dir else export_dir()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{case_id}.{fmt}"
    if fmt == "xml":
        path.write_text(export_case_xml(case), encoding="utf-8")
    else:
        export_case_pdf(case, path)
    return path
