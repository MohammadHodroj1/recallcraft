"""طلب JSON من خدمة خارجية بأمان: مهلة وأخطاء واضحة، ووضع تسجيل ووضع بلا إنترنت للعرض."""
import hashlib
import json
import os
from pathlib import Path

import httpx

RECORDED_DIR = Path(__file__).parent / "recorded"


class ExternalToolError(Exception):
    """فشل استدعاء أداة خارجية (مهلة، خطأ HTTP، أو JSON غير صالح)."""


def is_flag_on(name: str) -> bool:
    """هل متغير البيئة يساوي 1؟"""
    return os.getenv(name) == "1"


def build_recording_path(tool_name: str, url: str, params: dict) -> Path:
    """مسار ملف التسجيل: sha256 للرابط مع الوسائط مرتبة."""
    key = url + json.dumps(sorted((params or {}).items()), ensure_ascii=False)
    return RECORDED_DIR / tool_name / f"{hashlib.sha256(key.encode('utf-8')).hexdigest()}.json"


def read_recorded_response(path: Path, tool_name: str):
    """يقرأ استجابة مسجلة، وإن لم توجد يرفع ExternalToolError."""
    if not path.exists():
        raise ExternalToolError(f"no recorded response for {tool_name} ({path.name})")
    return json.loads(path.read_text(encoding="utf-8"))


def save_recorded_response(path: Path, data) -> None:
    """يحفظ استجابة حية للعرض بلا إنترنت."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def fetch_live_json(tool_name: str, url: str, params: dict, timeout: float, not_found_ok: bool):
    """طلب GET حي. 404 يعيد None إن سمح المستدعي."""
    try:
        response = httpx.get(url, params=params, timeout=timeout)
    except httpx.TimeoutException as error:
        raise ExternalToolError(f"{tool_name} timed out after {timeout}s") from error
    except httpx.HTTPError as error:
        raise ExternalToolError(f"{tool_name} request failed: {error}") from error
    if response.status_code == 404 and not_found_ok:
        return None
    if response.status_code >= 400:
        raise ExternalToolError(f"{tool_name} returned HTTP {response.status_code}")
    try:
        return response.json()
    except ValueError as error:
        raise ExternalToolError(f"{tool_name} returned invalid JSON") from error


def redact_secrets(text: str, secret_params: dict) -> str:
    """يخفي قيم المفاتيح السرية من أي نص (للأخطاء والسجلات)."""
    for value in (secret_params or {}).values():
        if value:
            text = text.replace(str(value), "[REDACTED]")
    return text


def post_live_json(tool_name: str, url: str, body: dict, secret_params: dict, timeout: float):
    """طلب POST حي. المفتاح السري يذهب في وسائط الرابط ولا يظهر في أي خطأ."""
    try:
        response = httpx.post(url, params=secret_params, json=body, timeout=timeout)
    except httpx.TimeoutException:
        raise ExternalToolError(f"{tool_name} timed out after {timeout}s") from None
    except httpx.HTTPError as error:
        message = redact_secrets(str(error), secret_params)
        raise ExternalToolError(f"{tool_name} request failed: {message}") from None
    if response.status_code >= 400:
        raise ExternalToolError(f"{tool_name} returned HTTP {response.status_code}")
    try:
        return response.json()
    except ValueError:
        raise ExternalToolError(f"{tool_name} returned invalid JSON") from None


def post_json(tool_name: str, url: str, body: dict, secret_params: dict = None,
              timeout: float = 10) -> tuple:
    """يعيد (البيانات, المصدر) كـ fetch_json لكن بـ POST. مفتاح التسجيل بلا secret_params أبداً."""
    path = build_recording_path(tool_name, url, {"body": json.dumps(body, sort_keys=True, ensure_ascii=False)})
    if is_flag_on("RECALLCRAFT_OFFLINE"):
        return read_recorded_response(path, tool_name), "recorded"
    data = post_live_json(tool_name, url, body, secret_params, timeout)
    if is_flag_on("RECALLCRAFT_RECORD"):
        save_recorded_response(path, data)
    return data, "live"


def fetch_json(tool_name: str, url: str, params: dict = None, timeout: float = 10,
               not_found_ok: bool = False) -> tuple:
    """يعيد (البيانات, المصدر) حيث المصدر live أو recorded. 404 مع not_found_ok يعيد (None, ...)."""
    path = build_recording_path(tool_name, url, params)
    if is_flag_on("RECALLCRAFT_OFFLINE"):
        return read_recorded_response(path, tool_name), "recorded"
    data = fetch_live_json(tool_name, url, params, timeout, not_found_ok)
    if is_flag_on("RECALLCRAFT_RECORD"):
        save_recorded_response(path, data)
    return data, "live"
