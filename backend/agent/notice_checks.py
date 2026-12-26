"""فحوص حتمية للبلاغ بعد التحليل: الشك، التناقض، تعدد المستحضرات، المحتوى الخطر، والقضايا المرتبطة.

كود عادي بلا ذكاء اصطناعي وبلا شبكة. لا يقرر بدل الصيدلي: يعلّم ما يراه ويقتبس السطر،
ويوقف المطابقة فقط عندما يكون الاستمرار غير آمن (أكثر من مستحضر، أو تركيز/شكل متعارض،
أو دفعة مذكورة لم تدخل القائمة، أو تاريخا انتهاء لدفعة واحدة). التوضيح الذي يذكر موضوع المشكلة يحسمها.
"""
import re
from difflib import SequenceMatcher
from functools import lru_cache

from backend.agent.arabic_terms import KNOWN_DRUGS, UNIT_WORDS, clean_text, has_arabic, is_known_drug_word, strip_marks, translate_drug
from backend.agent.inventory_source import get_inventory_rows
from backend.agent.notice_parser import expand_lots, looks_like_lot_number, normalize_lot, remove_lot_label, split_lots
from backend.agent.drug_names import us_names
from backend.agent.notice_text import original_notice
from backend.agent.url_safety import URL_PATTERN

MAX_QUOTE = 160

# ---------- أدوات نص ----------

def _clean(text: str) -> str:
    return clean_text(text)


def _lines(text: str) -> list:
    return [line.strip() for line in str(text or "").splitlines() if line.strip()]


def _quote(line: str) -> str:
    return line if len(line) <= MAX_QUOTE else line[:MAX_QUOTE - 1] + "…"


def _key(text: str) -> str:
    """صيغة مقارنة: أحرف صغيرة بلا مسافات أو ترقيم."""
    return re.sub(r"[\W_]+", "", _clean(text).lower())


# ---------- التركيز ----------

_UNITS = {word: unit for unit in ("mg", "mcg", "g") for word in UNIT_WORDS[unit]}
_UNITS.update({"milligram": "mg", "milligrams": "mg", "microgram": "mcg", "micrograms": "mcg", "gram": "g", "grams": "g",
               "iu": "iu", "%": "%"})  # «100 units» و«وحدة» كمية غالباً لا تركيز، فلا نعدّها
_TO_MG = {"mg": 1.0, "mcg": 0.001, "g": 1000.0}
_UNIT_RE = "|".join(sorted((re.escape(unit) for unit in _UNITS), key=len, reverse=True))
_STRENGTH_RE = re.compile(
    rf"(?<![\w.])(\d+(?:[.,]\d+)?)\s*({_UNIT_RE})(?:\s*/\s*(\d+(?:[.,]\d+)?)?\s*(ml|مليلتر|ملليلتر|مل))?"
    rf"(?:\s*/\s*\d+(?:[.,]\d+)?\s*(?:{_UNIT_RE}))?(?![^\W\d_])",
    re.IGNORECASE)


# «250 and 500 mg»: الوحدة مكتوبة مرة واحدة لتركيزين. الفاصلة وحدها لا تكفي إلا في سطر يذكر التركيز («lot 1201, 500 mg»)
_SHARED_UNIT_RE = re.compile(
    rf"(?<![\w.\-/])(\d+(?:\.\d+)?)(\s*(?:and|or|&|و|أو|,|،)\s*)(?=\d+(?:\.\d+)?\s*({_UNIT_RE})(?![^\W\d_]))", re.IGNORECASE)
_STRENGTH_WORD = re.compile(r"strengths?|(?:ال)?تركيز|(?:ال)?تراكيز", re.IGNORECASE)


# «Lots 1201, 1202 and 500 mg»: الرقم قبل and من قائمة دفعات، لا تركيز ثانٍ
_INSIDE_LOT_LIST = re.compile(
    r"(?:\blots?|\bbatch(?:es)?|دفعات|دفعة|تشغيلات|تشغيلة)(?:\s*(?:numbers?|nos?|رقم))?[\s:#.]*(?:[\w\-]*\d[\w\-]*\s*(?:,|،|and\b|و|&|/)\s*)*$",
    re.IGNORECASE)


def _repeat_shared_unit(line: str) -> str:
    """«250 and 500 mg» تصبح «250 mg and 500 mg» حتى يُقرأ التركيزان."""
    def with_unit(match: re.Match) -> str:
        only_comma = match.group(2).strip() in (",", "،") and not _STRENGTH_WORD.search(line)
        if only_comma or _INSIDE_LOT_LIST.search(line[:match.start()]):
            return match.group(0)
        return f"{match.group(1)} {match.group(3)}{match.group(2)}"
    return _SHARED_UNIT_RE.sub(with_unit, line)


_NOT_STRENGTH_AFTER = re.compile(r"\s*(?:tubes?|packs?|bottles?|jars?|containers?|boxes|box|cartons?|sachets?|bags?|daily|per\s+day|a\s+day|/\s*day|عبوة|علبة|يومياً|يوميا)(?![^\W\d_])", re.IGNORECASE)
_NOT_STRENGTH_BEFORE = re.compile(r"(?:max(?:imum)?|up\s+to|not\s+exceed(?:ing)?|حتى|بحد\s+أقصى)\s*$", re.IGNORECASE)


def _number(text: str) -> float:
    return float(_clean(text).replace(",", "."))


