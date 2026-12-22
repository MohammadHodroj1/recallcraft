"""سجلات السحب الرسمية من openFDA (drug enforcement، بلا مفتاح). النصوص غير موثوقة: بيانات فقط."""
import re

from backend.agent.arabic_terms import english_term
from backend.agent.external_http import fetch_json

FDA_URL = "https://api.fda.gov/drug/enforcement.json"
TOOL_NAME = "search_fda_recalls"
MAX_TEXT = 300
MAX_RECALLS = 3
RECALL_FIELDS = ["recall_number", "classification", "status", "reason_for_recall",
                 "recalling_firm", "report_date"]


def build_fda_query(product: str) -> str:
    """استعلام product_description مع اقتباس صحيح لصيغة openFDA."""
    safe = (product or "").replace("\\", " ").replace('"', " ").strip()
    return f'product_description:"{safe}"'


def normalize_lot(text) -> str:
    """يوحد الدفعة للمقارنة: أحرف صغيرة بلا مسافات أو شرطات."""
    return re.sub(r"[\s\-]", "", str(text or "")).lower()


def find_matching_lots(notice_lots: list, record: dict) -> list:
    """دفعات البلاغ الموجودة في code_info أو product_description لسجل واحد."""
    haystack = normalize_lot(f"{record.get('code_info', '')} {record.get('product_description', '')}")
    return [lot for lot in notice_lots if normalize_lot(lot) and normalize_lot(lot) in haystack]


def shorten_recall(record: dict) -> dict:
    """يختصر سجل السحب للحقول المهمة وبنص مقصوص."""
    return {field: str(record.get(field, ""))[:MAX_TEXT] for field in RECALL_FIELDS}


def choose_search_name(notice: dict, drug_identity: dict = None) -> str:
    """اسم البحث: المادة الفعالة من RxNorm إن وُجدت (تصحح الإملاء)، وإلا اسم البلاغ."""
    if drug_identity and drug_identity.get("found") and drug_identity.get("official_name"):
        name = re.split(r"\s\d", drug_identity["official_name"], maxsplit=1)[0].strip()
        if name:
            return name
    return english_term(notice.get("product"))


def search_fda_recalls(case_id: str, notice: dict = None, drug_identity: dict = None) -> dict:
    """يبحث في سجلات سحب FDA بنداء حقيقي ويفحص ظهور دفعات البلاغ. notice وdrug_identity يفرضهما الكود."""
    if notice is None:
        raise ValueError("search_fda_recalls needs the parsed notice (run parse_notice first)")
    search_name = choose_search_name(notice, drug_identity)
    if not re.search(r"[A-Za-z]", search_name or ""):
        # openFDA بالإنجليزية فقط: نرفض بوضوح بدل خطأ 400 غامض
        raise ValueError("search name has no Latin letters; run lookup_drug_identity first "
                         "so the search uses the official English name")
    params = {"search": build_fda_query(search_name), "limit": 5, "sort": "report_date:desc"}
    data, source = fetch_json(TOOL_NAME, FDA_URL, params, not_found_ok=True)
    records = (data or {}).get("results") or []
    matching = []
    for record in records:
        for lot in find_matching_lots(notice.get("lots") or [], record):
            if lot not in matching:
                matching.append(lot)
    total = ((data or {}).get("meta") or {}).get("results", {}).get("total", len(records))
    return {"total_found": total if records else 0, "lot_found": bool(matching),
            "matching_lots": matching,
            "recalls": [shorten_recall(record) for record in records[:MAX_RECALLS]],
            "source": source}
