"""معيار الأداء: parse_notice الحقيقي على سجلات سحب FDA الحقيقية، بأرقام صادقة.

تنبيه مهم: الحقيقة المرجعية (expected lots) تقريبية، تُستخرج بالتعبيرات النمطية
من code_info، وقد تفوت صيغاً غريبة أو تلتقط رموزاً زائدة.
"""
import argparse
import json
import re
from datetime import date, datetime
from pathlib import Path

from backend.agent.external_http import fetch_json
from backend.agent.notice_parser import DEFAULT_MODEL, normalize_lot, parse_notice

FDA_URL = "https://api.fda.gov/drug/enforcement.json"
TOOL_NAME = "fda_benchmark"
QUERY = "report_date:[20240101 TO 20261231] AND product_type:Drugs"
SORT = "report_date:desc"
FETCH_FACTOR = 3  # نجلب أكثر ثم نصفّي السجلات بلا code_info
PROJECT_ROOT = Path(__file__).resolve().parents[3]
DOCS_PATH = PROJECT_ROOT / "docs" / "benchmark.md"
RAW_DIR = PROJECT_ROOT / "runtime" / "benchmark"

# كلمة Lot/Batch ثم رمز اختياري (#, No., Number) ثم نقطتان اختياريتان
_LOT_LABEL_RE = re.compile(
    r"\b(?:lots?|batch(?:es)?)\b\s*(?:(?:#|no\.?|nos\.?|numbers?|num\.?)\s*)?[:#]?\s*",
    re.IGNORECASE,
)
# نهاية مقطع الدفعات: تاريخ انتهاء أو رمز آخر أو فاصلة منقوطة أو سطر جديد
_STOP_RE = re.compile(r"\b(?:exp(?:iry|iration|\.)?|ndc|upc|use by|best by|mfg|manufactured)\b|[;\n(]", re.IGNORECASE)
_DATE_RE = re.compile(r"^\d{1,2}[/\-.]\d{1,4}([/\-.]\d{1,4})?$")
_SKIP_WORDS = {"and", "or", "lot", "lots", "batch", "no", "number", "numbers", "thru", "through", "to", "all", "the"}


def fetch_sample_recalls(count: int = 20) -> list:
    """يجلب أحدث سجلات سحب الأدوية (استعلام ثابت) ويبقي من لها code_info فقط."""
    params = {"search": QUERY, "sort": SORT, "limit": count * FETCH_FACTOR}
    data, _source = fetch_json(TOOL_NAME, FDA_URL, params, timeout=30)
    records = (data or {}).get("results") or []
    with_code = [record for record in records if str(record.get("code_info") or "").strip()]
    return with_code[:count]


def build_notice_text(record: dict) -> str:
    """نص بلاغ واقعي بأسطر موسومة من حقول السجل."""
    lines = [
        ("Product", record.get("product_description")),
        ("Lot / Code information", record.get("code_info")),
        ("Reason for recall", record.get("reason_for_recall")),
        ("Classification", record.get("classification")),
        ("Recalling firm", record.get("recalling_firm")),
    ]
    return "\n".join(f"{label}: {str(value).strip()}" for label, value in lines if value)


def _split_segment_tokens(segment: str) -> list:
    """رموز الدفعات داخل مقطع واحد: نفصل بالفواصل والمسافات ونحذف التواريخ والكلمات."""
    tokens = []
    for raw in re.split(r"[,\s]+", segment):
        token = raw.strip(".:#")
        if len(token) < 3 or token.lower() in _SKIP_WORDS or _DATE_RE.match(token):
            continue
        if not any(ch.isdigit() for ch in token):
            continue
        tokens.append(token)
    return tokens


def extract_expected_lots(code_info: str) -> list:
    """دفعات متوقعة (تقريبية!) من code_info: الرموز بعد Lot / Lot # / Lot No / Lots: ..."""
    text = str(code_info or "")
    found = []
    for match in _LOT_LABEL_RE.finditer(text):
        rest = text[match.end():]
        stop = _STOP_RE.search(rest)
        segment = rest[:stop.start()] if stop else rest
        # مقطع طويل جداً بلا فاصل يعني أننا غالباً لم نفهم الصيغة، نقتطع لأول 200 حرف
        for token in _split_segment_tokens(segment[:200]):
            if token not in found:
                found.append(token)
    return found