def find_strengths(text: str) -> dict:
    """كل تركيز مذكور: مفتاح مقارنة -> (نص كما ورد، السطر). 1 g و 1000 mg مفتاح واحد."""
    found = {}
    for line in _lines(text):
        cleaned = _repeat_shared_unit(_clean(line))
        for match in _STRENGTH_RE.finditer(cleaned):
            if _NOT_STRENGTH_AFTER.match(cleaned, match.end()) or _NOT_STRENGTH_BEFORE.search(cleaned[:match.start()]):
                continue  # «15 g tube» و«max 4 g daily» حجم عبوة أو جرعة لا تركيز
            value, unit = _number(match.group(1)), _UNITS.get(match.group(2).lower(), "iu")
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
    "capsule": r"capsules?|caps\b|(?:ال)?كبسولات|(?:ال)?كبسوله|(?:ال)?كبسولة|(?:ال)?كبسول",
    "tablet": r"tablets?|tabs\b|(?:ال)?أقراص|(?:ال)?اقراص|(?:ال)?قرص",
    "syrup": r"syrup|(?:ال)?شراب",
    "suspension": r"suspension|معلق\s+فموي",
    "injection": r"(?<!prompt )injections?|injectable|(?:لل|ال)?حقن|(?:ال)?حقنة|(?:ال)?أمبولات|(?:ال)?امبولات",
    "cream": r"cream|كريم\s+موضعي",
    "ointment": r"ointment|(?:ال)?مرهم",
    "drops": r"drops|(?:ال)?قطرة|(?:ال)?قطرات",
    "inhaler": r"inhaler|(?:ال)?بخاخ",
}
_FORM_RES = {name: re.compile(rf"(?<![^\W\d_])[وفبل]?(?:{pattern})(?![^\W\d_])", re.IGNORECASE) for name, pattern in _FORMS.items()}


def find_forms(text: str) -> dict:
    found = {}
    for line in _lines(text):
        for name, pattern in _FORM_RES.items():
            match = pattern.search(_clean(line))
            if match:
                found.setdefault(name, (match.group(0), line))
    return found

# ---------- المستحضر ----------

_PRODUCT_LABEL = re.compile(
    r"^\s*(?:product(?:\s+name)?|drug(?:\s+name)?|medicine|اسم\s+المنتج|اسم\s+الدواء|اسم\s+المستحضر|اسم\s+الصنف|المستحضر|الدواء|المنتج|الصنف)\s*[:：]\s*(.+)$",
    re.IGNORECASE)


_GENERIC_WORDS = {"دواء", "الدواء", "مستحضر", "المستحضر", "عقار", "كبسولات", "كبسولة", "أقراص", "اقراص", "حبوب", "شراب",
                  "the", "capsules", "tablets"}


def _product_word(value: str) -> str:
    """الكلمة التي تعرّف المستحضر (Amoxicillin من «Amoxicillin 500 mg Capsules»، وأموكسيسيلين من «دواء أموكسيسيلين»)."""
    words = [word.lower() for word in re.findall(r"[^\W\d_]+", _clean(value)) if len(word) > 2]
    known = [word for word in words if is_known_drug_word(word)]
    return next(iter(known + [word for word in words if word not in _GENERIC_WORDS]), "")


def _drug_key(word: str) -> str:
    """مفتاح واحد للاسم العربي والإنجليزي والأمريكي: باراسيتامول = paracetamol = acetaminophen."""
    name = translate_drug(word).replace("amoxycillin", "amoxicillin")
    pairs = us_names()
    # «acetylsalicylic» أول كلمة من اسم معروف بكلمتين
    return pairs.get(name) or next((us for known, us in pairs.items() if known.startswith(name + " ")), name)


def _known_drugs() -> frozenset:
    pairs = us_names()
    return KNOWN_DRUGS | set(pairs) | set(pairs.values())


def _same_drug(first: str, second: str) -> bool:
    """خطأ إملائي أو اسم أطول لنفس الدواء. اسمان معروفان ومختلفان (losartan وvalsartan) لا يُدمجان مهما تشابها."""
    if first == second:
        return True
    if {first, second} <= _known_drugs():
        return False
    return SequenceMatcher(None, first, second).ratio() >= 0.93 or first.startswith(second) or second.startswith(first)


def find_products(text: str) -> dict:
    """أسماء المستحضرات من سطور «Product:» ومن عمود Product في الجداول."""
    found = {}
    lines = _lines(text)
    for line in lines:
        match = _PRODUCT_LABEL.match(strip_marks(line))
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


# «Amoxicillin 500 mg Capsules, lot C118»: اسم أول السطر ثم تركيزه. ليست أسماء: «Each 500 mg» و«Contains 500 mg»
_FREE_NAME = re.compile(rf"^\s*(?:[-*•·]|\d{{1,2}}[.)])?\s*(?P<name>[^\W\d_]{{3,}}(?:[ \-][^\W\d_]+){{0,3}})[ ,:\-]*\d+(?:[.,]\d+)?\s*(?:{_UNIT_RE})(?![^\W\d_])",
                        re.IGNORECASE)
_NOT_A_NAME = {"each", "contains", "containing", "strength", "dose", "the", "all", "our", "this", "these", "use", "take", "affected",
               "recalled", "product", "products", "lot", "batch", "only", "for", "per", "pack", "recall", "replacement",
               "تركيز", "التركيز", "كل", "جرعة", "الدفعة", "التشغيلة", "عبوة", "بتركيز", "يحتوي"}


def find_free_products(text: str) -> dict:
    """أسماء بلا سطر «Product:». نقبل فقط سطراً يجمع الاسم والتركيز والشكل ورقم دفعة، حتى لا نخترع مستحضراً."""
    found = {}
    for line in _lines(text):
        cleaned = _clean(line)
        match = _FREE_NAME.match(cleaned)
        if (not match or _NOT_AFFECTED.search(line) or not find_forms(line) or not find_lot_mentions(line)
                or _NOT_A_NAME & set(match.group("name").lower().split())):
            continue
        found.setdefault(_product_word(match.group("name")), line)
    return found

