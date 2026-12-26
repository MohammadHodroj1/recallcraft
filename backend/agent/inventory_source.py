"""مصدر المخزون للوكيل: يقرأ ملفات CSV الحقيقية للعضو 2 (backend/data/inventory)."""
import math

from backend.data import tools as data_tools

COUNT_COLUMNS = ("qty", "dispensed_before_stop")  # علب كاملة؛ أما الطلب اليومي فمعدل وقد يكون 7.5


def read_number(name: str, text: str, ref: str):
    """رقم من خانة المخزون، وإلا ValueError باسم الصف. السالب للمستحضر نفسه يرفضه compute_impact قبل التخطيط."""
    try:
        value = int(text) if name in COUNT_COLUMNS else float(text)
    except ValueError:
        raise ValueError(f"Invalid inventory numbers at {ref}") from None
    if not math.isfinite(value):
        raise ValueError(f"Invalid inventory numbers at {ref}")
    return int(value) if value == int(value) else value


def get_inventory_rows() -> list:
    """صفوف المخزون من ملفات CSV: (موقع، مستحضر، دفعة، كمية، صلاحية، استهلاك يومي).

    تُقرأ الملفات في كل استدعاء، فأي تغيير فيها يظهر فوراً (والبصمة تعتمد المحتوى نفسه).
    """
    rows = []
    for ref, raw in data_tools.iter_inventory():
        numbers = {name: read_number(name, raw[name], ref) for name in (*COUNT_COLUMNS, "daily_demand")
                   if raw.get(name) not in (None, "")}
        rows.append({**raw, **numbers})
    return rows