def score_record(parsed: dict, expected_lots: list, code_info: str = "") -> dict:
    """يقارن مخرجات parse_notice بالمتوقع. المطابقة بعد normalize_lot."""
    extracted = [normalize_lot(lot) for lot in (parsed.get("lots") or [])]
    extracted = [lot for lot in extracted if lot]
    expected = [normalize_lot(lot) for lot in expected_lots if normalize_lot(lot)]
    haystack = normalize_lot(code_info)
    hits = [lot for lot in expected if lot in extracted]
    lots_wrong = [lot for lot in extracted if lot not in haystack] if code_info else []
    return {
        "has_ground_truth": bool(expected),
        "lots_correct": bool(expected) and len(hits) == len(expected),
        "lots_partial": bool(hits) and len(hits) < len(expected),
        "lots_wrong": len(lots_wrong),
        "asked_clarification": bool(parsed.get("needs_clarification")),
        "product_found": bool(parsed.get("product")),
    }


def pick_verdict(score: dict) -> str:
    """حكم قصير للجدول."""
    if score.get("error"):
        return "error"
    if not score["has_ground_truth"]:
        return "no ground truth"
    if score["lots_wrong"]:
        return "WRONG LOT"
    if score["lots_correct"]:
        return "correct"
    if score["lots_partial"]:
        return "partial"
    return "missed"


def summarize_rows(rows: list) -> dict:
    """المجاميع: العدد والنسب. نسب الدفعات على السجلات ذات الحقيقة المرجعية فقط."""
    graded = [row for row in rows if row["score"]["has_ground_truth"] and not row["score"].get("error")]
    total = len(rows)

    def count(predicate, items):
        return sum(1 for row in items if predicate(row["score"]))

    def pct(number, base):
        return round(100 * number / base, 1) if base else 0.0

    totals = {
        "records": total,
        "errors": sum(1 for row in rows if row["score"].get("error")),
        "graded_for_lots": len(graded),
        "lots_correct": count(lambda s: s["lots_correct"], graded),
        "lots_partial": count(lambda s: s["lots_partial"], graded),
        "records_with_wrong_lot": count(lambda s: s["lots_wrong"] > 0, graded),
        "asked_clarification": count(lambda s: s["asked_clarification"], rows),
        "product_found": count(lambda s: s["product_found"], rows),
    }
    totals["lots_correct_pct"] = pct(totals["lots_correct"], len(graded))
    totals["lots_partial_pct"] = pct(totals["lots_partial"], len(graded))
    totals["wrong_lot_pct"] = pct(totals["records_with_wrong_lot"], len(graded))
    totals["asked_clarification_pct"] = pct(totals["asked_clarification"], total)
    totals["product_found_pct"] = pct(totals["product_found"], total)
    return totals


def _short(text, limit: int = 40) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[:limit - 3] + "..."


def _cell(text) -> str:
    return str(text).replace("|", "/")