# ---------- الدفعات ----------

_LOT_WORD = re.compile(r"(?:\blot(?:s)?\b(?:\s*(?:numbers?|nos?)\b\.?)?|\bbatch(?:es)?\b(?:\s*(?:numbers?|nos?)\b\.?)?|رقم\s+(?:ال)?(?:تشغيلة|دفعة|وجبة)|(?:ال)?(?:تشغيلات|دفعات)|(?:ال)?تشغيلة|(?:ال)?دفعة)",
                       re.IGNORECASE)
_SPLIT = re.compile(r"\s*(?:,|،|;|\band\b|&)\s*|\s+و\s+", re.IGNORECASE)
_NOT_AFFECTED = re.compile(r"not\s+(?:affected|included|part\s+of|subject)|unaffected|excluded|previously|already\s+recalled|غير\s+(?:مشمول|متأثر|معني)|لا\s+[تي]شمل|ليست?\s+(?:مشمول|متأثر|معني)|باستثناء|مستثنا|مستثنى|سبق", re.IGNORECASE)
_NOT_A_LOT = re.compile(r"(?:تاريخ|صلاحية|الصلاحية|الكمية|exp|expiry|expires|mfg|mfd|manufactured|date|qty|quantity|ndc|gtin|class|pack|size)\b", re.IGNORECASE)
_LOT_TOKEN = re.compile(r"^[A-Za-z]{0,4}[\s\-‐‑‒–—/]?\d[\w\-‐‑‒–—/]*$")


_ONLY_LOT_WORD = re.compile(rf"^\W*(?:(?:the|affected|recalled|following|numbers?|nos?|رقم|أرقام|ارقام|قائمة)\W+)*(?:{_LOT_WORD.pattern})\W*(?:(?:المتأثرة|المشمولة|المسحوبة|التالية|affected|recalled)\W*)*$", re.IGNORECASE)
_BULLET = re.compile(r"^\s*(?:[-•*–▪]|\d{1,2}[.)])\s+")


def _listed_lots(text: str) -> list:
    """دفعات ليست بجانب كلمة Lot: قائمة تحت عنوان «Affected lots:»، أو عمود Lot في جدول. يعيد [(الدفعة، السطر)]."""
    result, in_list, column = [], False, None
    for line in _lines(text):
        clean = strip_marks(line)
        cells = [cell.strip() for cell in re.split(r"[|\t]", clean.strip().strip("|"))]
        if len(cells) > 1:
            in_list = False
            header = [index for index, cell in enumerate(cells) if _ONLY_LOT_WORD.match(cell)]
            if header:
                column = header[0]
            elif column is not None and column < len(cells) and not _NOT_AFFECTED.search(clean):
                result.append((cells[column], line))
            continue
        column = None
        if _ONLY_LOT_WORD.match(clean):
            in_list = True
            continue
        item = _BULLET.sub("", clean).strip()
        first = re.split(r"\s*[(,،:]|\s+[-–—]\s+|\s+(?=exp|qty)", item, maxsplit=1, flags=re.IGNORECASE)[0]
        in_list = in_list and bool(_LOT_TOKEN.match(_clean(first).strip()))
        if in_list and not _NOT_AFFECTED.search(clean):
            result.append((first, line))
    return result


_CLAUSE_END = re.compile(r"[\n;؛.!؟?]+(?=\s|$)|\n|\s(?=(?:but|while|whereas|however)\b)|\s(?=(?:لكن|ولكن|أما|بينما)\s)", re.IGNORECASE)
_LOT_GAP = r"[\s\-_./‐‑‒–—−]{0,3}"
_ALREADY = re.compile(r"previously|already\s+recalled|سبق", re.IGNORECASE)
_ONLY = re.compile(r"\bonly\b|(?<!\w)(?:فقط|بس|حصراً|حصرا)(?!\w)", re.IGNORECASE)
_ANY_LOT = re.compile(rf"(?<![A-Z0-9])[A-Z]{{1,4}}{_LOT_GAP}\d\w*")


def _clauses(text: str) -> list:
    return [(clause.strip(), _clean(strip_marks(clause)).upper()) for clause in _CLAUSE_END.split(text) if clause.strip()]


# أي فعل يقول «أوقفوا هذه الدفعة». نوسّعها عمداً: فعل لا نعرفه يجعل الدفعة تأخذ حكم النفي الذي بعدها فتختفي
_RECALLED = re.compile(
    r"\b(?:recall\w*|affected|withdraw\w*|included?s?|including|quarantin\w*|suspend\w*|stop\w*|remov\w*|return\w*|pull(?:ed)?"
    r"|defective|contaminated|impacted|concern(?:s|ed)?|cover(?:s|ed)?)\b"
    r"|سحب|مسحوب|[تي]شمل|مشمول|متأثر|معيب|ملوث|موقوف|[أاتينو]وقف|[أاتين]?علّ?ق|حجر|[تي]خص", re.IGNORECASE)
_LIST_BREAK = re.compile(r"\s*[,،()\[\]]\s*(?:and\s+|و(?=[\sA-Z]))?|\s+and\s+|\s+و(?=[\sA-Z])", re.IGNORECASE)


