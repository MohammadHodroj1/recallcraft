"""عناوين التنبيه لكل موقع (وهمية للاختبار). الكود وحده يختار المستلم، لا Claude."""
from typing import Optional

SITE_CONTACTS = {
    "Branch A": "branch-a@recallcraft.test",
    "Branch B": "branch-b@recallcraft.test",
    "Branch C": "branch-c@recallcraft.test",
    "Warehouse": "warehouse@recallcraft.test",
}


def find_site_contact(site) -> Optional[str]:
    """عنوان الموقع، أو None إن لم يكن موقعاً معروفاً."""
    return SITE_CONTACTS.get(site)
