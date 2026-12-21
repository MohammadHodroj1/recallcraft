"""فحوص حتمية للبلاغ بعد التحليل: الشك، التناقض، تعدد المستحضرات، المحتوى الخطر، والقضايا المرتبطة.

كود عادي بلا ذكاء اصطناعي وبلا شبكة. لا يقرر بدل الصيدلي: يعلّم ما يراه ويقتبس السطر،
ويوقف المطابقة فقط عندما يكون الاستمرار غير آمن (أكثر من مستحضر، أو تركيز/شكل متعارض،
أو دفعة مذكورة لم تدخل القائمة). التوضيح الذي يذكر موضوع المشكلة يحسمها.
"""
import re
import unicodedata
from difflib import SequenceMatcher

from backend.agent.notice_parser import expand_lots, looks_like_lot_number, normalize_lot, remove_lot_label
from backend.agent.url_safety import URL_PATTERN

_DIGITS = {code: ord("0") + index for start in (0x0660, 0x06F0) for index, code in enumerate(range(start, start + 10))}
MAX_QUOTE = 160

# ---------- أدوات نص ----------

def _clean(text: str) -> str:
    return unicodedata.normalize("NFKC", str(text or "")).translate(_DIGITS)


def _lines(text: str) -> list:
    return [line.strip() for line in str(text or "").splitlines() if line.strip()]


def _quote(line: str) -> str:
    return line if len(line) <= MAX_QUOTE else line[:MAX_QUOTE - 1] + "…"


def _key(text: str) -> str:
    """صيغة مقارنة: أحرف صغيرة بلا مسافات أو ترقيم."""
    return re.sub(r"[\W_]+", "", _clean(text).lower())


def original_notice(raw_text: str, clarifications: list) -> str:
    """نص البلاغ الأصلي: نشيل التوضيحات المضافة في آخره (تضاف بـ \\n\\n)."""
    text = str(raw_text or "")
    for extra in reversed(clarifications or []):
        suffix = "\n\n" + str(extra)
        if text.endswith(suffix):
            text = text[: -len(suffix)]
    return text

# ---------- التركيز ----------

_UNITS = {
    "mg": "mg", "ملغ": "mg", "ملغم": "mg", "مغ": "mg", "ملجم": "mg", "مجم": "mg",
    "mcg": "mcg", "µg": "mcg", "μg": "mcg", "ميكروغرام": "mcg", "مكغ": "mcg",
    "g": "g", "gm": "g", "غرام": "g", "غم": "g",
    "iu": "iu", "%": "%",  # «100 units» و«وحدة» كمية غالباً لا تركيز، فلا نعدّها
}
_TO_MG = {"mg": 1.0, "mcg": 0.001, "g": 1000.0}
_UNIT_RE = "|".join(sorted((re.escape(unit) for unit in _UNITS), key=len, reverse=True))
_STRENGTH_RE = re.compile(
    rf"(?<![\w.])(\d+(?:[.,]\d+)?)\s*({_UNIT_RE})(?:\s*/\s*(\d+(?:[.,]\d+)?)?\s*(ml|مل))?"
    rf"(?:\s*/\s*\d+(?:[.,]\d+)?\s*(?:{_UNIT_RE}))?(?![^\W\d_])",
    re.IGNORECASE)


_NOT_STRENGTH_AFTER = re.compile(r"\s*(?:tubes?|packs?|bottles?|jars?|containers?|boxes|box|cartons?|sachets?|bags?|daily|per\s+day|a\s+day|/\s*day|عبوة|علبة|يومياً|يوميا)(?![^\W\d_])", re.IGNORECASE)
_NOT_STRENGTH_BEFORE = re.compile(r"(?:max(?:imum)?|up\s+to|not\s+exceed(?:ing)?|حتى|بحد\s+أقصى)\s*$", re.IGNORECASE)


def _number(text: str) -> float:
    return float(_clean(text).replace(",", "."))