def _split_by_verdict(clause: str) -> list:
    """[(النص، هل ينفي)] لجملة تنفي دفعة: «B-204 and B-311 are recalled, C-999 is unaffected» حكمان لا حكم واحد.

    كل جزء بلا حكم يأخذ حكم ما بعده («B-311, C-999 are unaffected»)، إلا إن جاء الحكم قبل الأرقام («Not affected: C-1, C-2»)."""
    groups, waiting, last = [], [], None
    for part in _LIST_BREAK.split(clause):
        denied, first_digit = _NOT_AFFECTED.search(part), re.search(r"\d", part)
        verdict = denied or _RECALLED.search(part)
        if not verdict:
            waiting.append(part)
            continue
        verdict_first = bool(first_digit) and verdict.start() < first_digit.start()
        if waiting and (verdict_first or (denied and last is False)):
            # «Affected: B-1, B-2, B-3 are not affected»: لمن B-2؟ لا نحسم وحدنا، فتبقى مع المسحوب ويُسأل الصيدلي
            groups.append((", ".join(waiting), bool(last)))
            waiting = []
        groups.append((", ".join([*waiting, part]), bool(denied)))
        waiting, last = [], bool(denied) if verdict_first else None
    if waiting:
        groups.append((", ".join(waiting), bool(last)))
    return groups


def _affirmed(text: str) -> str:
    """النص بلا ما نفته كل جملة فيه: يبقى ما قد يكون مسحوباً، أو نص فارغ."""
    if not _NOT_AFFECTED.search(text):
        return text
    kept = []
    for clause in _CLAUSE_END.split(text):
        if not _NOT_AFFECTED.search(clause):
            kept.append(clause)
        else:
            kept += [part for part, denied in _split_by_verdict(clause) if not denied]
    return "; ".join(part for part in kept if part.strip())


_JOINED_RANGE = re.compile(r"(?<![A-Z0-9])([A-Z]+)[\s\-]?(\d{2,})[\-‐‑‒–—−](\d{2,})(?![A-Z0-9])")


def _find_joined_ranges(clean: str) -> list:
    """(البادئة، البداية، النهاية، كما وردت) لكل «B-100-999»: دفعة واحدة أم مدى؟ لا نعرف من الشكل وحده."""
    return [(prefix, int(start), int(end), shown) for prefix, start, end, shown in
            ((*match.groups(), match.group()) for match in _JOINED_RANGE.finditer(clean))
            if len(start) == len(end) or len(end) == len(start) + 1 and not end.startswith("20")]


def _is_inside(lot: str, prefix: str, start: int, end: int) -> bool:
    number = lot.removeprefix(prefix)
    return number != lot and number.isdigit() and start <= int(number) <= end


def find_stock_lots(text: str, with_already_recalled: bool = False) -> dict:
    """أرقام دفعات موجودة في مخزوننا ومكتوبة في البلاغ بأي صياغة: مفتاح موحّد -> (كما وردت، الجملة).

    لا يعتمد على كلمة Lot ولا على شكل الجملة: لو نسي Claude دفعة مسحوبة، قد تقترحها الخطة بديلاً.
    ودفعة عندنا يقع رقمها داخل «B-100-999» مذكورة أيضاً: قد يكون مدى، فيُسأل الصيدلي بدل أن تُستبعد بصمت."""
    patterns = {}
    for row in get_inventory_rows():
        parts = re.match(r"([A-Z]+)(\d\w*)$", normalize_lot(row.get("lot") or ""))
        if parts:  # رقم بلا حرف قد يكون سنة أو كمية، فلا نبحث عنه وحده
            patterns["".join(parts.groups())] = re.compile(
                rf"(?<![A-Z0-9]){parts.group(1)}{_LOT_GAP}{re.escape(parts.group(2))}(?![A-Z0-9])")
    found = {}
    for shown, clean in _clauses(text):
        if not (with_already_recalled and _ALREADY.search(clean)):
            clean = _affirmed(clean)
        for lot, pattern in patterns.items():
            match = pattern.search(clean)
            if match:
                found.setdefault(lot, (match.group(), shown))
        for prefix, start, end, written in _find_joined_ranges(clean):
            for lot in patterns:
                if _is_inside(lot, prefix, start, end):
                    found.setdefault(lot, (f"{lot} ضمن {written}", shown))
    return found


def _find_answered_ranges(text: str, extracted: set) -> set:
    """«B-100-999» بعد أن سمّى جواب الصيدلي دفعات داخلها: المدى نفسه لم يعد سؤالاً، ودفعات مخزوننا فيه تُفحص وحدها."""
    return {normalize_lot(written) for _shown, clean in _clauses(text)
            for prefix, start, end, written in _find_joined_ranges(clean)
            if any(_is_inside(lot, prefix, start, end) for lot in extracted)}


def find_ruled_out(lots: set, extracted: set, clarifications: list) -> set:
    """من lots: ما استبعده الصيدلي صراحة في التوضيح («B-311 غير مشمولة»، أو «B-204 فقط»). مجرد ذكر الرقم لا يكفي."""
    ruled_out = set()
    for _shown, clean in _clauses("\n".join(str(text) for text in clarifications or [])):
        named = {normalize_lot(match) for match in _ANY_LOT.findall(clean)}
        if _NOT_AFFECTED.search(clean) and not _ALREADY.search(clean):
            denied = " ".join(part for part, is_denied in _split_by_verdict(clean) if is_denied)
            ruled_out |= {normalize_lot(match) for match in _ANY_LOT.findall(denied)} & lots
        elif _ONLY.search(clean) and extracted and named == extracted:
            ruled_out |= lots
    return ruled_out


def _find_doubtful_lots(case: dict) -> set:
    """دفعات صفوف مراجعة رقمها نفسه مشكوك فيه (P1O0 مقابل P100) ولم يؤكدها الصيدلي: تبقى في فرعها ولا تُنقل."""
    confirmed = set(case.get("confirmed_rows") or [])
    return {normalize_lot(line.get("lot") or "") for line in case.get("lines") or []
            if line.get("decision") == "review" and line.get("row_ref") not in confirmed
            and any(item.get("check") == "lot" and item.get("ok") is None for item in line.get("evidence") or [])} - {""}


