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
PDF_TITLE = "RecallCraft \u2014 Case report"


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
    from backend.data.tools import get_events  # استيراد متأخر: مصدر البيانات خارج الوكيل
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
    return make_section("audit_chain", "Audit chain verification",
                        paragraphs=[to_text(result)])


def build_metrics_section(case: dict) -> dict:
    """قسم "Time to safety": الثواني والنص العربي لكل مقياس، وسلامة السلسلة."""
    metrics = build_case_metrics(case)
    fields = []
    for key in ("time_to_suspension_s", "time_to_alerts_s", "time_to_close_s"):
        fields.append((key, to_text(metrics[key])))
        fields.append((key[:-2] + "_ar", format_duration_ar(metrics[key])))
    fields.append(("chain_valid", to_text(metrics["chain_valid"])))
    return make_section("time_to_safety", "Time to safety", fields)


def build_export_sections(case: dict) -> list:
    """أقسام التقرير مرتبة كبيانات عادية، يستخدمها XML وPDF معاً."""
    sections = [build_header_section(case),
                make_section("notice", "Notice", make_fields(case.get("notice") or {}, NOTICE_FIELDS))]
    for name, title in (("drug_identity", "Drug identity"), ("fda_check", "FDA check")):
        if case.get(name):
            sections.append(make_section(name, title, [(key, to_text(value))
                                                       for key, value in case[name].items()]))
    sections += [build_matching_section(case),
                 make_section("confirmed_rows", "Confirmed rows",
                              paragraphs=[to_text(case.get("confirmed_rows", []))]),
                 build_plan_section(case),
                 make_section("constraints", "Constraints",
                              paragraphs=[to_text(item) for item in case.get("constraints", [])]),
                 build_approval_section(case),
                 make_section("alerts", "Alerts",
                              table=make_table(case.get("alerts", []), ALERT_COLUMNS)),
                 build_metrics_section(case), build_summaries_section(case),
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


def write_pdf_table(pdf, table: dict) -> None:
    """جدول بسيط بأعمدة متساوية الأبعاد (خلايا قصيرة؛ الشرح الطويل يكون فقرات)."""
    if not table["columns"]:
        return
    width = pdf.epw / len(table["columns"])
    pdf.set_font_size(8)
    for row in [table["columns"]] + table["rows"]:
        for value in row:
            arabic = has_arabic(value)
            pdf.set_text_shaping(use_shaping_engine=True, direction="rtl" if arabic else "ltr",
                                 script="arab" if arabic else None,
                                 language="ara" if arabic else None)
            pdf.cell(width, 6, value, border=1, align="R" if arabic else "L")
        pdf.ln(6)
    pdf.set_font_size(10)


def write_pdf_section(pdf, section: dict) -> None:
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
