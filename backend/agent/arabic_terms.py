"""توحيد النص العربي في البلاغات: محارف خفية، وحدات، أشكال صيدلانية، وأسماء مواد فعالة.

كود عادي بلا شبكة. القواميس صريحة ومغلقة: ما ليس فيها يبقى كما كُتب ويقرره الصيدلي، ولا نخمّن.
"""
import re
import unicodedata

DIGITS = {code: ord("0") + index for start in (0x0660, 0x06F0) for index, code in enumerate(range(start, start + 10))}
_LETTERS = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي", "ة": "ه", "ک": "ك", "ی": "ي"})
# فاصل آلاف صريح: 1,000 و 5٬000 (ثلاث خانات بعده، ولا يبدأ بصفر)
_THOUSANDS = re.compile(r"(?<![\d.,])([1-9]\d{0,2})((?:[,٬]\d{3})+)(?![\d,٬])")
# حروف روسية ثم يونانية رسمها نفس رسم اللاتيني: В الروسية وB لا يفرقهما أحد بالعين، والمقارنة تراهما مختلفين
_SAME_SHAPE = str.maketrans("АВЕКМНОРСТУХІЈЅаеорсухіјѕ" "ΑΒΕΖΗΙΚΜΝΟΡΤΥΧ",
                            "ABEKMHOPCTYXIJSaeopcyxijs" "ABEZHIKMNOPTYX")


def strip_marks(text) -> str:
    """يشيل التشكيل والتطويل ومحارف الاتجاه الخفية، ويوحّد الحروف المتطابقة رسماً (كلها تأتي مع نسخ PDF)."""
    return "".join(ch for ch in str(text or "").translate(_SAME_SHAPE)
                   if ch != "ـ" and unicodedata.category(ch) != "Cf" and not "ً" <= ch <= "ْ" and ch != "ٰ")


def join_thousands(text: str) -> str:
    return _THOUSANDS.sub(lambda m: m.group(1) + re.sub(r"[,٬]", "", m.group(2)), text)


def clean_text(text) -> str:
    """NFKC وأرقام ASCII بلا علامات خفية، وفاصلة عشرية موحدة."""
    value = unicodedata.normalize("NFKC", strip_marks(text)).translate(DIGITS).replace("٫", ".")
    return join_thousands(value)


def fold(text) -> str:
    """صيغة مقارنة فقط (لا للعرض): أ/إ/آ = ا، ة = ه، ى = ي."""
    return clean_text(text).casefold().translate(_LETTERS)


def has_arabic(text) -> bool:
    return any("؀" <= ch <= "ۿ" for ch in str(text or ""))


# كل صيغة تكتب بها الوحدة -> الوحدة
UNIT_WORDS = {
    "mg": ["mg", "ملغ", "ملغم", "مغ", "ملجم", "مجم", "ملغرام", "ملجرام", "ملغرامات", "ملليغرام", "مليغرام", "ميليغرام", "ميلليغرام",
           "ملليجرام", "مليجرام", "ميليجرام", "ملي غرام", "ملي جرام", "مللي غرام", "مللي جرام"],
    "mcg": ["mcg", "µg", "μg", "مكغ", "مكغم", "ميكروغرام", "ميكروجرام", "مايكروغرام", "مايكروجرام"],
    "g": ["g", "gm", "غرام", "جرام", "غم", "جم"],
    "ml": ["ml", "مل", "ملل", "مليلتر", "ملليلتر", "ميليلتر"],
}
FORM_WORDS = {
    "capsule": ["كبسولات", "كبسوله", "كبسول", "الكبسولات", "الكبسوله"],
    "tablet": ["اقراص", "قرص", "الاقراص", "القرص"],  # «حبوب» بالدارج قد تعني كبسولات، فلا نترجمها والصيدلي يقرر
    "syrup": ["شراب", "الشراب"],
    "suspension": ["معلق", "المعلق"],
}
# المادة الفعالة -> الكتابات العربية الشائعة. إضافة اسم هنا قرار يحتاج مراجعة صيدلي.
DRUG_NAMES = {
    "amoxicillin": ["أموكسيسيلين", "أموكسيسللين", "أموكسيسيللين", "أموكسسلين", "أموكسيسلين"],
    "paracetamol": ["باراسيتامول", "براسيتامول"],
    "ibuprofen": ["إيبوبروفين", "إيبوبروفن"],
    "metformin": ["ميتفورمين", "متفورمين", "ميتفورمن"],
    "azithromycin": ["أزيثروميسين", "أزيثرومايسين", "أزيترومايسين"],
    "ciprofloxacin": ["سيبروفلوكساسين"],
    "omeprazole": ["أوميبرازول"],
    "atorvastatin": ["أتورفاستاتين"],
    "amlodipine": ["أملوديبين"],
    "losartan": ["لوسارتان"],
    "valsartan": ["فالسارتان"],
    "salbutamol": ["سالبوتامول"],
    "diclofenac": ["ديكلوفيناك"],
    "warfarin": ["وارفارين"],
    "ranitidine": ["رانيتيدين"],
}
_UNITS = {fold(word): unit for unit, words in UNIT_WORDS.items() for word in words}
_FORMS = {fold(word): form for form, words in FORM_WORDS.items() for word in words}
_DRUGS = {fold(word): name for name, words in DRUG_NAMES.items() for word in words}


def _word_pattern(words, before: str = r"(?<![^\W\d_])") -> re.Pattern:
    options = "|".join(re.escape(word) for word in sorted(words, key=len, reverse=True))
    return re.compile(before + f"(?:{options})" + r"(?![^\W\d_])")


_UNIT_RE = _word_pattern(word for word in _UNITS if has_arabic(word))
_FORM_RE = _word_pattern(_FORMS)
_DRUG_RE = _word_pattern(_DRUGS)
KNOWN_DRUGS = frozenset(_DRUGS.values())


def translate_terms(text) -> str:
    """يترجم الوحدات والأشكال العربية كلمات كاملة فقط («كامل» لا تصبح «كاml»). الاسم يبقى عربياً."""
    value = _UNIT_RE.sub(lambda m: _UNITS[m.group()], " ".join(fold(text).split()))
    return _FORM_RE.sub(lambda m: _FORMS[m.group()], value)


def translate_drug(text) -> str:
    """يترجم اسم المادة الفعالة المعروف فقط، وغيره يبقى كما هو."""
    return _DRUG_RE.sub(lambda m: _DRUGS[m.group()], fold(text))


def is_known_drug_word(word) -> bool:
    return fold(word) in _DRUGS


def english_term(text) -> str:
    """نص للبحث في مصادر إنجليزية (RxNorm وopenFDA): الاسم والوحدة والشكل مترجمة. النص الإنجليزي يعود كما هو."""
    if not has_arabic(text):
        return str(text or "")
    return " ".join(translate_terms(translate_drug(text)).split())
