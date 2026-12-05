"""تحصين نص البلاغ الخام قبل وضعه داخل <notice>: لا يستطيع إغلاق الوسم ليهرب منه."""
import re

_NOTICE_TAG = re.compile(r"<\s*(/?)\s*notice\s*>", re.IGNORECASE)


def escape_notice_tags(raw_text: str) -> str:
    """يحول <notice> و</notice> داخل النص إلى صيغة معطلة (&lt;notice&gt;)."""
    return _NOTICE_TAG.sub(lambda match: f"&lt;{match.group(1)}notice&gt;", str(raw_text))
