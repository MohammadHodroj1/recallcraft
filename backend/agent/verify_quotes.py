"""التحقق الحتمي من اقتباسات الحقول المستخرجة من نشرة السحب (recall notice).

القاعدة: كل حقل يستخرجه الـ LLM يجب أن يأتي مع اقتباس حرفي (quote).
هذا الملف (كود عادي بدون ذكاء اصطناعي) يتأكد أن الاقتباس موجود فعلا في النشرة.
أي حقل اقتباسه غير موجود يُرفض. ثقة النموذج لا تُستخدم أبدا.
"""
import re

from backend.agent.arabic_terms import DIGITS, strip_marks

# أقصى طول للاقتباس بعد تنظيف المسافات
MAX_QUOTE_LEN = 200
_QUANTITY = re.compile(r"\d+(?:\.\d+)?\s*[^\W\d_]")


def _normalize(text: str) -> str:
    # نحوّل كل مجموعة مسافات/تبويب/أسطر جديدة إلى مسافة واحدة ونحذف الأطراف
    return " ".join(text.split())


def _ascii_lower(text: str) -> str:
    # نحوّل أحرف ASCII فقط إلى صغيرة (حتى لا ينجح رمز Kelvin وأشباهه)
    return "".join(c.lower() if c.isascii() else c for c in text)


def _comparable(text: str) -> str:
    # للمقارنة فقط: ٥٠٠ = 500، وبلا تشكيل أو تطويل أو محارف اتجاه خفية قد لا ينسخها النموذج
    return strip_marks(text).translate(DIGITS).replace("٫", ".")


def _find_token(needle: str, haystack: str) -> bool:
    # بحث حرفي بشرط ألا يسبق النص أو يلحقه حرف أو رقم
    # والعربي قد تلتصق به حروف الجر والعطف وأل التعريف: «لأموكسيسيلين» و«والكبسولات»
    needle, haystack = _comparable(needle), _comparable(haystack)
    arabic = "\u0621" <= needle[:1] <= "\u064a"
    before = r"(?:(?<!\w)|(?<!\w)[وفبلك]|(?<!\w)[وفبك]?ال|(?<!\w)لل)" if arabic else r"(?:(?<!\w)|(?<!\w)[وفبل])"
    if _QUANTITY.match(needle):  # «500 mg» من «0.500 mg» أو «1,500 mg» أو «250/500 mg» جزء من تركيز آخر
        before += r"(?<!\d[.,/٫٬])"
    return re.search(before + re.escape(needle) + r"(?!\w)", haystack) is not None


def _check_field(notice_norm: str, entry) -> tuple:
    """نفحص حقلا واحدا. نرجع (قيمة_منظفة, None) إذا قُبل، أو (None, reason) إذا رُفض."""
    # الحقل لازم يكون dict وفيه مفتاح value
    if not isinstance(entry, dict) or "value" not in entry:
        return None, "bad_field"

    value = entry["value"]

    # فحص شكل القيمة: نص غير فارغ، أو قائمة غير فارغة من نصوص
    if isinstance(value, str):
        values = [value]
    elif isinstance(value, list) and len(value) > 0 and all(isinstance(v, str) for v in value):
        values = value
    else:
        return None, "bad_field"

    # ننظف المسافات داخل كل قيمة، وأي قيمة فارغة مرفوضة
    values_norm = [_normalize(v) for v in values]
    if any(v == "" for v in values_norm):
        return None, "bad_field"

    # الاقتباس غير موجود (لا مفتاح، None، ليس نصا، أو فارغ)
    quote = entry.get("quote")
    if not isinstance(quote, str) or _normalize(quote) == "":
        return None, "missing_quote"
    quote_norm = _normalize(quote)

    # الاقتباس الطويل جدا مرفوض
    if len(quote_norm) > MAX_QUOTE_LEN:
        return None, "quote_too_long"

    # الاقتباس لازم يوجد حرفيا في النشرة (حساس لحالة الأحرف)
    if not _find_token(quote_norm, notice_norm):
        return None, "quote_not_in_notice"

    # كل قيمة لازم تكون داخل الاقتباس (غير حساس لحالة أحرف ASCII)
    quote_lower = _ascii_lower(quote_norm)
    for v in values_norm:
        if not _find_token(_ascii_lower(v), quote_lower):
            return None, "value_not_in_quote"

    # نرجع القيمة المنظفة بنفس شكلها الأصلي (نص أو قائمة)
    clean = values_norm if isinstance(value, list) else values_norm[0]
    return clean, None


def verify_quotes(notice_text: str, fields: dict) -> dict:
    """نتحقق من كل حقل بشكل مستقل ونرجع المقبول والمرفوض."""
    if not isinstance(notice_text, str):
        raise TypeError("notice_text must be a str")
    if not isinstance(fields, dict):
        raise TypeError("fields must be a dict")

    notice_norm = _normalize(notice_text)
    accepted = {}
    rejected = []

    for name, entry in fields.items():
        clean, reason = _check_field(notice_norm, entry)
        if reason is None:
            accepted[name] = {"value": clean, "quote": entry["quote"]}
        else:
            rejected.append({"field": name, "reason": reason})

    return {"accepted": accepted, "rejected": rejected}


def quote_in_notice(notice_text: str, quote) -> bool:
    """الاقتباس موجود حرفياً في النشرة (نفس قاعدة الحقول)."""
    if not isinstance(quote, str) or not _normalize(quote) or len(_normalize(quote)) > MAX_QUOTE_LEN:
        return False
    return _find_token(_normalize(quote), _normalize(str(notice_text)))
