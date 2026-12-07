"""تتبع استهلاك التوكنات وتكلفة Claude لكل قضية (الكود وحده يحسب)."""
# الدولار لكل مليون توكن (المصدر: جدول نماذج Anthropic)
PRICES_PER_MILLION = {"claude-sonnet-5-5": {"input": 2.00, "output": 10.00}}
# مضاعفا الكاش: confirm on the official pricing page
CACHE_WRITE_MULTIPLIER = 1.25
CACHE_READ_MULTIPLIER = 0.1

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
