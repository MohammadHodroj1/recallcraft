"""عميل وهمي يحاكي anthropic.Anthropic().messages.create بدون أي اتصال."""
import json
from types import SimpleNamespace


def make_usage(input_tokens=0, output_tokens=0, cache_creation_input_tokens=0, cache_read_input_tokens=0):
    """عداد استهلاك وهمي بصيغة usage الحقيقية (الافتراضي أصفار)."""
    return SimpleNamespace(input_tokens=input_tokens, output_tokens=output_tokens,
                           cache_creation_input_tokens=cache_creation_input_tokens,
                           cache_read_input_tokens=cache_read_input_tokens)


def field(value, quote):
    return {"value": value, "quote": quote}


def tool_use(fields: dict, stop_reason="end_turn", with_thinking=False):
    """رد بصيغة structured outputs: كتلة نص JSON (الحقول الناقصة = None).

    (الاسم tool_use قديم، بقي حتى لا تتغير الاستدعاءات.)
    """
    names = ["product", "strength", "form", "manufacturer", "lots", "expiry", "recall_class", "reason"]
    data = {name: fields.get(name) for name in names}
    return text_response(json.dumps(data), stop_reason, with_thinking)


def text_response(text: str, stop_reason="end_turn", with_thinking=False):
    blocks = []
    if with_thinking:
        blocks.append(SimpleNamespace(type="thinking", thinking="..."))
    blocks.append(SimpleNamespace(type="text", text=text))
    return SimpleNamespace(content=blocks, stop_reason=stop_reason, usage=make_usage())


class FakeClient:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.calls = []  # نحفظ ما استقبله العميل للفحص
        self.messages = self  # client.messages.create(...)

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return self.response


# الحقول المشتركة بين كل البلاغات
BASE = {
    "product": field("Amoxicillin", "Product: Amoxicillin 500 mg Capsules"),
    "strength": field("500 mg", "Product: Amoxicillin 500 mg Capsules"),
    "form": field("Capsules", "Product: Amoxicillin 500 mg Capsules"),
    "manufacturer": field("Test Pharma Ltd", "Manufacturer: Test Pharma Ltd"),
    "recall_class": field("II", "Class: II"),
    "reason": field("Failure to meet dissolution specification",
                    "Reason: Failure to meet dissolution specification"),
}
EXPIRY = field("03/2027", "Expiry: 03/2027")


def case_fields(case: int) -> dict:
    """الحقول المتوقعة من النموذج لكل ملف بلاغ."""
    fields = dict(BASE)
    if case in (1, 5):
        fields.update(lots=field(["B-204"], "Lot: B-204"), expiry=EXPIRY)
    elif case == 3:
        fields.update(lots=field(["b/204"], "Lot Number: b/204"), expiry=EXPIRY)
    elif case == 4:
        fields.update(lots=field(["B-204 through B-206"], "Lots: B-204 through B-206"), expiry=EXPIRY)
    return fields  # case 2: لا دفعات ولا expiry


class ScriptedClient:
    """عميل وهمي يعيد ردوداً مرتبة مسبقاً ويسجل كل استدعاء (لاختبار حلقة الوكيل)."""

    def __init__(self, responses, error=None):
        self.responses = list(responses)
        self.error = error
        self.calls = []
        self.messages = self

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        if not self.responses:
            raise AssertionError("ScriptedClient has no more responses")
        return self.responses.pop(0)


def tool_call_block(name, tool_input, call_id="toolu_1"):
    return SimpleNamespace(type="tool_use", id=call_id, name=name, input=tool_input)


def tool_use_response(name, tool_input=None, call_id="toolu_1"):
    """رد Claude بطلب أداة واحدة."""
    return SimpleNamespace(content=[tool_call_block(name, tool_input or {}, call_id)],
                           stop_reason="tool_use", usage=make_usage())


def parse_response(case=1):
    """الرد الذي تستهلكه parse_notice داخلياً (نص JSON) من العميل نفسه."""
    return tool_use(case_fields(case))
