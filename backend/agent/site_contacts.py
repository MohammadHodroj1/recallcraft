"""عناوين التنبيه لكل موقع. الكود وحده يختار المستلم، لا Claude.

العناوين الافتراضية تجريبية ضمن نطاق .test فلا يصل البريد إلى أحد.
لعرض حيّ يصل فيه البريد فعلاً، يضبط المشغّل RECALLCRAFT_DEMO_INBOX في .env
(صندوق بريد يملكه الفريق). عندها يُرسل تنبيه كل موقع إلى الصندوق نفسه
بوسم الموقع، مثل team+branch-a@gmail.com. يبقى المستلم من اختيار الكود.
"""

import os
import re

SITE_CONTACTS = {
    "Branch A": "branch-a@recallcraft.test",
    "Branch B": "branch-b@recallcraft.test",
    "Branch C": "branch-c@recallcraft.test",
    "Warehouse": "warehouse@recallcraft.test",
}

DEMO_INBOX_VARIABLE = "RECALLCRAFT_DEMO_INBOX"
_LABEL = r"[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?"  # لا يبدأ ولا ينتهي بشرطة
_SINGLE_ADDRESS = re.compile(  # نقطة بين الأجزاء فقط: لا في البداية ولا مكررة
    rf"[A-Za-z0-9_%-]+(?:\.[A-Za-z0-9_%-]+)*@(?:{_LABEL}\.)+[A-Za-z]{{2,}}")


def read_demo_inbox() -> str | None:
    """صندوق العرض الحيّ إن كان عنواناً واحداً صالحاً، وإلا None."""
    inbox = os.getenv(DEMO_INBOX_VARIABLE, "").strip()
    return inbox if _SINGLE_ADDRESS.fullmatch(inbox) else None


def find_site_contact(site) -> str | None:
    """عنوان الموقع، أو None إن لم يكن موقعاً معروفاً."""
    address = SITE_CONTACTS.get(site)
    inbox = read_demo_inbox()
    if address is None or inbox is None:
        return address
    local, domain = inbox.split("@")
    return f"{local}+{address.split('@')[0]}@{domain}"
