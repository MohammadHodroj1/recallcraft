"""مصدر المخزون للوكيل: مكان واحد نبدّله لاحقاً بـ get_inventory() الحقيقية من العضو 2."""
from backend.data.tools import FAKE_INVENTORY


def get_inventory_rows() -> list:
    """يعيد نسخاً من صفوف المخزون (موقع، مستحضر، دفعة، كمية، صلاحية، استهلاك يومي)."""
    return [dict(row) for row in FAKE_INVENTORY]