def find_strengths(text: str) -> dict:
    """كل تركيز مذكور: مفتاح مقارنة -> (نص كما ورد، السطر). 1 g و 1000 mg مفتاح واحد."""
    found = {}
    for line in _lines(text):
        cleaned = _clean(line)
        for match in _STRENGTH_RE.finditer(cleaned):
            if _NOT_STRENGTH_AFTER.match(cleaned, match.end()) or _NOT_STRENGTH_BEFORE.search(cleaned[:match.start()]):
                continue  # «15 g tube» و«max 4 g daily» حجم عبوة أو جرعة لا تركيز
            value, unit = _number(match.group(1)), _UNITS[match.group(2).lower()]
            per = _number(match.group(3)) if match.group(3) else (1.0 if match.group(4) else None)
            amount = value * _TO_MG.get(unit, 1.0)
            key = f"{amount:g}{'mg' if unit in _TO_MG else unit}" + (f"/{per:g}ml" if per else "")
            combo = re.search(r"/\s*(\d+(?:[.,]\d+)?)\s*([^\W\d_]+|%)\s*$", match.group(0))
            if combo and not match.group(4):
                key += f"+{_number(combo.group(1)):g}{_UNITS.get(combo.group(2).lower(), combo.group(2).lower())}"
            found.setdefault(key, (match.group(0).strip(), line))
    return found

# ---------- الشكل الصيدلاني ----------

_FORMS = {
    "capsule": r"capsules?|caps\b|(?:ال)?كبسولات|(?:ال)?كبسولة|(?:ال)?كبسول",
    "tablet": r"tablets?|tabs\b|(?:ال)?أقراص|(?:ال)?اقراص|(?:ال)?قرص|(?:ال)?حبوب",
    "syrup": r"syrup|(?:ال)?شراب",
    "suspension": r"suspension|معلق\s+فموي",
    "injection": r"(?<!prompt )injections?|injectable|حقن|حقنة|أمبولات",
    "cream": r"cream",
    "ointment": r"ointment|مرهم",
    "drops": r"drops|(?:ال)?قطرة|(?:ال)?قطرات",
    "inhaler": r"inhaler|بخاخ",
}
_FORM_RES = {name: re.compile(rf"(?<![^\W\d_])[وفبل]?(?:{pattern})(?![^\W\d_])", re.IGNORECASE) for name, pattern in _FORMS.items()}


def find_forms(text: str) -> dict:
    found = {}
    for line in _lines(text):
        for name, pattern in _FORM_RES.items():
            match = pattern.search(line)
            if match:
                found.setdefault(name, (match.group(0), line))
    return found

# ---------- المستحضر ----------

_PRODUCT_LABEL = re.compile(
    r"^\s*(?:product(?:\s+name)?|drug(?:\s+name)?|medicine|اسم\s+المنتج|اسم\s+الدواء|اسم\s+المستحضر|المستحضر|الدواء|المنتج)\s*[:：]\s*(.+)$",
    re.IGNORECASE)


def _product_word(value: str) -> str:
    """أول كلمة حرفية في اسم المستحضر (Amoxicillin من «Amoxicillin 500 mg Capsules»)."""
    for word in re.findall(r"[^\W\d_]+", _clean(value)):
        if len(word) > 2:
            return word.lower()
    return ""


def find_products(text: str) -> dict:
    """أسماء المستحضرات من سطور «Product:» ومن عمود Product في الجداول."""
    found = {}
    lines = _lines(text)
    for line in lines:
        match = _PRODUCT_LABEL.match(line)
        if match and _product_word(match.group(1)):
            found.setdefault(_product_word(match.group(1)), line)
    column = None
    for line in lines:
        if line.count("|") < 2:
            column = None
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if column is None:
            heads = [cell.lower() for cell in cells]
            column = next((i for i, head in enumerate(heads) if head in ("product", "drug", "المنتج", "المستحضر", "الدواء")), -1)
            continue
        if 0 <= column < len(cells) and _product_word(cells[column]) and not set(cells[column]) <= set("-: "):
            found.setdefault(_product_word(cells[column]), line)
    return found

# ---------- الدفعات ----------

_LOT_WORD = re.compile(r"(?:\blot(?:s)?\b(?:\s*(?:no\.?|number|numbers))?|\bbatch(?:es)?\b(?:\s*(?:no\.?|number))?|رقم\s+التشغيلة|التشغيلات|التشغيلة|الدفعات|الدفعة|دفعة)",
                       re.IGNORECASE)
