"""قاموس أسماء الأدوية: الاسم المستخدم في الأردن ومقابله الأمريكي وكتابته بالعربي.

الأساس ثابت في الكود. ما يضيفه الصيدلي يُحفظ في ملف، وبقاعدتين:
- المقابل الأمريكي لا يكتبه أحد بيده: يأتي من RxNorm، فلا يُربط دواء بدواء خطأ.
- الكتابة العربية لا مصدر يؤكدها، فهي تطلب مراجعة الصف ولا تطابقه ولا تستبعده وحدها.
"""
import json
import os
import re
import threading
from datetime import date
from difflib import SequenceMatcher
from pathlib import Path

from backend.agent import arabic_terms, case_store
from backend.agent.arabic_terms import DRUG_NAMES, english_term, fold, has_arabic, strip_marks
from backend.agent.external_http import ExternalToolError, fetch_json

RXNORM_URL = "https://rxnav.nlm.nih.gov/REST"
TOOL_NAME = "drug_names"
MAX_ADDED = 200
TIMEOUT = 6  # نداءان ومحاولة ثانية لكل منهما أقصر من مهلة الصفحة (30 ثانية)
# الاسم الدولي (INN، المستخدم في الأردن) ومقابله الأمريكي في RxNorm: نفس المادة باسمين.
INN_TO_US_NAME = {
    "paracetamol": "acetaminophen",
    "salbutamol": "albuterol",
    "adrenaline": "epinephrine",
    "noradrenaline": "norepinephrine",
    "glibenclamide": "glyburide",
    "lignocaine": "lidocaine",
    "pethidine": "meperidine",
    "orciprenaline": "metaproterenol",
}
# رمز كل اسم ثابت في RxNorm. فُحصت كلها بنداء حقيقي في 22 ديسمبر 2026 وطابقت الاسم الأمريكي أعلاه.
BASE_RXCUI = {
    "adrenaline": "3992", "amlodipine": "17767", "amoxicillin": "723", "atorvastatin": "83367", "azithromycin": "18631",
    "ciprofloxacin": "2551", "diclofenac": "3355", "glibenclamide": "4815", "ibuprofen": "5640", "lignocaine": "6387",
    "losartan": "52175", "metformin": "6809", "noradrenaline": "7512", "omeprazole": "7646", "orciprenaline": "7688",
    "paracetamol": "161", "pethidine": "6754", "ranitidine": "9143", "salbutamol": "435", "valsartan": "69749", "warfarin": "11289",
}
# كلمات تتكرر في أسماء أدوية كثيرة: وحدها لا تعرّف دواء
GENERAL_WORDS = frozenset("""acid sodium potassium calcium magnesium chloride hydrochloride sulfate sulphate phosphate acetate citrate tartrate
    maleate besylate mesylate succinate fumarate nitrate bromide trihydrate water acetylsalicylic tablet tablets capsule capsules oral solution
    suspension injection cream syrup drug product""".split())
_NAME = re.compile(r"[a-z]{4,40}(?: [a-z]{1,40}){0,2}")
_ARABIC_NAME = re.compile(r"[ء-ي]{4,30}")
_NOT_A_NAME = {fold(word) for word in ("دواء", "الدواء", "مستحضر", "المستحضر", "عقار", "حبوب", "دفعة", "الدفعة", "تشغيلة",
                                       "التشغيلة", "بلاغ", "سحب", "مخزون", "حقنة", "مرهم", "كريم", "بخاخ", "قطرة")}
_lock = threading.Lock()
_cache = (None, [])


def _path() -> Path:
    return case_store.cases_dir() / "names" / "drug_names.json"  # مجلد فرعي: لا يُقرأ كقضية


def read_added() -> list:
    """ما أضافه الصيدلي. نعيد القراءة فقط عندما يتغير الملف."""
    global _cache
    path = _path()
    try:
        stat = path.stat()
    except FileNotFoundError:
        return []
    key = (str(path), stat.st_mtime_ns, stat.st_size)
    if _cache[0] != key:
        _cache = (key, json.loads(path.read_text(encoding="utf-8")))
    return _cache[1]


def _write(entries: list) -> None:
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(entries, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temp, path)


def us_names() -> dict:
    """الاسم الدولي -> الأمريكي: الثابت، ثم ما أكده RxNorm من إضافات الصيدلي."""
    return {**{item["name"]: item["us_name"] for item in read_added() if item["us_name"] != item["name"]}, **INN_TO_US_NAME}


