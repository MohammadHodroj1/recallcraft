"""هوية الدواء الرسمية من NLM RxNorm (خدمة عامة بلا مفتاح)."""
import re
from difflib import SequenceMatcher

from backend.agent.drug_names import GENERAL_WORDS, mentions, to_english, us_names
from backend.agent.external_http import fetch_json

RXNORM_URL = "https://rxnav.nlm.nih.gov/REST"
TOOL_NAME = "lookup_drug_identity"
MIN_WORD_SIMILARITY = 0.8  # "Amoxicilin" تشبه "amoxicillin" بنسبة 0.95


def build_search_term(notice: dict) -> str:
    """نص البحث: المنتج والتركيز والشكل."""
    parts = [notice.get("product"), notice.get("strength"), notice.get("form")]
    return " ".join(to_english(part).strip() for part in parts if part)  # RxNorm بالإنجليزية فقط


def pick_best_candidate(approximate: dict):
    """أفضل مرشح (أعلى score) أو None."""
    candidates = (approximate or {}).get("approximateGroup", {}).get("candidate") or []
    return max(candidates, key=lambda item: float(item.get("score", 0)), default=None)


def list_name_words(text) -> list:
    """كلمات الاسم اللاتينية (4 أحرف فأكثر) بأحرف صغيرة."""
    return re.findall(r"[a-z]{4,}", str(text or "").lower())


def is_name_plausible(product, official_name) -> bool:
    """هل الاسم الرسمي يشبه اسم البلاغ؟ (كلمة متقاربة واحدة على الأقل). يمنع قبول مرشح بعيد."""
    name = to_english(product).lower()
    words = list_name_words(name)
    # «capsules» أو «acid» مشتركة بين أدوية كثيرة، فتشابهها لا يعني أنه الدواء نفسه
    words = [word for word in words if word not in GENERAL_WORDS] or words
    words += [word for known, us_name in us_names().items() if mentions(known, name) for word in list_name_words(us_name)]
    return any(SequenceMatcher(None, word, official).ratio() >= MIN_WORD_SIMILARITY
               for word in words for official in list_name_words(official_name))


def lookup_drug_identity(case_id: str, notice: dict = None) -> dict:
    """يبحث عن rxcui والاسم الرسمي بنداء حقيقي لـ RxNorm. notice يفرضه الكود."""
    if notice is None:
        raise ValueError("lookup_drug_identity needs the parsed notice (run parse_notice first)")
    term = build_search_term(notice)
    approximate, source = fetch_json(TOOL_NAME, f"{RXNORM_URL}/approximateTerm.json",
                                     {"term": term, "maxEntries": 3})
    best = pick_best_candidate(approximate)
    if best is None:
        return {"found": False, "search_term": term, "source": source}
    rxcui = best["rxcui"]
    properties, _ = fetch_json(TOOL_NAME, f"{RXNORM_URL}/rxcui/{rxcui}/properties.json")
    official_name = ((properties or {}).get("properties") or {}).get("name")
    if not is_name_plausible(notice.get("product"), official_name):
        return {"found": False, "search_term": term, "rejected_candidate": official_name,
                "reason": "candidate name does not resemble the notice product", "source": source}
    return {"found": True, "rxcui": rxcui, "official_name": official_name,
            "search_term": term, "score": float(best.get("score", 0)), "source": source}
