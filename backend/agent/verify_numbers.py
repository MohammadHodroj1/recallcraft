"""فحص الأرقام: كل رقم في نص كتبه Claude يجب أن يكون موجوداً في القضية."""
import json
import re
from decimal import ROUND_HALF_UP, Context, Decimal

# الأرقام العربية الهندية والفارسية (والفاصلة العشرية العربية) تتحول إلى ASCII
DIGIT_TABLE = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫", "01234567890123456789.")
NUMBER_PATTERN = re.compile(r"(?:(?<![\w.\-])-)?\d+(?:\.\d+)?")  # السالب رقم آخر، وشرطة B-204 و2027-09 ليست إشارة

# حقول لا تُحسب مصدراً للأرقام: بصمات عشوائية، وما كتبه Claude نفسه، ووقت الإنشاء
IGNORED_CASE_KEYS = ("snapshot_hash", "validated_hash", "approved_hash", "summaries",
                     "alerts", "alerts_history", "created_at", "error", "audit_chain", "usage", "usage_by_day", "receipt_rounds")
MAX_DIGITS = 40_000  # أطول من أطول بلاغ مقبول


def format_number(text: str) -> str:
    """يوحد كتابة الرقم دون تغيير قيمته، نصاً لا float حتى لا يُسقطنا رقم من مئات الخانات ("09" تصبح "9" و"2.50" تصبح "2.5")."""
    sign, digits = ("-", text[1:]) if text.startswith("-") else ("", text)
    whole, _, fraction = digits.partition(".")
    whole, fraction = whole.lstrip("0") or "0", fraction.rstrip("0")
    return f"{sign}{whole}.{fraction}" if fraction else sign + whole


def round_number(number: str) -> str:
    """الرقم بعشري واحد كما تعرضه الشاشة: 6.875 تُكتب 6.9."""
    if len(number.partition(".")[2]) < 2:
        return number
    return format_number(str(Decimal(number).quantize(Decimal("0.1"), ROUND_HALF_UP, Context(prec=MAX_DIGITS))))


def extract_numbers(text: str) -> list:
    """كل الأرقام في النص بالترتيب (أجزاء التواريخ والدفعات أرقام: B204 فيها 204)."""
    return [format_number(match) for match in NUMBER_PATTERN.findall(str(text).translate(DIGIT_TABLE))]


def list_allowed_numbers(text: str) -> set:
    """ما يجوز ذكره: الأرقام كما هي، أو مقربة لعشري واحد. 1.91 ليست 1.94 وإن تقاربتا."""
    numbers = extract_numbers(text)
    return {*numbers, *map(round_number, numbers)}


def collect_case_numbers(case: dict) -> set:
    """كل رقم يظهر في القضية (بما فيها الشروح التي بناها الكود) عدا IGNORED_CASE_KEYS."""
    kept = {key: value for key, value in case.items() if key not in IGNORED_CASE_KEYS}
    return list_allowed_numbers(json.dumps(kept, ensure_ascii=False, default=str))


def find_invented_numbers(text: str, case: dict) -> list:
    """الأرقام الموجودة في النص وغير الموجودة في القضية (بلا تكرار)."""
    known = collect_case_numbers(case)
    invented = []
    for number in extract_numbers(text):
        if number not in known and number not in invented:
            invented.append(number)
    return invented