def rxcui_of(name: str) -> str:
    """رمز RxNorm لاسم في القاموس (بأي من اسميه)، أو نص فارغ."""
    pairs = us_names()
    key = pairs.get(name, name)
    codes = {**{item["name"]: item["rxcui"] for item in read_added()}, **BASE_RXCUI}
    return next((code for known, code in codes.items() if pairs.get(known, known) == key), "")


def mentions(name: str, text: str) -> bool:
    """هل يرد الاسم كلمة كاملة (أو عبارة كاملة) في النص الإنجليزي؟"""
    return bool(re.search(rf"(?<![a-z]){re.escape(name)}(?![a-z])", text))


def _added_arabic() -> dict:
    return {fold(word): item["name"] for item in read_added() for word in item["arabic"]}


def find_added(text) -> str:
    """اسم المادة إن كان في النص كتابة عربية أضافها الصيدلي، وإلا نص فارغ."""
    added = _added_arabic() if has_arabic(text) else {}
    return next((added[word] for word in re.findall(r"[^\W\d_]+", fold(text)) if word in added), "")


def to_english(text) -> str:
    """نص البحث في RxNorm وopenFDA، ومعه الكتابات العربية التي أضافها الصيدلي."""
    added = _added_arabic() if has_arabic(text) else {}
    if added:
        text = re.sub(r"[^\W\d_]+", lambda m: added.get(m.group(), m.group()), fold(text))
    return english_term(text)


def list_names() -> list:
    """كل القاموس للعرض، والمضاف أولاً."""
    added = {item["name"]: item for item in read_added()}
    rows = []
    for name in sorted(set(DRUG_NAMES) | set(INN_TO_US_NAME) | set(added)):
        mine = added.get(name)
        base = name in DRUG_NAMES or name in INN_TO_US_NAME
        us_name = INN_TO_US_NAME.get(name) or (mine or {}).get("us_name") or name
        rows.append({"name": name, "us_name": us_name, "arabic": list(DRUG_NAMES.get(name, [])),
                     "added_arabic": list((mine or {}).get("arabic", [])), "builtin": base,
                     "rxcui": BASE_RXCUI.get(name) or (mine or {}).get("rxcui"), "added_at": (mine or {}).get("added_at")})
    return sorted(rows, key=lambda row: row["added_at"] is None)


class NameProblem(ValueError):
    """اسم مرفوض، ومعه الاسم الذي نظن أن الصيدلي يقصده إن عرفناه."""

    def __init__(self, message: str, suggestion: str = ""):
        super().__init__(message)
        self.suggestion = suggestion


def _fetch(path: str, params: dict = None) -> dict:
    """نداء RxNorm مع محاولة ثانية واحدة: انقطاع لحظي لا يضيّع إضافة الصيدلي."""
    for attempt in range(2):
        try:
            return fetch_json(TOOL_NAME, f"{RXNORM_URL}/{path}", params, timeout=TIMEOUT)[0] or {}
        except ExternalToolError:
            if attempt:
                raise


def _ingredients(rxcui: str) -> list:
    """المواد الفعالة لاسم تجاري أو ملح."""
    groups = (_fetch(f"rxcui/{rxcui}/related.json", {"tty": "IN"}).get("relatedGroup") or {}).get("conceptGroup") or []
    return [item["name"].lower() for group in groups for item in group.get("conceptProperties") or []]


def _suggest(name: str) -> str:
    """أقرب اسم في RxNorm لخطأ إملائي، أو نص فارغ. اقتراح يقرأه الصيدلي فقط، ولا يُحفظ من نفسه."""
    try:
        found = (_fetch("approximateTerm.json", {"term": name, "maxEntries": 3}).get("approximateGroup") or {}).get("candidate") or []
    except ExternalToolError:
        return ""
    names = [str(item.get("name") or "").lower() for item in found]
    return next((item for item in names if _NAME.fullmatch(item) and SequenceMatcher(None, item, name).ratio() >= 0.8), "")


