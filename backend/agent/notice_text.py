"""تحصين نص البلاغ الخام قبل وضعه داخل <notice>: لا يستطيع إغلاق الوسم ليهرب منه."""
import re

# مسافات ومحارف لا تُرى قد تُدس داخل الوسم: </not\u200bice> يبدو للقارئ وسماً سليماً
_GAP = "[\\s\u00ad\u061c\u180e\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff]*"
_NOTICE_TAG = re.compile("<" + _GAP + "(?:/" + _GAP + ")?" + "(?:" + _GAP.join("notice") + "|" + _GAP.join("pharmacist_answer") + ")"
                         + r"(?![a-z0-9])[^<>]*>?", re.IGNORECASE)


def escape_notice_tags(raw_text: str) -> str:
    """يحول <notice> و</notice> داخل النص إلى صيغة معطلة (&lt;notice&gt;)."""
    return _NOTICE_TAG.sub(lambda match: match.group().replace("<", "&lt;").replace(">", "&gt;"), str(raw_text))


def original_notice(raw_text: str, clarifications: list) -> str:
    """نص البلاغ الأصلي: نشيل التوضيحات المضافة في آخره (تضاف بـ \\n\\n)."""
    text = str(raw_text or "")
    for extra in reversed(clarifications or []):
        suffix = "\n\n" + str(extra)
        if text.endswith(suffix):
            text = text[: -len(suffix)]
    return text


def wrap_notice(raw_text: str, clarifications: list = None) -> str:
    """رسالة المحلل: البلاغ (غير موثوق) في وسم، وجواب الصيدلي في وسم آخر حتى لا يُقرأ تناقضاً داخل البلاغ."""
    message = f"<notice>\n{escape_notice_tags(original_notice(raw_text, clarifications))}\n</notice>"
    if clarifications:
        answer = escape_notice_tags("\n\n".join(map(str, clarifications)))
        message += f"\n<pharmacist_answer>\n{answer}\n</pharmacist_answer>"
    return message