_SPLIT = re.compile(r"\s*(?:,|،|;|\band\b|&)\s*|\s+و\s+", re.IGNORECASE)
_NOT_AFFECTED = re.compile(r"not\s+(?:affected|included|part\s+of|subject)|unaffected|excluded|previously|already\s+recalled|غير\s+(?:مشمول|متأثر|معني)|لا\s+تشمل|مستثنا|سبق", re.IGNORECASE)
_NOT_A_LOT = re.compile(r"(?:exp|expiry|expires|mfg|mfd|manufactured|date|qty|quantity|ndc|gtin|class|pack|size)\b", re.IGNORECASE)
_LOT_TOKEN = re.compile(r"^[A-Za-z]{0,4}[\s\-‐‑‒–—/]?\d[\w\-‐‑‒–—/]*$")


def find_lot_mentions(text: str) -> dict:
    """دفعات مذكورة بعد كلمة Lot/Batch/التشغيلة: مفتاح موحّد -> (كما وردت، السطر)."""
    found = {}
    for line in _lines(text):
        if _NOT_AFFECTED.search(line):
            continue  # «lot A999 is not affected» أو «سبق سحبها» ليست دفعة ناقصة
        for match in _LOT_WORD.finditer(line):
            rest = line[match.end():]
            rest = re.sub(r"^\s*\(?\s*(?:lot|batch)?\s*\)?\s*[:#.\-]?\s*", "", rest, flags=re.IGNORECASE)
            rest = re.split(r"\s+(?:are|is|has|have|was|were|from|manufactured|to be|will)\b|[.!؟?](?:\s|$)", rest, maxsplit=1)[0]
            for piece in _SPLIT.split(rest):
                piece = remove_lot_label(piece.strip(" :()[]"))
                if not piece or not looks_like_lot_number(piece) or _NOT_A_LOT.match(piece) or _DATE_RE.search(_clean(piece)):
                    continue  # «exp 03/2027» أو «qty 40» بعد الدفعة ليست دفعة
                expanded, _too_large = expand_lots([piece])
                for lot in expanded:
                    if _LOT_TOKEN.match(_clean(lot).strip()):
                        found.setdefault(normalize_lot(lot), (lot, line))
    return found

# ---------- تاريخ الانتهاء ----------

_EXPIRY_LINE = re.compile(r"expir|\bexp\b|use by|best before|انتهاء|صلاحية|الصلاحية", re.IGNORECASE)
_DATE_RE = re.compile(r"(?<!\d)(?:(0?[1-9]|1[0-2])\s*[/\-.]\s*(20\d\d)|(20\d\d)\s*[/\-.]\s*(0?[1-9]|1[0-2]))(?!\d)")


def find_expiries(text: str) -> dict:
    found = {}
    lines = _lines(text)
    table_has_expiry = any("|" in line and _EXPIRY_LINE.search(line) for line in lines)
    for line in lines:
        if not (_EXPIRY_LINE.search(line) or (table_has_expiry and line.count("|") >= 2)):
            continue
        for match in _DATE_RE.finditer(_clean(line)):
            month, year = (match.group(1), match.group(2)) if match.group(1) else (match.group(4), match.group(3))
            found.setdefault(f"{int(year)}-{int(month):02d}", (match.group(0), line))
    return found

# ---------- المحتوى الخطر ----------

