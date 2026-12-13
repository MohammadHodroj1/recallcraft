"""مصدر المخزون للوكيل: يقرأ ملفات CSV الحقيقية للعضو 2 (backend/data/inventory)."""
import csv

from backend.data import tools as data_tools

REQUIRED_COLUMNS = {"site", "product", "strength", "form", "lot", "qty", "expiry"}
INT_COLUMNS = ("qty", "daily_demand", "dispensed_before_stop")


def get_inventory_rows() -> list:
    """صفوف المخزون من ملفات CSV: (موقع، مستحضر، دفعة، كمية، صلاحية، استهلاك يومي).

    تُقرأ الملفات في كل استدعاء، فأي تغيير فيها يظهر فوراً (والبصمة تعتمد المحتوى نفسه).
    """
    files = sorted(data_tools.INVENTORY_DIR.glob("*.csv"))
    if not files:
        raise FileNotFoundError(f"No inventory CSV files in {data_tools.INVENTORY_DIR}")
    rows = []
    for path in files:
        with path.open(encoding="utf-8-sig", newline="") as source:
            reader = csv.DictReader(source)
            if not REQUIRED_COLUMNS.issubset(reader.fieldnames or []):
                raise ValueError(f"Missing inventory columns in {path.name}")
            for raw in reader:
                row = dict(raw)
                for name in INT_COLUMNS:
                    if row.get(name) not in (None, ""):
                        row[name] = int(row[name])
                rows.append(row)
    return rows