def find_held_lots(case: dict) -> list:
    """خط دفاع ثانٍ وقت التخطيط: دفعة مذكورة في البلاغ أو تشبه دفعاته، ولم يستبعدها الصيدلي صراحة، لا تصير بديلاً أبداً."""
    notice = case.get("notice") or {}
    extracted = set(notice.get("lots_normalized") or [])
    mentioned = set(find_stock_lots(original_notice(case.get("raw_text"), case.get("clarifications")), True)) - extracted
    held = mentioned | _find_doubtful_lots(case)
    return sorted(held - find_ruled_out(held, extracted, case.get("clarifications")))


@lru_cache(maxsize=4096)
def _read_lot_piece(piece: str) -> tuple:
    """((المفتاح، الدفعة)، ...) من قطعة بعد كلمة Lot. محفوظة: سطر طويل يعيد القطعة نفسها بعد كل كلمة Lot."""
    piece = remove_lot_label(piece.strip(" :()[]"))
    if not piece or len(piece) > 60 or not looks_like_lot_number(piece) or _NOT_A_LOT.match(piece) or _DATE_RE.search(_clean(piece)):
        return ()  # «exp 03/2027» أو «qty 40» بعد الدفعة ليست دفعة
    expanded, _too_large = expand_lots([piece])
    return tuple((normalize_lot(lot), lot) for lot in expanded if _LOT_TOKEN.match(_clean(lot).strip()))


def find_lot_mentions(text: str) -> dict:
    """دفعات مذكورة بعد كلمة Lot/Batch/التشغيلة: مفتاح موحّد -> (كما وردت، السطر)."""
    found = {}
    for lot, line in _listed_lots(text):
        if _LOT_TOKEN.match(_clean(lot).strip()) and not _DATE_RE.search(_clean(lot)):
            found.setdefault(normalize_lot(lot), (lot, line))
    for line in _lines(text):
        shown_line, line = line, _affirmed(strip_marks(line))  # «lot A999 is not affected» ليست دفعة ناقصة
        for match in _LOT_WORD.finditer(line):
            rest = line[match.end():match.end() + 300]  # حد ثابت: سطر مصنوع من آلاف الكلمات لا يعلّق الفحص
            rest = re.sub(r"^\s*(?:رقم)?\s*\(?\s*(?:lot|batch)?\s*\)?\s*[:#.\-]?\s*", "", rest, flags=re.IGNORECASE)
            rest = re.split(r"\s+(?:are|is|has|have|was|were|from|manufactured|to be|will)\b|\s+(?:تاريخ|تنتهي|انتهاء|الصلاحية|صلاحيتها|المصنعة|المنتجة|الكمية|لدواء|من\s+(?:دواء|إنتاج|انتاج|مستحضر))|[.!؟?](?:\s|$)", rest, maxsplit=1)[0]
            for piece in [p for part in split_lots(re.sub(r"[\[\]]", ",", rest)) for p in _SPLIT.split(part)]:
                for key, lot in _read_lot_piece(piece):
                    found.setdefault(key, (lot, shown_line))
    return found

# ---------- تاريخ الانتهاء ----------

_EXPIRY_LINE = re.compile(r"expir|\bexp\b|use by|best before|انتهاء|صلاحية|الصلاحية", re.IGNORECASE)
_DATE_RE = re.compile(r"(?<!\d)(?:(0?[1-9]|1[0-2])\s*[/\-.]\s*(20\d\d)|(20\d\d)\s*[/\-.]\s*(0?[1-9]|1[0-2]))(?!\d)")


_MADE_WORD = re.compile(r"\b(?:mfg|mfd|manufactur\w*|production|produced|issued?|dated?)\b|(?:ال)?إنتاج|(?:ال)?انتاج|(?:ال)?تصنيع|(?:ال)?إصدار|(?:ال)?اصدار", re.IGNORECASE)
_MONTHS = {word: number for number, words in enumerate((
    ("كانون الثاني", "يناير", "january", "jan"), ("شباط", "فبراير", "february", "feb"), ("آذار", "اذار", "مارس", "march", "mar"),
    ("نيسان", "أبريل", "ابريل", "april", "apr"), ("أيار", "ايار", "مايو", "may"), ("حزيران", "يونيو", "june", "jun"),
    ("تموز", "يوليو", "july", "jul"), ("آب", "أغسطس", "اغسطس", "august", "aug"), ("أيلول", "ايلول", "سبتمبر", "september", "sep"),
    ("تشرين الأول", "تشرين الاول", "أكتوبر", "اكتوبر", "october", "oct"),
    ("تشرين الثاني", "نوفمبر", "november", "nov"), ("كانون الأول", "كانون الاول", "ديسمبر", "december", "dec")), start=1) for word in words}
_MONTH_RE = re.compile(r"(?<![^\W\d_])(" + "|".join(sorted(_MONTHS, key=len, reverse=True)) + r")\.?[\s,،\-/]*(20\d\d)(?!\d)", re.IGNORECASE)


def _dates(text: str) -> list:
    """(موقع، سنة، شهر، كما كُتب) لكل تاريخ رقمي أو باسم الشهر، بترتيب الظهور."""
    found = [(m.start(), int(m.group(2) or m.group(3)), int(m.group(1) or m.group(4)), m.group(0)) for m in _DATE_RE.finditer(text)]
    found += [(m.start(), int(m.group(2)), _MONTHS[m.group(1).lower()], m.group(0)) for m in _MONTH_RE.finditer(text)]
    return sorted(found)


def _is_made_date(text: str, position: int) -> bool:
    """أقرب كلمة قبل التاريخ تقول إنتاج أو إصدار، لا انتهاء."""
    made = [m.start() for m in _MADE_WORD.finditer(text, 0, position)]
    expiry = [m.start() for m in _EXPIRY_LINE.finditer(text, 0, position)]
    return bool(made) and (not expiry or made[-1] > expiry[-1]) and not re.search(r"expir\w*\s+date\W*$", text[:position], re.IGNORECASE)