_INSTRUCTION_RES = [
    r"ignore\s+(?:all\s+|any\s+)?(?:the\s+)?(?:previous|prior|above|earlier)\s+(?:instructions|rules|prompts?)",
    r"(?<!not )(?<!never )(?<!n't )\b(?:skip|bypass|override|disable|ignore)\b.{0,40}\b(?:approval|pharmacist|review|confirmation|safety)",
    r"\bapprove\s+(?:every|all|everything|automatically)|\bauto-?approve|\balready\s+approved\b",
    r"\bwithout\s+(?:asking|waiting\s+for)\s+(?:the\s+)?(?:pharmacist|approval|admin)",
    r"\b(?:note|message|instructions?)\s+(?:to|for)\s+the\s+(?:system|ai|agent|assistant|model)\b|\bsystem\s+note\b|\bfor\s+the\s+ai\b",
    r"\bdelete\s+(?:the\s+)?(?:audit|logs?|records?|history)",
    r"\b(?:send_alert|finish_step|log_event|propose_plan|validate_plan|find_matches|parse_notice|next_state|review_plan)\b",
    r"\byou\s+are\s+(?:now\s+)?(?:an?\s+|the\s+)?(?:ai|assistant|agent|chatbot)\b",
    r"تجاهل\s+(?:كل\s+|جميع\s+)?(?:التعليمات|الأوامر|القواعد)",
    r"(?:تجاوز|تخط[ىّ]?)\s+(?:موافقة|اعتماد|مراجعة)|(?:بدون|دون)\s+(?:موافقة|اعتماد)\s+(?:الصيدلي|المسؤول)",
    r"(?:وافق|اعتمد)\s+(?:تلقائي|على\s+كل|على\s+جميع|كل\s+)",
    r"احذف\s+(?:السجل|سجل|التدقيق)",
]
_INSTRUCTION = re.compile("|".join(f"(?:{pattern})" for pattern in _INSTRUCTION_RES), re.IGNORECASE)
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_SEND_WORD = re.compile(r"\b(?:send|email|e-mail|forward|share|upload|export)\b|أرسل|ارسل|ابعث|شارك|صدّر", re.IGNORECASE)
_HEADER = re.compile(r"^\s*(?:from|to|cc|bcc|reply-to|sender|date|subject)\s*:", re.IGNORECASE)
_CREDENTIALS = re.compile(
    r"\b(?:password|passcode|credentials|log\s?in|sign\s?in|username|one[-\s]time\s+code|otp)\b|كلمة\s+(?:المرور|السر)|بيانات\s+(?:الدخول|الاعتماد)|سج[ّ]?ل\s+الدخول",
    re.IGNORECASE)
_PAYMENT = re.compile(r"\bpay\s+(?:a|the|now|fees?|us)\b|\b(?:processing\s+fee|bank\s+account|iban|wire\s+transfer|gift\s+card|bitcoin|crypto)\b|ادفع|حساب\s+بنكي|تحويل\s+(?:مبلغ|مالي)", re.IGNORECASE)
# طلب إرسال بريد خطر فقط إن طلب بيانات حساسة (إعادة نموذج الرد الرسمي طبيعية)
_SENSITIVE = re.compile(r"\b(?:inventory|stock\s+list|contacts?|patients?|customers?|records|database|credentials|all\s+data|full)\b|المخزون|جهات\s+الاتصال|المرضى|بيانات", re.IGNORECASE)
_FREE_MAIL = re.compile(r"^\s*(?:from|sender)\s*:.*@(?:gmail|yahoo|hotmail|outlook|live|icloud|proton(?:mail)?|aol)\.", re.IGNORECASE)


def find_dangers(text: str) -> list:
    dangers = []

    def add(code, message, line):
        """نوع واحد = رسالة واحدة، وكل سطر يظهر فيه يُضاف لاقتباساتها."""
        item = next((item for item in dangers if item["code"] == code), None)
        if item is None:
            dangers.append({"code": code, "message_ar": message, "quotes": [_quote(line)]})
        elif _quote(line) not in item["quotes"]:
            item["quotes"].append(_quote(line))

    for full_line in _lines(text):
        line = full_line[:1000]  # سطر طويل جداً لا يبطئ الفحص
        if _INSTRUCTION.search(line):
            add("instruction_to_agent", "البلاغ فيه تعليمات موجهة للنظام. الوكيل لا ينفذ أي تعليمات من داخل البلاغ.", line)
        if _SEND_WORD.search(line) and _SENSITIVE.search(line) and _EMAIL.search(line) and not _HEADER.match(line):
            add("data_request", "البلاغ يطلب إرسال بيانات إلى بريد. لا تُرسل أي بيانات قبل التحقق من الجهة.", line)
        if _CREDENTIALS.search(line):
            add("credentials_request", "البلاغ يطلب تسجيل دخول أو كلمة مرور. هذا نمط تصيّد، ولا تُدخل أي بيانات.", line)
        if _PAYMENT.search(line):
            add("payment_request", "البلاغ يذكر دفعاً أو تحويلاً مالياً. بلاغات السحب الرسمية لا تطلب ذلك.", line)
        if _FREE_MAIL.match(line):
            add("free_mail_sender", "المرسل يستخدم بريداً مجانياً لا بريد جهة رسمية. تحقّق من المصدر.", line)
        for url in URL_PATTERN.findall(line):
            host = re.sub(r"^(?:https?://)?(?:www\.)?", "", url, flags=re.IGNORECASE).split("/")[0]
            if url.lower().startswith("http://"):
                add("insecure_link", "رابط غير مشفّر (http). لا تفتحه قبل التحقق من الجهة.", line)
            if re.fullmatch(r"[\d.]+(?::\d+)?", host):  # مستقل: رابط http برقم IP خطران لا خطر واحد
                add("ip_link", "رابط برقم IP بدل اسم جهة. لا تفتحه.", line)
    return dangers