def write_report(rows: list, totals: dict, usage: dict, cost: dict, model: str, path: Path = DOCS_PATH) -> None:
    """يكتب docs/benchmark.md."""
    lines = [
        "# FDA benchmark",
        "",
        f"- Date: {date.today().isoformat()}",
        f"- Model: {model}",
        f"- openFDA query: `{QUERY}` (sort `{SORT}`, records without code_info dropped)",
        f"- Records: {totals['records']}",
        "- Component tested: `parse_notice` only (real Claude call, no tuning to these results).",
        "",
        "## Results per record",
        "",
        "| recall_number | product | expected lots | extracted lots | verdict |",
        "|---|---|---|---|---|",
    ]
    for row in rows:
        lines.append("| " + " | ".join(_cell(item) for item in (
            row["recall_number"], _short(row["product"]), _short(", ".join(row["expected_lots"]) or "-"),
            _short(", ".join(row["extracted_lots"]) or "-"), row["verdict"])) + " |")
    lines += [
        "",
        "## Totals",
        "",
        "| metric | count | percent |",
        "|---|---|---|",
        f"| lots fully correct (of {totals['graded_for_lots']} with ground truth) | {totals['lots_correct']} | {totals['lots_correct_pct']}% |",
        f"| lots partial | {totals['lots_partial']} | {totals['lots_partial_pct']}% |",
        f"| records with a lot NOT in the source text | {totals['records_with_wrong_lot']} | {totals['wrong_lot_pct']}% |",
        f"| asked for clarification (of {totals['records']}) | {totals['asked_clarification']} | {totals['asked_clarification_pct']}% |",
        f"| product found (of {totals['records']}) | {totals['product_found']} | {totals['product_found_pct']}% |",
        f"| API/parse errors | {totals['errors']} | - |",
        "",
        "## Cost of this run",
        "",
        f"- Claude calls: {usage.get('calls', 0)}; input tokens {usage.get('input_tokens', 0)}, "
        f"output tokens {usage.get('output_tokens', 0)}, cache write {usage.get('cache_creation_input_tokens', 0)}, "
        f"cache read {usage.get('cache_read_input_tokens', 0)}.",
        f"- Estimated cost: ${cost.get('usd', 0):.4f}" if cost else "- Estimated cost: unavailable",
        "",
        "## Limitations",
        "",
        "- The ground truth is approximate: expected lots are pulled from `code_info` with regular expressions "
        "(tokens after Lot / Lot # / Lot No / Lots:). Unusual formats can be missed or over-captured, "
        "so some `missed` or `partial` rows are ground-truth problems, not parser problems.",
        "- Records with no recognizable lot label have no ground truth and are excluded from the lot percentages.",
        "- The data is US FDA only, so formats do not represent other regulators or languages.",
        f"- Small sample ({totals['records']} records): percentages carry wide uncertainty.",
        "- The notice text is built from the FDA fields, so it is cleaner than a real pharmacy email or fax.",
        "- A wrong-lot check only tests that the extracted lot appears in the source text, not that it is the right lot.",
        "",
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


def run_benchmark(count: int = 20, client=None, records: list = None, write_files: bool = True) -> dict:
    """يشغل الجلب والتحليل والتقييم ويكتب التقرير. records/client للاختبار بلا شبكة."""
    from backend.agent.cost_tracker import UsageCountingClient, estimate_case_cost
    import os

    records = records if records is not None else fetch_sample_recalls(count)
    if client is None:
        from backend.agent.notice_parser import _get_client
        client = _get_client()
    case = {}
    counting = UsageCountingClient(client, case, "benchmark")
    model = os.getenv("RECALLCRAFT_MODEL", DEFAULT_MODEL)

    rows = []
    for record in records:
        code_info = str(record.get("code_info") or "")
        expected = extract_expected_lots(code_info)
        row = {"recall_number": record.get("recall_number", "?"), "product": record.get("product_description", ""),
               "expected_lots": expected, "extracted_lots": [], "error": None}
        try:
            parsed = parse_notice(row["recall_number"], build_notice_text(record), client=counting)
            row["extracted_lots"] = list(parsed.get("lots") or [])
            row["score"] = score_record(parsed, expected, code_info)
        except Exception as error:  # فشل سجل واحد لا يوقف القياس
            row["error"] = str(error)[:200]
            row["score"] = {"has_ground_truth": bool(expected), "lots_correct": False, "lots_partial": False,
                            "lots_wrong": 0, "asked_clarification": False, "product_found": False, "error": True}
        row["verdict"] = pick_verdict(row["score"])
        rows.append(row)

    totals = summarize_rows(rows)
    usage = case.get("usage", {})
    try:
        cost = estimate_case_cost(case, model)
    except Exception:
        cost = {}
    if write_files:
        write_report(rows, totals, usage, cost, model)
        RAW_DIR.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        raw = {"model": model, "query": QUERY, "totals": totals, "usage": usage, "cost": cost,
               "rows": rows, "records": records}
        (RAW_DIR / f"fda-{stamp}.json").write_text(json.dumps(raw, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"rows": rows, "totals": totals, "usage": usage, "cost": cost}


def main() -> None:
    parser = argparse.ArgumentParser(description="Run parse_notice on real FDA recall notices.")
    parser.add_argument("--count", type=int, default=20)
    args = parser.parse_args()
    result = run_benchmark(args.count)
    print(json.dumps(result["totals"], indent=1))
    print("cost:", result["cost"])


if __name__ == "__main__":
    main()