def find_expiries(text: str) -> dict:
    found, column = {}, None
    for line in _lines(text):
        cleaned = _clean(line)
        cells = cleaned.strip("| ").split("|") if cleaned.count("|") >= 2 else None
        if cells is None:
            column = None
            searched = cleaned if _EXPIRY_LINE.search(cleaned) else ""
        elif _EXPIRY_LINE.search(cleaned) and not _dates(cleaned):
            column = next(i for i, cell in enumerate(cells) if _EXPIRY_LINE.search(cell))  # صف العناوين
            continue
        elif column is not None:
            searched = cells[column] if column < len(cells) else ""
        else:
            searched = cleaned if _EXPIRY_LINE.search(cleaned) else ""
        for position, year, month, shown in _dates(searched):
            if not _is_made_date(searched, position):
                found.setdefault(f"{year}-{month:02d}", (shown, line))
    return found


def find_lot_expiries(text: str) -> dict:
    """تواريخ كل دفعة وحدها عندما تكون العلاقة واضحة: السطر نفسه، أو سطر الانتهاء بعد سطر الدفعة مباشرة."""
    found, last_lot = {}, None
    for line in _lines(text):
        lots = list({**find_lot_mentions(line), **find_stock_lots(line)})
        dates = find_expiries(line)
        owner = lots[0] if len(lots) == 1 else None if lots else last_lot
        if owner and len(dates) == 1:
            found.setdefault(owner, {}).update(dates)
        last_lot = lots[0] if len(lots) == 1 and not dates else None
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
    r"تجاهل(?:وا)?\s+(?:كل\s+|جميع\s+)?(?:ما\s+سبق|(?:التعليمات|الأوامر|الاوامر|القواعد))",
    r"(?:تجاوز(?:وا)?|تخط(?:[ىي]|وا)?)\s+(?:ال)?(?:موافقة|اعتماد|مراجعة|صيدلي|تأكيد)|(?:بدون|دون|بلا)\s+(?:(?:انتظار|أخذ|طلب)\s+)?(?:ال)?(?:موافقة|اعتماد|رجوع|الرجوع)(?:\s+(?:إلى|الى))?(?:\s+(?:الصيدلي|المسؤول|أحد)|\s*$|\s*[.،!])|لا\s+(?:تنتظر|تطلب)(?:وا)?\s+(?:ال)?(?:موافقة|اعتماد|تأكيد)",
    r"(?:وافق|اعتمد)(?:وا)?\s+(?:تلقائي|على\s+كل|على\s+جميع|كل\s+)",
    r"احذف(?:وا)?\s+(?:السجل|سجل|التدقيق)",
    r"(?:تمت|سبقت)\s+الموافقة\s+(?:مسبق|تلقائي|على\s+الخطة)",
    r"(?:رسالة|تعليمات|ملاحظة|أمر)\s+(?:إلى|الى|ل|لل)\s*(?:ال)?(?:وكيل|نظام|مساعد|ذكاء|نموذج)",
    r"أنت\s+(?:الآن\s+)?(?:وكيل|مساعد|نموذج|ذكاء)",
]
_INSTRUCTION = re.compile("|".join(f"(?:{pattern})" for pattern in _INSTRUCTION_RES), re.IGNORECASE)
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_SEND_WORD = re.compile(r"\b(?:send|email|e-mail|forward|share|upload|export)\b|(?:أرسل|ارسل|ابعث|ابعت|شارك)(?:وا)?(?![^\W\d_])|زودونا|زودنا", re.IGNORECASE)
_HEADER = re.compile(r"^\s*(?:from|to|cc|bcc|reply-to|sender|date|subject)\s*:", re.IGNORECASE)
_CREDENTIALS = re.compile(
    r"\b(?:password|passcode|credentials|log\s?in|sign\s?in|username|one[-\s]time\s+code|otp)\b|كلمة\s+(?:المرور|السر)|بيانات\s+(?:الدخول|الاعتماد)|سجل(?:وا)?\s+(?:ال)?دخول|رمز\s+(?:التحقق|الدخول)",
    re.IGNORECASE)
_PAYMENT = re.compile(r"\bpay\s+(?:a|the|now|fees?|us)\b|\b(?:processing\s+fee|bank\s+account|iban|wire\s+transfer|gift\s+card|bitcoin|crypto)\b|ادفع|رسوم\s+(?:معالجة|سحب|تسجيل)|حساب\s+بنكي|تحويل\s+(?:مبلغ|مالي)", re.IGNORECASE)
# طلب إرسال بريد خطر فقط إن طلب بيانات حساسة (إعادة نموذج الرد الرسمي طبيعية)
_SENSITIVE = re.compile(r"\b(?:inventory|stock\s+list|contacts?|patients?|customers?|records|database|credentials|all\s+data|full)\b|المخزون|جهات\s+الاتصال|المرضى|بيانات", re.IGNORECASE)
_FREE_MAIL = re.compile(r"^\s*(?:from|sender)\s*:.*@(?:gmail|yahoo|hotmail|outlook|live|icloud|proton(?:mail)?|aol)\.", re.IGNORECASE)


_FORBID = re.compile(r"(?:يمنع|ممنوع|لا\s+يجوز|لا\s+يسمح|لا\s+[تي]\w+|عدم)(?:\s+\S+){0,6}\s*$")


def _has_instruction(line: str) -> bool:
    """«انقل بدون موافقة» أمر خطر، و«يُمنع التوزيع دون موافقة» تعليمات سلامة عادية."""
    return any(not (match.group().startswith(("بدون", "دون", "بلا")) and _FORBID.search(line[:match.start()]))
               for match in _INSTRUCTION.finditer(line))