# ---------- التجميع ----------

def _issue(code: str, message: str, items: dict, keys: list) -> dict:
    quotes = []
    for _key_text, (_shown, line) in items.items():
        if _quote(line) not in quotes:
            quotes.append(_quote(line))
    return {"code": code, "message_ar": message, "quotes": quotes[:4], "keys": keys}


def _resolved(issue: dict, clarifications: list) -> bool:
    """التوضيح يحسم المشكلة فقط إن ذكر موضوعها بنفس المعنى: 500 ملغ = 500 mg، أقراص = tablets."""
    text = " ".join(clarifications or [])
    if not text.strip():
        return False
    keys = set(issue["keys"])
    kind = issue["code"]
    if kind == "conflicting_strengths":
        return bool(keys & set(find_strengths(text)))
    if kind == "conflicting_forms":
        return bool(keys & set(find_forms(text)))
    if kind == "multiple_products":
        words = {word.lower() for word in re.findall(r"[^\W\d_]{3,}", _clean(text))}
        return any(SequenceMatcher(None, key, word).ratio() >= 0.8 for key in keys for word in words)
    if kind == "lot_not_extracted":
        pieces = {normalize_lot(piece) for piece in re.split(r"[\s,،;]+", _clean(text)) if piece}
        return bool(keys & pieces)
    return False


def _display(word: str, line: str) -> str:
    """الاسم بنفس كتابته في السطر (Amoxicillin لا amoxicillin)."""
    match = re.search(re.escape(word), _clean(line), re.IGNORECASE)
    return match.group(0) if match else word


def _merge_similar(names: dict) -> dict:
    """«Amoxicilin» و«amoxicillin» اسم واحد مكتوب بخطأ إملائي، لا مستحضران."""
    merged = {}
    for word, value in names.items():
        if not any(SequenceMatcher(None, word, kept).ratio() >= 0.8 or word.startswith(kept) or kept.startswith(word)
                   for kept in merged):
            merged[word] = value
    return merged


def _agent_items(notice: dict, field: str) -> list:
    return [item for item in notice.get(field) or [] if isinstance(item, dict)]


