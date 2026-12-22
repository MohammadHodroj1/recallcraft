"""تتبع استهلاك التوكنات وتكلفة Claude لكل قضية (الكود وحده يحسب)، وسقف الرصيد قبل كل استدعاء."""
import os
from datetime import datetime, timezone
# الدولار لكل مليون توكن (المصدر: جدول نماذج Anthropic)
PRICES_PER_MILLION = {"claude-sonnet-5-5": {"input": 2.00, "output": 10.00},
                      "claude-sonnet-5-6": {"input": 2.00, "output": 10.00}}
# من صفحة النموذجين الرسمية (22 Dec 2026): كتابة الكاش 2.50$ وقراءته 0.10$ لكل مليون
CACHE_WRITE_MULTIPLIER = 1.25
CACHE_READ_MULTIPLIER = 0.05

USAGE_FIELDS = ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")


def build_empty_usage() -> dict:
    """عداد استهلاك فارغ لقضية جديدة."""
    return {"calls": 0, **{name: 0 for name in USAGE_FIELDS}}


def read_token_count(usage, name: str) -> int:
    """يقرأ عدد توكنات من كائن usage؛ الناقص أو غير الرقمي يعد 0."""
    value = getattr(usage, name, 0)
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def record_usage(case: dict, response, call_name: str) -> None:
    """يضيف استهلاك رد Claude واحد لعداد القضية. لا ينهار أبداً."""
    try:
        usage = getattr(response, "usage", None)
        totals = case.setdefault("usage", build_empty_usage())
        totals["calls"] = totals.get("calls", 0) + 1
        for name in USAGE_FIELDS:
            totals[name] = totals.get(name, 0) + read_token_count(usage, name)
    except Exception:
        pass  # التتبع لا يوقف الوكيل


class UsageCountingClient:
    """غلاف حول العميل يسجل استهلاك كل استدعاء في القضية (لأدوات تنادي Claude بنفسها)."""

    def __init__(self, inner_client, case: dict, call_name: str):
        self.inner_client = inner_client
        self.case = case
        self.call_name = call_name
        self.messages = self

    def create(self, **kwargs):
        check_budget(self.case)  # أدوات تنادي Claude بنفسها تخضع لنفس سقف القضية
        response = self.inner_client.messages.create(**kwargs)
        record_usage(self.case, response, self.call_name)
        return response


def estimate_case_cost(case: dict, model: str) -> dict:
    """التكلفة بالدولار مع الكاش وبدونه ونسبة التوفير. نموذج مجهول يرفع KeyError."""
    prices = PRICES_PER_MILLION[model]
    usage = {**build_empty_usage(), **(case.get("usage") or {})}
    plain_input = usage["input_tokens"] * prices["input"]
    written = usage["cache_creation_input_tokens"] * prices["input"] * CACHE_WRITE_MULTIPLIER
    read = usage["cache_read_input_tokens"] * prices["input"] * CACHE_READ_MULTIPLIER
    output = usage["output_tokens"] * prices["output"]
    all_input = (usage["input_tokens"] + usage["cache_creation_input_tokens"]
                 + usage["cache_read_input_tokens"]) * prices["input"]
    with_cache = (plain_input + written + read + output) / 1_000_000
    without_cache = (all_input + output) / 1_000_000
    saved = (without_cache - with_cache) / without_cache * 100 if without_cache else 0.0
    return {"usd": round(with_cache, 4), "usd_without_cache": round(without_cache, 4),
            "saved_percent": round(saved, 1)}


# سقف الرصيد: أغلى قضية محلية مسجلة كلّفت 0.59$ والوسيط 0.07$، فالسقف الافتراضي يترك هامشاً واسعاً
# السقف معطّل افتراضياً؛ يُفعَّل فقط بضبط المتغير في إعدادات Render (مثلاً 1 للقضية و10 لليوم)
DEFAULT_CASE_USD_CAP = 0.0
DEFAULT_DAILY_USD_CAP = 0.0
DEFAULT_MODEL_PRICE = "claude-sonnet-5-5"


class BudgetExceeded(RuntimeError):
    """تجاوز سقف الرصيد: الوكيل يتوقف قبل الاستدعاء، والقضية تبقى محفوظة."""


def read_cap(name: str, default: float) -> float:
    """السقف من متغير البيئة؛ القيمة غير الصالحة تعيد الافتراضي، و0 أو أقل يعطّل السقف."""
    try:
        return float(os.getenv(name, "").strip() or default)
    except ValueError:
        return default


def case_usd(case: dict) -> float:
    """تكلفة القضية بالدولار بسعر النموذج الافتراضي إن كان النموذج غير معروف."""
    model = os.getenv("RECALLCRAFT_MODEL", "").strip()
    return estimate_case_cost(case, model if model in PRICES_PER_MILLION else DEFAULT_MODEL_PRICE)["usd"]


def today_usd(case: dict, all_cases: list) -> float:
    """مصروف اليوم (UTC): القضايا المنشأة اليوم، مع النسخة الحالية من هذه القضية."""
    today = datetime.now(timezone.utc).date().isoformat()
    others = sum(case_usd(other) for other in all_cases
                 if other.get("case_id") != case.get("case_id") and str(other.get("created_at", "")).startswith(today))
    return others + case_usd(case)


def check_budget(case: dict, all_cases: list = None) -> None:
    """يرفع BudgetExceeded قبل استدعاء Claude إن بلغت القضية أو اليوم السقف. التشغيل المسجل لا يكلّف."""
    if os.getenv("RECALLCRAFT_OFFLINE") == "1":
        return
    case_cap = read_cap("RECALLCRAFT_CASE_USD_CAP", DEFAULT_CASE_USD_CAP)
    if case_cap > 0 and case_usd(case) >= case_cap:
        raise BudgetExceeded(f"credit cap reached: this case used ${case_usd(case):.2f} of ${case_cap:.2f}")
    daily_cap = read_cap("RECALLCRAFT_DAILY_USD_CAP", DEFAULT_DAILY_USD_CAP)
    if daily_cap > 0 and all_cases is not None and today_usd(case, all_cases) >= daily_cap:
        raise BudgetExceeded(f"credit cap reached: today used ${today_usd(case, all_cases):.2f} of ${daily_cap:.2f}")
