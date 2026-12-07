"""فحص الروابط داخل البلاغ بـ Google Safe Browsing (خدمة خارجية تحتاج مفتاحاً)."""
import os
import re

from backend.agent.external_http import post_json

SAFE_BROWSING_URL = "https://safebrowsing.googleapis.com/v4/threatMatches:find"
TOOL_NAME = "check_notice_links"
MAX_URLS = 20
URL_PATTERN = re.compile(r"(?:https?://|www\.)[^\s<>\"'()\[\]{}]+", re.IGNORECASE)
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


def check_notice_links(case_id: str, raw_text: str = "") -> dict:
    """يفحص روابط البلاغ بنداء حقيقي. بلا روابط أو بلا مفتاح: لا شبكة ولا خطأ. raw_text يفرضه الكود."""
    urls = extract_urls(raw_text)
    if not urls:
        return {"urls_checked": 0, "unsafe": [], "source": "none"}
    api_key = os.getenv("GOOGLE_SAFE_BROWSING_KEY")
    if not api_key:
        return {"urls_checked": len(urls), "unsafe": [], "skipped": "no api key", "source": "none"}
    response, source = post_json(TOOL_NAME, SAFE_BROWSING_URL, build_request_body(urls),
                                 secret_params={"key": api_key})
    return {"urls_checked": len(urls), "unsafe": list_unsafe_urls(response), "source": source}