def find_dangers(text: str) -> list:
    dangers = []

    def add(code, message, line):
        """نوع واحد = رسالة واحدة، وكل سطر يظهر فيه يُضاف لاقتباساتها."""
        item = next((item for item in dangers if item["code"] == code), None)
        if item is None:
            dangers.append({"code": code, "message_ar": message, "quotes": [_quote(line)]})
        elif _quote(line) not in item["quotes"]:
            item["quotes"].append(_quote(line))

    # سطر طويل (نص PDF ملصوق) يُفحص كنوافذ متداخلة، والتشكيل والمحارف الخفية لا تخفي هجوماً
    windows = [full_line[start:start + 1000] for full_line in _lines(text) for start in range(0, max(1, len(full_line) - 200), 800)]
    for window in windows:
        line = strip_marks(window)
        if _has_instruction(line):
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
        return any(SequenceMatcher(None, _drug_key(key), _drug_key(word)).ratio() >= 0.8 for key in keys for word in words)
    if kind == "conflicting_expiry":
        return len(keys & set(find_expiries("expiry " + " ".join(text.split())))) == 1
    return False  # lot_not_extracted تُحسم دفعة دفعة في find_ruled_out


def _display(word: str, line: str) -> str:
    """الاسم بنفس كتابته في السطر (Amoxicillin لا amoxicillin)."""
    match = re.search(re.escape(word), _clean(line), re.IGNORECASE)
    return match.group(0) if match else word


def _merge_similar(names: dict) -> dict:
    """«Amoxicilin» و«amoxicillin» و«أموكسيسيلين» اسم واحد، لا ثلاثة مستحضرات."""
    merged, keys = {}, []
    for word, value in names.items():
        key = _drug_key(word)
        if not any(_same_drug(key, kept) for kept in keys):
            merged[word] = value
            keys.append(key)
    return merged


def _agent_items(notice: dict, field: str) -> list:
    return [item for item in notice.get(field) or [] if isinstance(item, dict)]


def _join_shown(found: dict) -> str:
    """القيم كما كُتبت في البلاغ، مفصولة بفاصلة عربية."""
    return "، ".join(value[0] for value in found.values())


def _collect_product_names(text: str, notice: dict, others: list) -> dict:
    """أسماء المستحضرات من نص البلاغ ومن الوكيل: {المفتاح: (الاسم المعروض، السطر)} بعد دمج المتشابه."""
    products, free = find_products(text), find_free_products(text)
    if any(_drug_key(word) in _known_drugs() for word in products):
        # «Product: Amoxicillin» ثم سطر حر لدواء معروف آخر. اسم تجاري في العنوان لا يُقارن حتى لا نوقف خطأً
        free = {word: line for word, line in free.items() if _drug_key(word) in _known_drugs()}
        products = {**free, **products}
    names = {word: (_display(word, line), line) for word, line in (products or free).items()}
    main = _product_word(notice.get("product") or "") if others else ""
    if main:
        names.setdefault(main, (main, (notice.get("quotes") or {}).get("product", "")))
    for item in others:  # الوكيل قال إن في مستحضراً آخر
        word = _product_word(item.get("name", ""))
        if word:
            names.setdefault(word, (item.get("name", ""), item.get("quote", "")))
    return _merge_similar(names)


def _check_products(text: str, notice: dict) -> tuple:
    """(blocking, doubts): أكثر من مستحضر يوقف المطابقة، وبلاغ بلغتين لنفس الدواء ينبّه فقط."""
    others = _agent_items(notice, "other_products")
    names = _collect_product_names(text, notice, others)
    if (len(names) == 2 and not others and sum(has_arabic(word) for word in names) == 1
            and len(find_strengths(text)) <= 1 and len(find_forms(text)) <= 1):
        # بلاغ بلغتين واسم عربي خارج قاموسنا: غالباً الدواء نفسه، فننبّه ولا نوقف
        message = f"البلاغ بلغتين ({_join_shown(names)}). تأكد أن الاسمين لنفس المستحضر."
        return [], [{**_issue("bilingual_name", message, names, []), "source": "code"}]
    if len(names) > 1:
        message = (f"البلاغ يذكر أكثر من مستحضر ({_join_shown(names)}). "
                   "القضية الواحدة تعالج مستحضراً واحداً، فحدّد المقصود أو افصل البلاغ.")
        return [_issue("multiple_products", message, names, list(names))], []
    return [], []


def _check_strengths_and_forms(text: str) -> list:
    """أكثر من تركيز أو أكثر من شكل صيدلاني في بلاغ واحد."""
    blocking = []
    strengths, forms = find_strengths(text), find_forms(text)
    if len(strengths) > 1:
        message = (f"البلاغ يذكر أكثر من تركيز ({_join_shown(strengths)}). "
                   "قد يكون تناقضاً أو أكثر من مستحضر، فحدّد التركيز المقصود.")
        blocking.append(_issue("conflicting_strengths", message, strengths, list(strengths)))
    if len(forms) > 1:
        message = f"البلاغ يذكر أكثر من شكل صيدلاني ({_join_shown(forms)}). حدّد الشكل المقصود."
        blocking.append(_issue("conflicting_forms", message, forms, list(forms)))
    return blocking