def check_notice(raw_text: str, notice: dict, clarifications: list = None) -> dict:
    """يعيد checks: blocking (يوقف المطابقة) و doubts (للعرض) و dangers (محتوى خطر)."""
    text = original_notice(raw_text, clarifications)
    blocking, doubts = [], []

    names = {word: (_display(word, line), line) for word, line in find_products(text).items()}
    others = _agent_items(notice, "other_products")
    if others:  # الوكيل قال إن في مستحضراً آخر: نضيف الأساسي والآخرين
        main = _product_word(notice.get("product") or "")
        if main:
            names.setdefault(main, (main, (notice.get("quotes") or {}).get("product", "")))
        for item in others:
            word = _product_word(item.get("name", ""))
            if word:
                names.setdefault(word, (item.get("name", ""), item.get("quote", "")))
    names = _merge_similar(names)
    if len(names) > 1:
        shown = [value[0] for value in names.values()]
        blocking.append(_issue("multiple_products",
                               f"البلاغ يذكر أكثر من مستحضر ({'، '.join(shown)}). القضية الواحدة تعالج مستحضراً واحداً، فحدّد المقصود أو افصل البلاغ.",
                               names, list(names)))

    strengths = find_strengths(text)
    if len(strengths) > 1:
        shown = [value[0] for value in strengths.values()]
        blocking.append(_issue("conflicting_strengths",
                               f"البلاغ يذكر أكثر من تركيز ({'، '.join(shown)}). قد يكون تناقضاً أو أكثر من مستحضر، فحدّد التركيز المقصود.",
                               strengths, list(strengths)))

    forms = find_forms(text)
    if len(forms) > 1:
        shown = [value[0] for value in forms.values()]
        blocking.append(_issue("conflicting_forms",
                               f"البلاغ يذكر أكثر من شكل صيدلاني ({'، '.join(shown)}). حدّد الشكل المقصود.",
                               forms, list(forms)))

    extracted = set(notice.get("lots_normalized") or [normalize_lot(lot) for lot in notice.get("lots") or []])
    if extracted:
        mentioned = find_lot_mentions(text)
        unextracted = {key: value for key, value in mentioned.items() if key not in extracted}
        if unextracted:
            shown = [value[0] for value in unextracted.values()]
            blocking.append(_issue("lot_not_extracted",
                                   f"رقم دفعة مذكور في البلاغ ولم يدخل قائمة الدفعات ({'، '.join(shown)}). أكّد الدفعات المقصودة.",
                                   unextracted, list(unextracted)))

    expiries = find_expiries(text)
    if len(expiries) > 1 and len(extracted) <= 1:
        doubts.append(_issue("conflicting_expiry",
                             f"البلاغ يذكر أكثر من تاريخ انتهاء لدفعة واحدة ({'، '.join(v[0] for v in expiries.values())}). راجعه قبل الاعتماد.",
                             expiries, []))

    for item in _agent_items(notice, "uncertainties"):
        note = str(item.get("note_ar") or "").strip()
        if note:
            doubts.append({"code": "agent_uncertainty", "message_ar": note, "field": item.get("field"),
                           "quotes": [_quote(item["quote"])] if item.get("quote") else [], "keys": [], "source": "agent"})

    resolved = []
    multi = next((issue for issue in blocking if issue["code"] == "multiple_products"), None)
    if multi and not _resolved(multi, clarifications):
        # قبل حسم المستحضر: باقي التعارضات نتيجة له، فرسالة واحدة أوضح
        blocking = [multi]
    elif multi:
        # بعد حسم المستحضر: التراكيز والأشكال والدفعات الأخرى تبقى ظاهرة للمراجعة، لا تختفي
        blocking.remove(multi)
        resolved.append({**multi, "message_ar": "حسمه توضيح الصيدلي: " + multi["message_ar"]})
        for issue in list(blocking):
            blocking.remove(issue)
            resolved.append({**issue, "message_ar": "راجع بعد اختيار المستحضر: " + issue["message_ar"]})
    for issue in list(blocking):
        if _resolved(issue, clarifications):
            blocking.remove(issue)
            resolved.append({**issue, "message_ar": "حسمه توضيح الصيدلي: " + issue["message_ar"]})
    return {"blocking": blocking, "doubts": doubts + resolved, "dangers": find_dangers(text)}


def find_related_cases(case: dict, all_cases: list) -> list:
    """قضايا أخرى لنفس المستحضر وبدفعة مشتركة، أو بنفس نص البلاغ."""
    notice = case.get("notice") or {}
    lots = set(notice.get("lots_normalized") or [])
    word = _product_word(notice.get("product") or "")
    text = _key(original_notice(case.get("raw_text"), case.get("clarifications")))
    related = []
    for other in all_cases:
        if other.get("case_id") == case.get("case_id"):
            continue
        other_notice = other.get("notice") or {}
        same_text = bool(text) and _key(original_notice(other.get("raw_text"), other.get("clarifications"))) == text
        shared = sorted(lots & set(other_notice.get("lots_normalized") or []))
        same_product = bool(word) and _product_word(other_notice.get("product") or "") == word
        if same_text or (shared and same_product):
            related.append({"case_id": other.get("case_id"), "state": other.get("state"),
                            "shared_lots": shared, "same_text": same_text})
    # نفس النص أولاً، ثم القضايا المفتوحة (هي التي قد تحجز نفس المخزون)
    related.sort(key=lambda item: (not item["same_text"], item["state"] == "closed"))
    return related[:3]


def apply_checks(case: dict, notice: dict, all_cases: list = None) -> dict:
    """يضيف checks للبلاغ، ويوقف المطابقة عند المشاكل الحاجبة. يعدّل notice ويعيده."""
    checks = check_notice(case.get("raw_text"), notice, case.get("clarifications"))
    checks["related_cases"] = find_related_cases({**case, "notice": notice}, all_cases or [])
    notice["checks"] = checks
    notice["needs_clarification"] = bool(notice.get("missing")) or bool(checks["blocking"])
    return notice
