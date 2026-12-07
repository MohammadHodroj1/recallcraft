"""سلسلة تدقيق مقاومة للتلاعب: كل حدث يحمل بصمة السابق، فأي تعديل أو حذف أو إعادة ترتيب ينكشف."""
import hashlib
import json
from datetime import datetime

FIRST_PREVIOUS_HASH = "0" * 64
ENTRY_FIELDS = ("index", "time", "actor", "action", "details", "previous_hash")


def compute_entry_hash(previous_hash: str, entry: dict) -> str:
    """sha256 لبصمة السابق مع JSON قانوني للحدث (بدون حقل hash نفسه)."""
    body = {key: value for key, value in entry.items() if key != "hash"}
    canonical = json.dumps(body, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256((previous_hash + canonical).encode("utf-8")).hexdigest()


def append_chained_entry(case: dict, entry: dict) -> dict:
    """يضيف حدثاً للسلسلة (تُنشأ القائمة عند الحاجة للقضايا القديمة) ويعيد الحدث المخزن."""
    chain = case.setdefault("audit_chain", [])
    previous_hash = chain[-1]["hash"] if chain else FIRST_PREVIOUS_HASH
    chained = {"index": len(chain), "time": datetime.now().isoformat(timespec="seconds"),
               "actor": entry["actor"], "action": entry["action"], "details": entry["details"],
               "previous_hash": previous_hash}
    chained["hash"] = compute_entry_hash(previous_hash, chained)
    chain.append(chained)
    return chained


def verify_audit_chain(case: dict) -> dict:
    """يتحقق من السلسلة كلها ويعيد {"valid", "broken_at", "entries"}."""
    chain = case.get("audit_chain") or []
    previous_hash = FIRST_PREVIOUS_HASH
    for position, entry in enumerate(chain):
        expected = compute_entry_hash(previous_hash, entry)
        if (entry.get("index") != position or entry.get("previous_hash") != previous_hash
                or entry.get("hash") != expected):
            return {"valid": False, "broken_at": position, "entries": len(chain)}
        previous_hash = entry["hash"]
    return {"valid": True, "broken_at": None, "entries": len(chain)}
