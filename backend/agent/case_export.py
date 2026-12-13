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
ALERT_COLUMNS = ["site", "channel", "subject"]  # بلا "to": لا نكشف عناوين البريد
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
    return make_section("summaries", "Summaries",
                        paragraphs=[f"{name}: {to_text(text)}" for name, text in summaries.items()])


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
        from backend.agent.notice_parser import DEFAULT_MODEL
        model = os.getenv("RECALLCRAFT_MODEL", DEFAULT_MODEL)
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
    fields = [("approved_at", to_text(approvals[-1].get("time")) if approvals else NOT_REACHED),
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
    logged = {str(entry.get("details")): entry.get("time")
              for entry in chain_entries(case, "receipt_confirmed")}
    closing = chain_entries(case, "transition", "all destinations confirmed receipt")
    closed_at = closing[-1].get("time") if closing else None
    rows = [{"site": site, "received_at": logged.get(site) or closed_at}
            for site in case.get("received_sites") or []]
    destinations = sorted({line.get("to") for line in case.get("plan") or [] if line.get("to")})
    pending = [site for site in destinations if site not in (case.get("received_sites") or [])]
    return make_section("receipts", "Branch receipts",
                        [("received_sites", to_text(case.get("received_sites"))),
                         ("pending_sites", to_text(pending))],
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
                              table=make_table(case.get("alerts", []), ALERT_COLUMNS)),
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


def has_arabic(text: str) -> bool:
    return bool(ARABIC_PATTERN.search(text))


def write_pdf_text(pdf, text: str, height: float = 6) -> None:
    """فقرة بسطر جديد: عربية من اليمين لليسار، وغيرها من اليسار لليمين."""
    arabic = has_arabic(text)
    pdf.set_text_shaping(use_shaping_engine=True, direction="rtl" if arabic else "ltr",
                         script="arab" if arabic else None, language="ara" if arabic else None)
    pdf.multi_cell(0, height, text, align="R" if arabic else "L", new_x="LMARGIN", new_y="NEXT")


def compute_column_widths(table: dict, total: float) -> list:
    """عرض كل عمود بنسبة أطول نص فيه (بحد أدنى وأقصى) ليتسع النص الطويل."""
    weights = []
    for index, column in enumerate(table["columns"]):
        longest = max([len(column)] + [len(row[index]) for row in table["rows"]])
        weights.append(min(max(longest, 6), 40))
    return [total * weight / sum(weights) for weight in weights]


def set_cell_shaping(pdf, text: str) -> None:
    arabic = has_arabic(text)
    pdf.set_text_shaping(use_shaping_engine=True, direction="rtl" if arabic else "ltr",
                         script="arab" if arabic else None, language="ara" if arabic else None)


def write_pdf_table(pdf, table: dict) -> None:
    """جدول بخلايا تلتف على أسطر متعددة وارتفاع صف موحد، وينتقل لصفحة جديدة عند الحاجة."""
    if not table["columns"]:
        return
    widths = compute_column_widths(table, pdf.epw)
    line_height = 4.5
    pdf.set_font_size(7.5)
    for row in [table["columns"]] + table["rows"]:
        line_counts = []
        for width, value in zip(widths, row):
            set_cell_shaping(pdf, value)
            line_counts.append(max(1, len(pdf.multi_cell(width, line_height, value,
                                                         dry_run=True, output="LINES"))))
        row_height = max(line_counts) * line_height
        if pdf.get_y() + row_height > pdf.page_break_trigger:
            pdf.add_page()
        left, top = pdf.get_x(), pdf.get_y()
        for width, value in zip(widths, row):
            set_cell_shaping(pdf, value)
            pdf.rect(left, top, width, row_height)
            pdf.set_xy(left, top)
            pdf.multi_cell(width, line_height, value, align="R" if has_arabic(value) else "L",
                           new_x="RIGHT", new_y="TOP", max_line_height=line_height)
            left += width
        pdf.set_xy(pdf.l_margin, top + row_height)
    pdf.set_font_size(10)


def write_pdf_section(pdf, section: dict) -> None:
    if pdf.get_y() > pdf.page_break_trigger - 35:  # لا عنوان يتيم في أسفل الصفحة
        pdf.add_page()
    pdf.set_font_size(13)
    write_pdf_text(pdf, section["title"], 8)
    pdf.set_font_size(10)
    for name, value in section["fields"]:
        write_pdf_text(pdf, f"{name}: {value}")
    if section["table"] and section["table"]["rows"]:
        write_pdf_table(pdf, section["table"])
    for paragraph in section["paragraphs"]:
        write_pdf_text(pdf, paragraph)
    pdf.ln(3)


def create_pdf_document(fingerprint: str, font_path: str):
    """مستند fpdf2 مع تذييل (البصمة ورقم الصفحة) في كل صفحة."""
    from fpdf import FPDF

    class CasePdf(FPDF):
        def footer(self):
            self.set_y(-15)
            self.set_font_size(7)
            self.set_text_shaping(use_shaping_engine=True, direction="ltr")
            self.cell(0, 8, f"sha256: {fingerprint}   Page {self.page_no()}/{{nb}}", align="C")

    pdf = CasePdf()
    pdf.add_font("CaseFont", fname=font_path)
    pdf.set_font("CaseFont", size=10)
    pdf.alias_nb_pages()
    pdf.set_auto_page_break(auto=True, margin=18)
    return pdf


def export_case_pdf(case: dict, path) -> None:
    """يكتب تقرير PDF؛ العربية تُشكَّل وتُكتب من اليمين لليسار بمحرك HarfBuzz."""
    pdf = create_pdf_document(compute_export_fingerprint(case), find_arabic_font())
    pdf.add_page()
    pdf.set_font_size(18)
    write_pdf_text(pdf, PDF_TITLE, 10)
    pdf.set_font_size(10)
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