def look_up(name: str) -> tuple:
    """(rxcui، الاسم الأمريكي) لمادة فعالة واحدة من RxNorm، أو NameProblem بسبب واضح."""
    if name in GENERAL_WORDS:
        raise NameProblem(f"«{name}» كلمة عامة تدخل في أسماء أدوية كثيرة. اكتب الاسم الكامل للمادة الفعالة.")
    ids = (_fetch("rxcui.json", {"name": name, "search": 2}).get("idGroup") or {}).get("rxnormId") or []
    if len(ids) != 1:
        close = _suggest(name) if not ids else ""
        raise NameProblem(f"لم نجد «{name}» في RxNorm." + (f" هل تقصد {close}؟" if close else " تأكد من كتابته بالإنجليزية."), close)
    properties = _fetch(f"rxcui/{ids[0]}/properties.json").get("properties") or {}
    kind, us_name = properties.get("tty"), str(properties.get("name") or "").lower()
    if kind == "IN" and _NAME.fullmatch(us_name):
        return ids[0], us_name
    if kind == "IN":
        raise NameProblem(f"«{name}» اسم عام في RxNorm ({us_name}). اكتب الاسم الأدق للمادة.")
    parts = _ingredients(ids[0]) if kind in ("BN", "PIN", "MIN") else []
    if len(parts) == 1:
        what = "اسم تجاري" if kind == "BN" else "ملح من مادة"
        raise NameProblem(f"«{name}» {what}. مادته الفعالة {parts[0]}، فأضفها هي.", parts[0])
    if parts:
        raise NameProblem(f"«{name}» فيه أكثر من مادة فعالة ({'، '.join(parts)}). القاموس لمادة واحدة.")
    raise NameProblem(f"«{name}» ليس اسم مادة فعالة واحدة في RxNorm.")


def _check_arabic(word: str, us_name: str = "") -> str:
    """الكلمة الجديدة، أو فارغ إن كانت معروفة لهذا الدواء. us_name فارغ = نفحص الكتابة فقط."""
    word = strip_marks(word).strip()
    if not word:
        return ""
    key = fold(word)
    if not _ARABIC_NAME.fullmatch(word) or key in _NOT_A_NAME or key in arabic_terms._FORMS or key in arabic_terms._UNITS:
        raise ValueError("اكتب اسم الدواء بالعربي كلمة واحدة من 4 أحرف أو أكثر، بلا تركيز ولا شكل.")
    owner = arabic_terms._DRUGS.get(key) or _added_arabic().get(key)
    if owner and us_name and us_names().get(owner, owner) != us_name:
        raise ValueError(f"«{word}» موجودة في القاموس لدواء آخر ({owner}).")
    return "" if owner else word


def add_name(name: str, arabic: str = "") -> dict:
    """يضيف اسماً بعد تأكيد RxNorm. يرفع ValueError بسبب واضح، ولا يحفظ شيئاً إن فشل التحقق."""
    name = " ".join(str(name or "").lower().split())
    if not _NAME.fullmatch(name):
        raise ValueError("اكتب اسم المادة الفعالة وحده بالإنجليزية، بلا تركيز ولا شكل. مثال: frusemide.")
    if name in INN_TO_US_NAME.values():  # كتب الأمريكي: نضيف على سطره المعروف
        name = next(inn for inn, us in INN_TO_US_NAME.items() if us == name)
    _check_arabic(arabic)  # خطأ الكتابة يظهر قبل نداء الشبكة
    rxcui, us_name = look_up(name)
    with _lock:
        entries = [dict(item, arabic=list(item["arabic"])) for item in read_added()]
        same = next((item["name"] for item in entries if item["us_name"] == us_name), None)
        if name == us_name and same:  # كتب الأمريكي لاسم أضافه سابقاً: سطر واحد لا سطران
            name = same
        word = _check_arabic(arabic, us_name)
        entry = next((item for item in entries if item["name"] == name), None)
        known = entry is not None or name in DRUG_NAMES or name in INN_TO_US_NAME
        if not word and (known or us_name == name):
            raise ValueError(f"«{name}» موجود في القاموس." if known else
                             f"«{name}» له الاسم نفسه بالأمريكي. أضف كتابته بالعربي ليفيد القاموس.")
        if entry is None:
            if len(entries) >= MAX_ADDED:
                raise ValueError(f"وصل القاموس إلى حده ({MAX_ADDED} إضافة).")
            entry = {"name": name, "us_name": INN_TO_US_NAME.get(name, us_name), "arabic": [], "rxcui": rxcui,
                     "added_at": date.today().isoformat()}
            entries.append(entry)
        if word:
            entry["arabic"].append(word)
        _write(entries)
    return entry


def remove_name(name: str) -> None:
    """يحذف إضافة الصيدلي فقط. الأسماء الأساسية ثابتة."""
    with _lock:
        entries = read_added()
        kept = [item for item in entries if item["name"] != name]
        if len(kept) == len(entries):
            raise ValueError("هذا الاسم ليس من إضافاتك.")
        _write(kept)
