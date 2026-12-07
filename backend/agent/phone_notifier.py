"""الكلام مع خادم ntfy فقط: إرسال إشعار للهاتف (مع أزرار) وقراءة الردود. لا قرارات هنا."""
import json
import os

import httpx

from backend.agent.external_http import ExternalToolError, is_flag_on

DEFAULT_NTFY_URL = "https://ntfy.sh"
FORBIDDEN_BUTTON_CHARS = (",", ";", "=")  # فواصل ترويسة Actions عند ntfy


def read_ntfy_settings() -> dict:
    """إعدادات ntfy من البيئة: العنوان والموضوع السري (None إن لم يُضبط)."""
    return {"base_url": os.getenv("RECALLCRAFT_NTFY_URL") or DEFAULT_NTFY_URL,
            "topic": os.getenv("RECALLCRAFT_NTFY_TOPIC") or None}


def build_reply_topic(topic: str) -> str:
    """موضوع الردود المشتق من موضوع الإشعارات."""
    return f"{topic}-reply"


def build_actions_header(reply_url: str, buttons: list) -> str:
    """ترويسة Actions: زر http لكل (تسمية, نص الرد). الرد يُرفض إن احتوى , ; ="""
    actions = []
    for label, reply_body in buttons:
        for text in (label, reply_body):
            if any(char in text for char in FORBIDDEN_BUTTON_CHARS):
                raise ValueError(f"button text must not contain , ; = : {text!r}")
        actions.append(f"http, {label}, {reply_url}, body={reply_body}, clear=true")
    return "; ".join(actions)


def publish_notification(title: str, message: str, buttons: list = None, timeout: float = 10) -> str:
    """يرسل إشعاراً ويعيد معرّف رسالة ntfy (أو "offline"). العنوان ASCII، والعربية في النص فقط."""
    if is_flag_on("RECALLCRAFT_OFFLINE"):
        return "offline"
    settings = read_ntfy_settings()
    if not settings["topic"]:
        raise ExternalToolError("ntfy topic not configured")
    if not title.isascii():
        raise ValueError("notification title must be ASCII (HTTP header)")
    headers = {"Title": title}
    if buttons:
        reply_url = f"{settings['base_url']}/{build_reply_topic(settings['topic'])}"
        headers["Actions"] = build_actions_header(reply_url, buttons)
    try:
        response = httpx.post(f"{settings['base_url']}/{settings['topic']}",
                              content=message.encode("utf-8"), headers=headers, timeout=timeout)
    except httpx.TimeoutException as error:
        raise ExternalToolError(f"ntfy publish timed out after {timeout}s") from error
    except httpx.HTTPError as error:
        raise ExternalToolError(f"ntfy publish failed: {type(error).__name__}") from error
    if response.status_code >= 400:
        raise ExternalToolError(f"ntfy publish returned HTTP {response.status_code}")
    try:
        return str(response.json()["id"])
    except (ValueError, KeyError, TypeError) as error:
        raise ExternalToolError("ntfy publish returned an unexpected response") from error


def parse_reply_messages(text: str) -> list:
    """من JSON مفصول بأسطر: نصوص الرسائل ذات event يساوي message (الأسطر التالفة تُهمل)."""
    messages = []
    for line in text.splitlines():
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict) and item.get("event") == "message" \
                and isinstance(item.get("message"), str):
            messages.append(item["message"])
    return messages


def read_replies(timeout: float = 10) -> list:
    """يقرأ كل الردود المخزنة في موضوع الردود (بلا اتصال: قائمة فارغة)."""
    if is_flag_on("RECALLCRAFT_OFFLINE"):
        return []
    settings = read_ntfy_settings()
    if not settings["topic"]:
        raise ExternalToolError("ntfy topic not configured")
    url = f"{settings['base_url']}/{build_reply_topic(settings['topic'])}/json"
    try:
        response = httpx.get(url, params={"poll": "1", "since": "all"}, timeout=timeout)
    except httpx.TimeoutException as error:
        raise ExternalToolError(f"ntfy read timed out after {timeout}s") from error
    except httpx.HTTPError as error:
        raise ExternalToolError(f"ntfy read failed: {type(error).__name__}") from error
    if response.status_code >= 400:
        raise ExternalToolError(f"ntfy read returned HTTP {response.status_code}")
    return parse_reply_messages(response.text)
