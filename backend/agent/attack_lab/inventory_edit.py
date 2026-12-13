"""محاكاة تغيّر المخزون بعد الموافقة: نسخة مؤقتة من ملفات CSV بدل تعديل الأصل."""
import csv
import shutil
import tempfile
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

from backend.data import tools as data_tools


@contextmanager
def inventory_changed(site: str, lot: str, qty_delta: int):
    """داخل الكتلة يقرأ الوكيل نسخة مؤقتة فيها كمية (site, lot) معدّلة؛ الملفات الأصلية لا تُمس."""
    with tempfile.TemporaryDirectory() as directory:
        copy_dir = Path(directory)
        changed = 0
        for source in data_tools.INVENTORY_DIR.glob("*.csv"):
            target = copy_dir / source.name
            shutil.copy(source, target)
            with target.open(encoding="utf-8-sig", newline="") as handle:
                reader = csv.DictReader(handle)
                fieldnames, rows = reader.fieldnames, list(reader)
            for row in rows:
                if row["site"] == site and row["lot"] == lot:
                    row["qty"] = str(int(row["qty"]) + qty_delta)
                    changed += 1
            with target.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=fieldnames)
                writer.writeheader()
                writer.writerows(rows)
        if not changed:
            raise LookupError(f"no inventory row for {site} / {lot}")
        with mock.patch.object(data_tools, "INVENTORY_DIR", copy_dir):
            yield