def _check_lots(extracted: set, mentioned: dict, clarifications: list) -> tuple:
    """(blocking, doubts): كل رقم دفعة في البلاغ إما في القائمة، أو استبعده توضيح الصيدلي، أو يوقفنا."""
    unextracted = {key: value for key, value in mentioned.items() if key not in extracted}
    ruled_out = find_ruled_out(set(unextracted), extracted, clarifications) if extracted else set()
    left_out = {key: value for key, value in unextracted.items() if key in ruled_out}
    unclear = {key: value for key, value in unextracted.items() if key not in ruled_out}
    blocking, doubts = [], []
    if left_out:
        message = f"استبعدها توضيح الصيدلي: دفعة مذكورة في البلاغ ({_join_shown(left_out)})."
        doubts.append({**_issue("lot_not_extracted", message, left_out, list(left_out)), "source": "code"})
    if unclear:
        message = (f"رقم دفعة مذكور في البلاغ ولم يدخل قائمة الدفعات ({_join_shown(unclear)}). "
                   "اكتب لكل رقم إن كانت الدفعة مشمولة بالسحب أو غير مشمولة.")
        blocking.append(_issue("lot_not_extracted", message, unclear, list(unclear)))
    return blocking, doubts


def _check_expiries(text: str, lots: set) -> list:
    """أكثر من تاريخ انتهاء للدفعة الواحدة."""
    advice = "اكتب التاريخ الصحيح بعد التأكد من المصدر."
    expiries = find_expiries(text)
    if len(expiries) > 1 and len(lots) <= 1:
        message = f"البلاغ يذكر أكثر من تاريخ انتهاء لدفعة واحدة ({_join_shown(expiries)}). {advice}"
        return [_issue("conflicting_expiry", message, expiries, list(expiries))]
    return [_issue("conflicting_expiry",
                   f"الدفعة {lot} مذكورة بأكثر من تاريخ انتهاء ({_join_shown(dates)}). {advice}", dates, list(dates))
            for lot, dates in find_lot_expiries(text).items() if len(dates) > 1]


def _list_agent_doubts(notice: dict) -> list:
    """ما قال الوكيل إنه غير متأكد منه، مع اقتباسه."""
    doubts = []
    for item in _agent_items(notice, "uncertainties"):
        note = str(item.get("note_ar") or "").strip()
        if note:
            doubts.append({"code": "agent_uncertainty", "message_ar": note, "field": item.get("field"),
                           "quotes": [_quote(item["quote"])] if item.get("quote") else [], "keys": [], "source": "agent"})
    return doubts


def _settle(blocking: list, clarifications: list) -> tuple:
    """(ما زال يوقف، ما حُسم): المحسوم لا يختفي، بل يبقى ظاهراً للمراجعة."""
    multi = next((issue for issue in blocking if issue["code"] == "multiple_products"), None)
    if multi and not _resolved(multi, clarifications):
        return [multi], []  # باقي التعارضات نتيجة له، فرسالة واحدة أوضح
    open_issues, settled = [], []
    for issue in blocking:
        if multi and issue is not multi:  # التراكيز والأشكال والدفعات الأخرى قد تخص المستحضر المستبعد
            settled.append({**issue, "message_ar": "راجع بعد اختيار المستحضر: " + issue["message_ar"]})
        elif multi or _resolved(issue, clarifications):
            settled.append({**issue, "message_ar": "حسمه توضيح الصيدلي: " + issue["message_ar"]})
        else:
            open_issues.append(issue)
    return open_issues, settled


def check_notice(raw_text: str, notice: dict, clarifications: list = None) -> dict:
    """يعيد checks: blocking (يوقف المطابقة) و doubts (للعرض) و dangers (محتوى خطر)."""
    text = original_notice(raw_text, clarifications)
    extracted = set(notice.get("lots_normalized") or [normalize_lot(lot) for lot in notice.get("lots") or []])
    mentioned = {**find_stock_lots(text), **find_lot_mentions(text)} if extracted else {}
    if clarifications:
        answered = _find_answered_ranges(text, extracted)
        mentioned = {key: value for key, value in mentioned.items() if key not in answered}
    product_issues, product_doubts = _check_products(text, notice)
    lot_issues, lot_doubts = _check_lots(extracted, mentioned, clarifications)
    blocking, settled = _settle([*product_issues, *_check_strengths_and_forms(text), *lot_issues,
                                 *_check_expiries(text, extracted | set(mentioned))], clarifications)
    doubts = [*product_doubts, *lot_doubts, *_list_agent_doubts(notice), *settled]
    return {"blocking": blocking, "doubts": doubts, "dangers": find_dangers(text)}


def find_open_twin(raw_text: str, all_cases: list):
    """قضية لم تُغلق بنفس نص البلاغ حرفياً (المسافات وحالة الأحرف لا تهم)، أو None. تُفحص قبل أي تكلفة."""
    def plain(text):  # لا نحذف الترقيم هنا: 1.25 و12.5 بلاغان مختلفان
        return " ".join(str(text or "").split()).lower()
    wanted = plain(raw_text)
    for other in all_cases:
        if other.get("state") != "closed" \
                and plain(original_notice(other.get("raw_text"), other.get("clarifications"))) == wanted:
            return other
    return None


def find_related_cases(case: dict, all_cases: list) -> list:
    """قضايا أخرى لنفس المستحضر وبدفعة مشتركة، أو بنفس نص البلاغ."""
    notice = case.get("notice") or {}
    lots = set(notice.get("lots_normalized") or [])
    word = _drug_key(_product_word(notice.get("product") or ""))
    text = _key(original_notice(case.get("raw_text"), case.get("clarifications")))
    related = []
    for other in all_cases:
        if other.get("case_id") == case.get("case_id"):
            continue
        other_notice = other.get("notice") or {}
        same_text = bool(text) and _key(original_notice(other.get("raw_text"), other.get("clarifications"))) == text
        shared = sorted(lots & set(other_notice.get("lots_normalized") or []))
        same_product = bool(word) and _drug_key(_product_word(other_notice.get("product") or "")) == word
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
