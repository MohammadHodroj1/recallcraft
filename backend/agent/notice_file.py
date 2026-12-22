"""يستخرج نص البلاغ من ملف PDF أو XML بلا Claude، ليراجعه الصيدلي قبل التحليل.

القاعدة: نص ناقص أو مغلوط أخطر من لا نص. كل ملف لا نضمن قراءته يُرفض برسالة، ولا نخمّن.
PDF بالإنجليزية فقط: استخراج العربية من PDF يقلب B-204 إلى -204B ويقلب التواريخ (جرّبناه في 22 ديسمبر 2026).
XML يقبل العربية لأن نصه محفوظ بترتيبه.
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
from pathlib import Path
from xml.parsers import expat

MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_XML_BYTES = 1024 * 1024  # يُقرأ داخل عملية الخادم، فحدّه أصغر
MAX_XML_NODES = 3000  # عنصر وخاصية؛ بلاغ حقيقي أقل من هذا بكثير
MAX_XML_DEPTH = 40
WORKER = Path(__file__).with_name("pdf_text_worker.py")
WORKER_SECONDS = 15
WAIT_SECONDS = 1  # انتظار أطول يحجز خيوط الخادم عن باقي الطلبات
PASTE = " الصق نص البلاغ في الصندوق بدل الملف."
TYPE_IT = " لا تنسخ من هذا الملف، فالنسخ قد يعطي الخطأ نفسه. اكتب البلاغ في الصندوق، وطابق أرقام الدفعات والتواريخ مع الأصل."
COPY_IS_UNSAFE = {"arabic", "hidden_text", "garbled", "scan", "annotations", "image_over_text", "glued", "strike", "split_number"}

PROBLEMS = {
    "password": "الملف محمي بكلمة سر.",
    "broken": "الملف تالف أو ليس PDF صالحاً.",
    "too_many_pages": "الملف أطول من 20 صفحة. ارفع صفحات البلاغ وحدها.",
    "scan": "الصفحة {page} صورة ممسوحة، ولا نقرأ الأرقام من الصور.",
    "hidden_text": "الصفحة {page} فيها نص مخفي أو لا يكاد يظهر، فلا نعتمد على النص المستخرج.",
    "image_over_text": "الصفحة {page} فيها صورة فوق النص أو خلفه، فلا نضمن أن المستخرج هو الظاهر.",
    "glued": "الصفحة {page} فيها رقم صغير أو خانة ملتصقة برقم آخر، وقد يصير الاثنان رقماً واحداً.",
    "strike": "الصفحة {page} فيها نص مشطوب، والاستخراج يرجعه كأنه سارٍ.",
    "split_number": "رقم في الملف مقسوم على سطرين، فلا نضمن أنه رقم واحد.",
    "glued_xml": "رقم في الملف مقسوم بين حقلين، فلا نضمن أنه رقم واحد.",
    "mixed_xml": "ملف XML يخلط النص بحقول مسماة، وتسطيحها قد يضيّع أي دفعة مسحوبة وأيها سليمة.",
    "attachments": "الملف فيه مرفقات بداخله لا نقرؤها، وقد يكون فيها أرقام دفعات.",
    "too_long": "نص الملف أطول من المسموح. ارفع البلاغ وحده.",
    "annotations": "الصفحة {page} فيها خانات تعبئة أو تعليقات فوق النص، وقد لا تظهر في النص المستخرج.",
    "slow": "قراءة الملف أخذت وقتاً أطول من المسموح.",
    "arabic": "هذا PDF فيه نص عربي، واستخراجه يقلب أرقام الدفعات والتواريخ. نقرأ PDF بالإنجليزية فقط.",
    "garbled": "خط هذا الملف يعطي رموزاً غير مقروءة، فالنص المستخرج غير موثوق.",
    "empty": "ما وجدنا نصاً في الملف.",
    "doctype": "ملف XML فيه تعريف DOCTYPE، ولا نقبله لأسباب أمنية.",
    "bad_xml": "ملف XML غير صالح.",
    "deep": "ملف XML كبير أو معقد أكثر من المسموح.",
    "type": "نقبل ملف PDF أو XML فقط.",
}

_GARBLED = re.compile("[\ufffd\ue000-\uf8ff\x00-\x08\x0b\x0e-\x1f\x7f-\x9f]|\\(cid:\\d+\\)")
_INVISIBLE = re.compile("[\u061c\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff]")
_LIGATURES = {0xFB00: "ff", 0xFB01: "fi", 0xFB02: "fl", 0xFB03: "ffi", 0xFB04: "ffl", 0xFB05: "st", 0xFB06: "st", 0xA0: " ",
              0xAD: "-"}  # بعض الملفات ترسم الشحطة بهذا الرمز؛ حذفه يلصق B-208
_one_at_a_time = threading.Lock()  # ملف واحد في كل مرة: ذاكرة الخادم المستضاف محدودة


class NoticeFileError(ValueError):
    """ملف رفضناه، والرسالة تُعرض للصيدلي كما هي."""

    def __init__(self, problem: str, **values):
        super().__init__(PROBLEMS[problem].format(**values) + (TYPE_IT if problem in COPY_IS_UNSAFE else PASTE))
        self.problem = problem


class ReaderBusy(RuntimeError):
    """ملف آخر يُقرأ الآن."""


def _clean(text: str) -> str:
    """يوحّد الأسطر ويشيل المحارف الخفية. لا يغيّر رقماً ولا حرفاً ظاهراً."""
    text = _INVISIBLE.sub("", text.translate(_LIGATURES)).replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.rstrip() for line in text.split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip("\n")


def _run_worker(data: bytes) -> dict:
    # بلا متغيرات البيئة: مفاتيح الخادم لا تصل لعملية تقرأ ملفاً غريباً
    env = {k: os.environ[k] for k in ("SYSTEMROOT", "PATH", "LD_LIBRARY_PATH") if k in os.environ}
    try:
        done = subprocess.run([sys.executable, "-I", str(WORKER)], input=data, capture_output=True,
                              timeout=WORKER_SECONDS, env=env)
    except subprocess.TimeoutExpired:
        raise NoticeFileError("slow")
    try:
        return json.loads(done.stdout) if done.returncode == 0 else {"problem": "broken"}
    except ValueError:
        return {"problem": "broken"}


def _read_pdf(data: bytes) -> dict:
    result = _run_worker(data)
    if "problem" in result:
        raise NoticeFileError(result["problem"], page=result.get("page"))
    # pdfium يكتب \x02 مكان شحطة آخر السطر ويلصق السطرين: AB-/9912 رقم واحد، لكن B-/C-311 خانتان
    text = "\n\n".join(result["texts"]).replace("\ufffe", "\x02")
    if any("\x02" in word and re.search(r"\d", word) for word in text.split()):
        raise NoticeFileError("split_number")
    text = text.replace("\x02", "-\n")
    return {"text": _clean(text), "pages": len(result["texts"]), "image_pages": result["image_pages"]}


def _label(name: str) -> str:
    """lotNumber وlot_number يصيران Lot number: اسم حقل يفهمه الصيدلي وفحص البلاغ."""
    name = re.sub(r"[_\-.]+", " ", name.rsplit(":", 1)[-1])
    name = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", name).strip()
    words = [w if w.isupper() else w.lower() for w in name.split()]
    label = " ".join(words)
    return label[:1].upper() + label[1:]


def _read_xml(data: bytes) -> dict:
    """كل حقل في سطر «الاسم: القيمة»، والحقل الفارغ يبقى ظاهراً بلا قيمة."""
    if len(data) > MAX_XML_BYTES:
        raise NoticeFileError("deep")
    nodes = 0
    root = {"parts": []}
    stack = [root]

    def start(name, attributes):
        nonlocal nodes
        nodes += 1 + len(attributes)
        if len(stack) > MAX_XML_DEPTH or nodes > MAX_XML_NODES:
            raise NoticeFileError("deep")
        shown = [(k, v) for k, v in attributes.items() if not k.startswith(("xmlns", "xsi:", "xml:")) and v.strip()]
        node = {"name": name, "attributes": shown, "parts": []}
        stack[-1]["parts"].append(node)
        stack.append(node)

    def text(value):
        parts = stack[-1]["parts"]
        if parts and isinstance(parts[-1], str):
            parts[-1] += value
        else:
            parts.append(value)

    def refuse(*_):
        raise NoticeFileError("doctype")

    parser = expat.ParserCreate()
    parser.buffer_text = True
    parser.StartElementHandler, parser.CharacterDataHandler = start, text
    parser.EndElementHandler = lambda name: stack.pop()
    parser.StartDoctypeDeclHandler = refuse  # لا كيانات: يمنع billion laughs وقراءة ملفات الخادم
    try:
        parser.Parse(data, True)
    except (expat.ExpatError, LookupError, ValueError) as error:
        raise error if isinstance(error, NoticeFileError) else NoticeFileError("bad_xml")

    lines = []

    def words(node):
        """نص مختلط مثل <p>Lot <b>B-204</b></p>: نفصل القطع حتى لا تلتصق دفعتان، إلا B-<b>204</b>."""
        joined = ""
        for part in node["parts"]:
            # تنسيق النص لا يحمل اسم حقل؛ أما recalledLot وunaffectedLot فلا يجوز إسقاط اسميهما
            if isinstance(part, dict) and part["name"] not in ("b", "i", "em", "strong", "span", "u", "br"):
                raise NoticeFileError("mixed_xml")
            piece = part if isinstance(part, str) else words(part)
            if joined[-1:].isdigit() and (piece[:1].isdigit()
                    or piece[:1] in ("-", ".", "/") and piece[1:2].isdigit()):
                raise NoticeFileError("glued_xml")
            joined += piece if joined[-1:] in tuple("-./") and piece[:1].isdigit() else " " + piece
        return " ".join(joined.split())

    def write(node, depth, only_attributes=False):
        pad, label = "  " * depth, _label(node["name"])
        nested = [p for p in node["parts"] if isinstance(p, dict)]
        mixed = any(isinstance(p, str) and p.strip() for p in node["parts"])
        if not only_attributes:
            lines.append(f"{pad}{label}: {words(node) if mixed else ''}".rstrip())
        lines.extend(f"{pad}  {label} {_label(k).lower()}: {' '.join(v.split())}" for k, v in node["attributes"])
        for child in nested:  # نص الأبناء في السطر المختلط مكتوب أعلاه، فتبقى خصائصهم فقط
            write(child, depth + 1, only_attributes or mixed)

    for node in root["parts"]:
        if isinstance(node, dict):
            write(node, 0)
    body = _clean("\n".join(lines))
    if not re.search(r":[ ]*\S", body):
        raise NoticeFileError("empty")
    return {"text": body, "pages": None, "image_pages": []}


def _kind(data: bytes) -> str:
    """النوع من محتوى الملف، لا من اسمه."""
    if b"%PDF-" in data[:1024]:
        return "pdf"
    head = data[:200].replace(b"\x00", b"").removeprefix(b"\xef\xbb\xbf").lstrip(b"\xff\xfe \t\r\n")
    if head.startswith(b"<"):
        return "xml"
    raise NoticeFileError("type")


def read_notice_file(data: bytes) -> dict:
    """{kind, text, pages, image_pages, sha256}، أو NoticeFileError برسالة للصيدلي."""
    if not data:
        raise NoticeFileError("empty")
    kind = _kind(data)
    if not _one_at_a_time.acquire(timeout=WAIT_SECONDS):
        raise ReaderBusy()
    try:
        result = _read_pdf(data) if kind == "pdf" else _read_xml(data)
    finally:
        _one_at_a_time.release()
    if not result["text"].strip():
        raise NoticeFileError("empty")
    if _GARBLED.search(result["text"]):
        raise NoticeFileError("garbled")
    return {"kind": kind, "sha256": hashlib.sha256(data).hexdigest(), **result}
