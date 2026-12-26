"""توحيد كتابة التركيز والشكل واسم المستحضر: قاعدة واحدة للمطابقة والأثر والتخطيط.

لو اختلفت القاعدة بين المطابقة والمخطط، يتأكد الصف «0.5 g» ثم لا تجد الخطة مستحضره وتخرج فارغة بصمت.
النتائج محفوظة (lru_cache): المخطط يقارن نفس النصوص آلاف المرات.
"""
import re
from decimal import Decimal
from functools import lru_cache

from backend.agent.arabic_terms import translate_terms

_MG_PER_UNIT = {"mg": Decimal(1), "milligram": Decimal(1), "g": Decimal(1000), "gm": Decimal(1000), "gram": Decimal(1000),
                "mcg": Decimal("0.001"), "μg": Decimal("0.001"), "microgram": Decimal("0.001")}
_UNIT = r"(milligram|microgram|gram|mcg|μg|mg|gm|g)s?(?![a-z])"
_STRENGTH_RE = re.compile(rf"\s*(\d+(?:\.\d+)?)\s*-?\s*{_UNIT}(.*)", re.DOTALL)
_PER_VOLUME = re.compile(r"\s*(?:/|per|لكل)\s*(\d+(?:\.\d+)?)?\s*ml\s*")
_LIQUID_FORMS = ("syrup", "suspension", "solution", "drops")
# ما يجوز أن يزيده اسم على آخر دون أن يصير دواء آخر: تركيز، شكل، أو دستور أدوية. أي كلمة غيرها قد تكون
# مادة ثانية (clavulanate) أو شكل إطلاق (XR)
_NAME_STRENGTH = re.compile(r"\d+(?:\.\d+)?(?:mg|mcg|g|iu|%)?|\d*(?:\.\d+)?(?:mg|mcg|g|iu)/\d*(?:ml)?|/|\d*(?:mg|mcg|g|ml|iu|%)")
_NAME_FORM = re.compile(r"capsules?|caps?|tablets?|tabs?|syrup|suspension|solution|injection|cream|ointment|drops")
_NAME_NEUTRAL = {"oral", "usp", "bp", "ep"}


@lru_cache(maxsize=4096)
def canonical(value) -> str:
    """يوحّد كتابة الأرقام والوحدات والاختصارات مع الحفاظ على قيمة التركيز."""
    text = translate_terms(value)
    text = re.sub(r"\d+\.\d+", lambda m: m.group().rstrip("0").rstrip("."), text)
    text = re.sub(r"(?<=[a-z])\.", "", text)
    text = re.sub(r"\bcaps?\b", "capsule", text)  # اختصارات شائعة: caps و tabs
    text = re.sub(r"\btabs?\b", "tablet", text)
    # لا نحذف حرفاً من اسم المستحضر عند توحيد جمع الشكل الصيدلاني.
    return re.sub(r"(capsule|tablet)s$", r"\1", re.sub(r"\s+", "", text))


def read_strength(value):
    """(التركيز بـ mg، ما بعده) أو None. الفاصلة العشرية العادية مقبولة: 0,5 g."""
    text = re.sub(r"(?<=\d)[,،](?=\d{1,2}(?!\d))|(?<=\b0)[,،](?=\d)", ".",
                  translate_terms(str(value or "").strip(" ()[]")))
    match = _STRENGTH_RE.fullmatch(text)
    if not match:
        return None
    amount = Decimal(match.group(1)) * _MG_PER_UNIT[match.group(2)]
    return f"{amount.normalize():f}mg", match.group(3).strip()


@lru_cache(maxsize=4096)
def strength_key(value) -> str:
    """0.5 g = 500 mg، و250 mg/5 ml = 50 mg/ml: نفس الكمية بوحدة واحدة، حسابياً لا تقريباً."""
    found = read_strength(value)
    if not found:
        return canonical(value)
    amount, rest = found
    if not rest:
        return amount
    volume = _PER_VOLUME.fullmatch(rest)
    millilitres = Decimal(volume.group(1) or 1) if volume else Decimal(0)
    if not millilitres:
        return canonical(value)
    return f"{(Decimal(amount[:-2]) / millilitres).normalize():f}mg/ml"


def is_strength_with_extra(expected: str, actual: str, row_form: str) -> bool:
    """نفس الرقم مع نقص أو زيادة («500»، «500 mg as trihydrate»، «250 mg/5 ml» لشراب مسجّل 250 mg): الصيدلي يقرر."""
    key, bare = strength_key(actual), canonical(expected)
    if re.fullmatch(r"\d+(?:\.\d+)?", bare):
        return key == f"{bare}mg"
    found = read_strength(expected)
    if not found or found[0] != key:
        return False
    if _PER_VOLUME.fullmatch(found[1]):
        return any(form in canonical(row_form) for form in _LIQUID_FORMS)
    return not re.search(r"[\d%+]", found[1])


def _split_name(name) -> tuple:
    """(كلمات المادة، التركيز، الشكل): Amoxicillin 500 mg Capsules ← (amoxicillin، 500mg، capsule)."""
    words = [word for word in re.split(r"[\s,،()]+", translate_terms(name)) if word and word not in _NAME_NEUTRAL]
    strength = [word for word in words if _NAME_STRENGTH.fullmatch(word)]
    forms = [word for word in words if _NAME_FORM.fullmatch(word)]
    substance = [word for word in words if word not in strength and word not in forms]
    return substance or words, strength_key("".join(strength)), {canonical(form) for form in forms}


@lru_cache(maxsize=4096)
def is_same_name(first, second) -> bool:
    """المادة نفسها كلمة بكلمة. التركيز والشكل داخل الاسم زيادة مسموحة، إلا إن ذكرهما الاسمان واختلفا."""
    (substance, strength, forms), (other_substance, other_strength, other_forms) = _split_name(first), _split_name(second)
    return (substance == other_substance
            and (not strength or not other_strength or strength == other_strength)
            and (not forms or not other_forms or forms == other_forms))
