"""فحص الأرقام: كل رقم في نص كتبه Claude يجب أن يكون موجوداً في القضية."""
import json
import re

# الأرقام العربية الهندية والفارسية (والفاصلة العشرية العربية) تتحول إلى ASCII
DIGIT_TABLE = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫", "01234567890123456789.")
NUMBER_PATTERN = re.compile(r"\d+(?:\.\d+)?")

# حقول لا تُحسب مصدراً للأرقام: بصمات عشوائية، وما كتبه Claude نفسه، ووقت الإنشاء
IGNORED_CASE_KEYS = ("snapshot_hash", "validated_hash", "approved_hash", "summaries",
                     "alerts", "alerts_history", "created_at", "error", "audit_chain", "usage", "receipt_rounds")


def format_number(text: str) -> str:
    """يوحد الرقم: عشري واحد على الأكثر وبلا .0 ("1.95" تصبح "2" و"09" تصبح "9")."""
    value = round(float(text), 1)
    return str(int(value)) if value == int(value) else str(value)


def extract_numbers(text: str) -> list:
    """كل الأرقام في النص بالترتيب (أجزاء التواريخ والدفعات أرقام: B204 فيها 204)."""
    return [format_number(match) for match in NUMBER_PATTERN.findall(str(text).translate(DIGIT_TABLE))]


def collect_case_numbers(case: dict) -> set:
    """كل رقم يظهر في القضية (بما فيها الشروح التي بناها الكود) عدا IGNORED_CASE_KEYS."""
    kept = {key: value for key, value in case.items() if key not in IGNORED_CASE_KEYS}
    return set(extract_numbers(json.dumps(kept, ensure_ascii=False, default=str)))


def find_invented_numbers(text: str, case: dict) -> list:
    """الأرقام الموجودة في النص وغير الموجودة في القضية (بلا تكرار)."""
    known = collect_case_numbers(case)
    invented = []
    for number in extract_numbers(text):
        if number not in known and number not in invented:
            invented.append(number)
    return invented
