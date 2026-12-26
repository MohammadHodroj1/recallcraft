"""سجلات السحب الرسمية من openFDA (drug enforcement، بلا مفتاح). النصوص غير موثوقة: بيانات فقط."""
import re

from backend.agent.drug_names import to_english
from backend.agent.external_http import fetch_json
from backend.agent.notice_parser import normalize_lot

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


def find_matching_lots(notice_lots: list, record: dict) -> list:
    """دفعات البلاغ الموجودة كرقم كامل في سجل واحد: B-204 لا تطابق AB2049، والكتابة B204 أو B 204 مقبولة.

    دفعة من أرقام فقط نبحث عنها في code_info وحده: 500 في وصف المنتج تركيز لا دفعة."""
    codes = str(record.get("code_info") or "")
    everything = f"{codes} {record.get('product_description') or ''}"
    found = []
    for lot in notice_lots:
        key = normalize_lot(lot)
        whole_lot = r"(?<![A-Za-z0-9])" + r"[\s\-]*".join(map(re.escape, key)) + r"(?![A-Za-z0-9])"
        if key and re.search(whole_lot, codes if key.isdigit() else everything, re.IGNORECASE):
            found.append(lot)
    return found


def shorten_recall(record: dict) -> dict:
    """يختصر سجل السحب للحقول المهمة وبنص مقصوص."""
    return {field: str(record.get(field, ""))[:MAX_TEXT] for field in RECALL_FIELDS}


# اسم RxNorm: المادة ثم التركيز ثم الشكل، وبلا تركيز يلي الشكل المادة مباشرة: «amoxicillin Oral Capsule»
_AFTER_INGREDIENT = re.compile(r"\s(?:\d|(?:Oral|Topical|Inject\w+|Ophthalmic|Otic|Nasal|Rectal|Vaginal|Inhal\w+|Transdermal|Sublingual"
                               r"|Buccal|Chewable|Extended|Delayed|Disintegrating|Prefilled|Metered|Dry|Pen|Cartridge)\b)")


def choose_search_name(notice: dict, drug_identity: dict = None) -> str:
    """اسم البحث: المادة الفعالة من RxNorm إن وُجدت (تصحح الإملاء)، وإلا اسم البلاغ."""
    if drug_identity and drug_identity.get("found") and drug_identity.get("official_name"):
        official = re.sub(r"^\d+ HR ", "", drug_identity["official_name"])  # «12 HR amoxicillin 1000 MG ...»
        name = _AFTER_INGREDIENT.split(official, maxsplit=1)[0].strip()
        if name:
            return name
    return to_english(notice.get("product"))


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
