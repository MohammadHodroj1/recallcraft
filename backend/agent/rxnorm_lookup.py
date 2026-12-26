"""هوية الدواء الرسمية من NLM RxNorm (خدمة عامة بلا مفتاح)."""
import re
from difflib import SequenceMatcher

from backend.agent.arabic_terms import KNOWN_DRUGS
from backend.agent.drug_names import GENERAL_WORDS, mentions, to_english, us_names
from backend.agent.external_http import fetch_json
from backend.agent.product_text import strength_key

RXNORM_URL = "https://rxnav.nlm.nih.gov/REST"
TOOL_NAME = "lookup_drug_identity"
MAX_NAME_LOOKUPS = 3
MIN_WORD_SIMILARITY = 0.8  # "Amoxicilin" تشبه "amoxicillin" بنسبة 0.95


def _strength_for_search(strength) -> str:
    """أسماء RxNorm بالمليغرام: البحث عن «0.5 g» يعيد أقراص 1000 MG، وعن «500 mg» يعيد الصحيح."""
    english, key = to_english(strength), strength_key(strength)
    in_grams = re.search(r"\d\s*(?:g|gm|grams?)\b", english, re.IGNORECASE)
    return f"{key[:-2]} mg" if in_grams and re.fullmatch(r"[\d.]+mg", key) else english


def build_search_term(notice: dict) -> str:
    """نص البحث: المنتج والتركيز والشكل."""
    parts = [to_english(notice.get("product") or ""), _strength_for_search(notice.get("strength") or ""),
             to_english(notice.get("form") or "")]
    return " ".join(part.strip() for part in parts if part.strip())  # RxNorm بالإنجليزية فقط


def rank_candidates(approximate: dict) -> list:
    """المرشحون من الأعلى score، وكل rxcui مرة واحدة."""
    candidates = (approximate or {}).get("approximateGroup", {}).get("candidate") or []
    unique = {}
    for item in sorted(candidates, key=lambda item: float(item.get("score", 0)), reverse=True):
        unique.setdefault(item["rxcui"], item)
    return list(unique.values())


def _find_named_candidate(candidates: list) -> tuple:
    """(المرشح، اسمه الرسمي) لأول مرشح له اسم: رقم rxcui متقاعد يعود بلا اسم، كما في «Metformin 1000 mg tablet»."""
    for candidate in candidates[:MAX_NAME_LOOKUPS]:
        properties, _ = fetch_json(TOOL_NAME, f"{RXNORM_URL}/rxcui/{candidate['rxcui']}/properties.json")
        name = ((properties or {}).get("properties") or {}).get("name")
        if name:
            return candidate, name
    return candidates[0], None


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
    official_words = list_name_words(official_name)
    known_drugs = KNOWN_DRUGS | {word for pair in us_names().items() for text in pair for word in list_name_words(text)}
    asked, offered = known_drugs & set(words) - GENERAL_WORDS, known_drugs & set(official_words) - GENERAL_WORDS
    if asked and offered and not asked & offered:
        return False  # losartan وvalsartan اسمان معروفان ومختلفان مهما تشابها كتابة
    return any(SequenceMatcher(None, word, official).ratio() >= MIN_WORD_SIMILARITY
               for word in words for official in official_words)


def lookup_drug_identity(case_id: str, notice: dict = None) -> dict:
    """يبحث عن rxcui والاسم الرسمي بنداء حقيقي لـ RxNorm. notice يفرضه الكود."""
    if notice is None:
        raise ValueError("lookup_drug_identity needs the parsed notice (run parse_notice first)")
    term = build_search_term(notice)
    approximate, source = fetch_json(TOOL_NAME, f"{RXNORM_URL}/approximateTerm.json",
                                     {"term": term, "maxEntries": 3})
    candidates = rank_candidates(approximate)
    if not candidates:
        return {"found": False, "search_term": term, "source": source}
    best, official_name = _find_named_candidate(candidates)
    if not is_name_plausible(notice.get("product"), official_name):
        return {"found": False, "search_term": term, "rejected_candidate": official_name,
                "reason": "candidate name does not resemble the notice product", "source": source}
    return {"found": True, "rxcui": best["rxcui"], "official_name": official_name,
            "search_term": term, "score": float(best.get("score", 0)), "source": source}
