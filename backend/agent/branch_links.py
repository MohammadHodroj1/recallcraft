"""روابط الفروع الموقّعة: كل رابط يصلح لفرع واحد ولنسخة خطة واحدة ولمدة محدودة.

لا يُخزَّن الرمز ولا الرابط داخل القضية، لأن القضية تُعرض كاملة عبر GET.
الرمز = وقت الانتهاء + HMAC-SHA256 على (القضية | الفرع | نسخة الخطة | وقت الانتهاء).

ماذا يحمي: فتح رابط فرع لتأكيد استلام فرع آخر، ورابط من خطة قديمة بعد إعادة التخطيط،
ورابطاً معدّلاً أو منتهياً. ماذا لا يحمي: مهاجماً من الخارج، لأن صفحة الصيدلي وواجهة الروابط
بلا تسجيل دخول في نسخة العرض، ولا رابطاً صحيحاً أُرسل لشخص آخر. الحماية من الخارج تحتاج حسابات.
"""
import hashlib
import hmac
import os
import re
import secrets
import time
from urllib.parse import urlencode

LINK_TTL_SECONDS = 72 * 3600
# صيغة واحدة بالضبط: ثوانٍ بلا صفر بادئ ولا أرقام غير لاتينية، ثم 32 خانة hex صغيرة
TOKEN_FORMAT = re.compile(r"[1-9][0-9]{0,11}\.[0-9a-f]{32}")
# المفتاح من الإعدادات إن وُجد، وإلا مفتاح عشوائي يموت مع إعادة تشغيل الخادم (والقضايا المستضافة تُمسح معه)
_SECRET = (os.getenv("RECALLCRAFT_LINK_SECRET") or "").encode() or secrets.token_bytes(32)


def _signature(case_id: str, site: str, plan_revision, expires: int) -> str:
    message = f"{case_id}|{site}|{plan_revision}|{expires}".encode()
    return hmac.new(_SECRET, message, hashlib.sha256).hexdigest()[:32]


def make_token(case_id: str, site: str, plan_revision, now: float = None) -> str:
    expires = int(now if now is not None else time.time()) + LINK_TTL_SECONDS
    return f"{expires}.{_signature(case_id, site, plan_revision, expires)}"


def token_problem(token, case_id: str, site: str, plan_revision, now: float = None):
    """None إن صلح الرمز، وإلا سبب قصير: missing أو malformed أو expired أو invalid."""
    if not token:
        return "missing"
    if not TOKEN_FORMAT.fullmatch(str(token)):
        return "malformed"
    expires, _, signature = str(token).partition(".")
    expected = _signature(case_id, site, plan_revision, int(expires))
    if not hmac.compare_digest(signature, expected):
        return "invalid"  # فرع آخر أو خطة أخرى أو رمز معدّل
    if int(expires) < int(now if now is not None else time.time()):
        return "expired"
    return None


def public_base() -> str:
    """عنوان الموقع للروابط في الإيميل. Render يضبط RENDER_EXTERNAL_URL تلقائياً."""
    return os.getenv("RECALLCRAFT_PUBLIC_URL") or os.getenv("RENDER_EXTERNAL_URL") or ""


def branch_url(case_id: str, site: str, plan_revision, base: str = None) -> str:
    base = (base if base is not None else public_base()).rstrip("/")
    query = urlencode({"case": case_id, "site": site, "token": make_token(case_id, site, plan_revision)})
    return f"{base}/branch.html?{query}"
