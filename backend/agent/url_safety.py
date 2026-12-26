"""فحص الروابط داخل البلاغ بـ Google Safe Browsing (خدمة خارجية تحتاج مفتاحاً، ولغير الاستخدام التجاري).

شروط Google: التحذير يُعرض ما دامت النتيجة صالحة فقط (cacheDuration)، ولا تُحفظ نسخة منها بعد ذلك.
لذلك تبقى النتيجة في ذاكرة الخادم وتصل إلى صفحة الصيدلي مباشرة، ولا تدخل القضية أو التقرير أو كلام Claude.
"""
import os
import re
import time

from backend.agent.external_http import post_json

SAFE_BROWSING_URL = "https://safebrowsing.googleapis.com/v4/threatMatches:find"
TOOL_NAME = "check_notice_links"
MAX_URLS = 20
URL_PATTERN = re.compile(r"(?:https?://|www\.)[^\s<>\"'()\[\]{}]+", re.IGNORECASE)
DEFAULT_VALID_SECONDS = 300
MAX_VALID_SECONDS = 30 * 60  # حد الشروط الأعلى مهما كان الرد
_results = {}  # {case_id: (وقت الانتهاء، الروابط المشتبه بها)}
THREAT_TYPES = ["MALWARE", "SOCIAL_ENGINEERING", "UNWANTED_SOFTWARE", "POTENTIALLY_HARMFUL_APPLICATION"]


def extract_urls(text: str) -> list:
    """روابط http/https وwww. بلا تكرار وبحد أقصى 20، بترتيب ظهورها."""
    urls = []
    for match in URL_PATTERN.findall(text or ""):
        url = match.rstrip(".,;:!?")
        if url not in urls:
            urls.append(url)
    return urls[:MAX_URLS]


def build_request_body(urls: list) -> dict:
    """جسم طلب threatMatches:find."""
    return {"client": {"clientId": "recallcraft", "clientVersion": "1.0"},
            "threatInfo": {"threatTypes": THREAT_TYPES, "platformTypes": ["ANY_PLATFORM"],
                           "threatEntryTypes": ["URL"], "threatEntries": [{"url": url} for url in urls]}}


def list_unsafe_urls(response: dict) -> list:
    """الروابط الخطرة من استجابة Google: [{url, threat_type}]."""
    return [{"url": match["threat"]["url"], "threat_type": match.get("threatType")}
            for match in (response or {}).get("matches", [])]


def read_valid_seconds(response: dict) -> float:
    """أقصر cacheDuration في الرد ("300.000s") وبحد أقصى 30 دقيقة. مدة غير مقروءة = خمس دقائق."""
    found = [re.fullmatch(r"(\d+(?:\.\d+)?)s", str(match.get("cacheDuration")))
             for match in (response or {}).get("matches", [])]
    seconds = [float(duration.group(1)) if duration else DEFAULT_VALID_SECONDS for duration in found]
    return min([*seconds, MAX_VALID_SECONDS]) if seconds else DEFAULT_VALID_SECONDS


def read_link_result(case_id: str):
    """الروابط المشتبه بها ما دامت النتيجة صالحة، وإلا None. كل نتيجة منتهية تُحذف من الذاكرة."""
    for key, (expires_at, _unsafe) in list(_results.items()):
        if time.monotonic() >= expires_at:
            _results.pop(key, None)
    return _results.get(case_id, (0, None))[1]


def check_notice_links(case_id: str, raw_text: str = "") -> dict:
    """يفحص روابط البلاغ بنداء حقيقي، ويعيد عددها فقط؛ النتيجة نفسها عند read_link_result.

    بلا روابط أو بلا مفتاح: لا شبكة ولا خطأ. raw_text يفرضه الكود.
    """
    urls = extract_urls(raw_text)
    _results.pop(case_id, None)
    if not urls:
        return {"urls_checked": 0, "source": "none"}
    api_key = os.getenv("GOOGLE_SAFE_BROWSING_KEY")
    if not api_key:
        return {"urls_checked": len(urls), "skipped": "no api key", "source": "none"}
    response, source = post_json(TOOL_NAME, SAFE_BROWSING_URL, build_request_body(urls),
                                 secret_params={"key": api_key})
    if source == "live":  # رد مسجّل قديم لا يجوز أن يظهر كتحذير
        _results[case_id] = (time.monotonic() + read_valid_seconds(response), list_unsafe_urls(response))
    return {"urls_checked": len(urls), "source": source}
