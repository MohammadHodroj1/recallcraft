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
    import os

    from backend.agent.cost_tracker import UsageCountingClient, estimate_case_cost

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


# ---------------------------------------------------------------------------
# تحليل سبب طلب التوضيح + ثبات المخرجات عبر عدة تشغيلات
# ---------------------------------------------------------------------------
ANALYSIS_MARKER = "## Why clarification is requested"
STABILITY_FIELDS = ["lots", "product", "strength", "form", "needs_clarification"]
NOTICES_DIR = PROJECT_ROOT / "backend" / "agent" / "notices"
OWN_NOTICES = ["case1_clear.txt", "case7_arabic_full.txt"]

# دليل نصي تقريبي (heuristic) على وجود الحقل في النص، لا حقيقة مرجعية
_STRENGTH_EVIDENCE_RE = re.compile(
    r"\d[\d.,/]*\s*(?:mg|mcg|µg|ug|g|kg|ml|l|%|iu|units?|meq|mmol|ملغ|مج|مغ|ملجم|مل)(?![A-Za-z])",
    re.IGNORECASE)
_FORM_WORDS = (
    "tablet", "capsule", "injection", "solution", "suspension", "syrup", "cream", "ointment", "gel", "lotion",
    "spray", "drops", "patch", "powder", "suppositor", "inhaler", "mouthwash", "rinse", "vial", "elixir",
    "kit", "wash", "paste", "toothpaste", "قرص", "أقراص", "كبسول", "حقن", "شراب", "محلول", "معلق", "كريم", "مرهم")


def text_evidence(field: str, notice_text: str) -> bool:
    """هل في النص ما يشبه الحقل؟ (تقريبي: نمط أرقام+وحدة للتركيز، وكلمات شكل دوائي للشكل)."""
    text = str(notice_text or "")
    if field == "strength":
        return bool(_STRENGTH_EVIDENCE_RE.search(text))
    if field == "form":
        lowered = text.lower()
        return any(word in lowered or word in text for word in _FORM_WORDS)
    if field == "lots":
        return bool(_LOT_LABEL_RE.search(text))
    return bool(text.strip())


def classify_missing(parsed: dict, notice_text: str) -> dict:
    """لكل حقل مطلوب ناقص: سبب واحد من
    rejected:<reason> (النموذج أعطاه فرفضه verify_quotes)، range_too_large،
    not_extracted (النص فيه دليل لكن النموذج أعاد null)، absent_in_text (لا دليل في النص)."""
    rejected = {}
    for item in parsed.get("rejected") or []:
        rejected.setdefault(item.get("field"), []).append(item.get("reason"))
    reasons = {}
    for field in parsed.get("missing") or []:
        if field in rejected:
            if rejected[field] == ["range_too_large"]:
                reasons[field] = "range_too_large"
            else:
                reasons[field] = "rejected:" + "/".join(str(r) for r in rejected[field])
        elif text_evidence(field, notice_text):
            reasons[field] = "not_extracted"
        else:
            reasons[field] = "absent_in_text"
    return reasons


def tabulate_missing(reason_rows: list) -> dict:
    """يعد الحقول الناقصة حسب الحقل والسبب. reason_rows = قائمة قواميس {حقل: سبب} لكل سجل."""
    by_field, by_reason, by_pair = {}, {}, {}
    for reasons in reason_rows:
        for field, reason in reasons.items():
            kind = reason.split(":")[0]
            by_field[field] = by_field.get(field, 0) + 1
            by_reason[kind] = by_reason.get(kind, 0) + 1
            by_pair[(field, kind)] = by_pair.get((field, kind), 0) + 1
    return {"records": len(reason_rows),
            "records_with_missing": sum(1 for reasons in reason_rows if reasons),
            "by_field": by_field, "by_reason": by_reason,
            "by_pair": {f"{field}|{kind}": n for (field, kind), n in sorted(by_pair.items())}}


def _comparable(parsed: dict, field: str):
    value = parsed.get(field)
    if field == "lots":
        return tuple(parsed.get("lots_normalized") or [normalize_lot(lot) for lot in (value or [])])
    if field == "needs_clarification":
        return bool(value)
    return " ".join(str(value).split()) if value else None


def compare_runs(runs: list) -> dict:
    """لسجل واحد: لكل حقل هل كل التشغيلات متطابقة؟ المقارنة على lots_normalized وبقية القيم نصاً."""
    return {field: len({_comparable(run, field) for run in runs}) == 1 for field in STABILITY_FIELDS}


def summarize_stability(per_record: dict) -> dict:
    """per_record = {اسم: {حقل: bool}}. يعيد نسبة كل حقل والنسبة الكلية (خلايا متطابقة / كل الخلايا)."""
    total = len(per_record)
    per_field = {field: sum(1 for flags in per_record.values() if flags[field]) for field in STABILITY_FIELDS}
    cells = sum(per_field.values())
    return {"records": total, "per_field": per_field,
            "fully_identical_records": sum(1 for flags in per_record.values() if all(flags.values())),
            "overall_pct": round(100 * cells / (total * len(STABILITY_FIELDS)), 1) if total else 0.0}


def latest_raw_path(directory: Path = RAW_DIR) -> Path:
    files = sorted(directory.glob("fda-*.json"))
    if not files:
        raise FileNotFoundError("no saved benchmark JSON in " + str(directory))
    return files[-1]


def render_analysis_markdown(clar: dict, stab: dict, details: dict) -> str:
    """نص قسمي Why clarification و Stability لـ docs/benchmark.md."""
    lines = [ANALYSIS_MARKER, "",
             f"Re-ran `parse_notice` once on the same {clar['records']} saved FDA records and read the `missing` "
             f"and `rejected` lists of each result. {clar['records_with_missing']} of {clar['records']} records "
             "had at least one missing required field.", "",
             "| required field | reason | count |", "|---|---|---|"]
    for key, n in clar["by_pair"].items():
        field, kind = key.split("|")
        lines.append(f"| {field} | {kind} | {n} |")
    lines += ["", "Reasons: `absent_in_text` = no strength/form-like pattern in the notice text (heuristic); "
              "`not_extracted` = the text has such a pattern but the model returned null; "
              "`rejected:*` = the model returned a value and `verify_quotes` rejected it.", ""]
    lines += details.get("clarification_notes", [])
    lines += ["", f"## Stability ({stab['repeat']} runs)", "",
              f"Same saved inputs, {stab['repeat']} independent `parse_notice` calls each "
              f"({stab['inputs']} inputs, {stab['calls']} calls in the stability set).", "",
              "| input | lots | product | strength | form | needs_clarification |", "|---|---|---|---|---|---|"]
    for name, flags in stab["per_input"].items():
        lines.append(f"| {_cell(_short(name, 34))} | " + " | ".join(
            "same" if flags[f] else "DIFFERENT" for f in STABILITY_FIELDS) + " |")
    summary = stab["summary"]
    lines += ["", f"- Cells identical across runs: {summary['overall_pct']}% "
              f"(inputs x {len(STABILITY_FIELDS)} fields); inputs identical in every field: "
              f"{summary['fully_identical_records']} of {summary['records']}.",
              "- Per field (inputs identical / total): " + ", ".join(
                  f"{f} {summary['per_field'][f]}/{summary['records']}" for f in STABILITY_FIELDS) + "."]
    lines += details.get("stability_notes", [])
    lines += ["", "### Limitations of this analysis", "",
              "- Whether a field is present in the text is a regex heuristic, not a ground truth; "
              "the counts above were checked by reading the notice text of each missing case.",
              "- One model, one day, US FDA text only; 5 runs show run-to-run variation, not accuracy.",
              f"- Cost of this analysis: {details.get('cost_note', 'n/a')}.", ""]
    return "\n".join(lines)


def _read_analysis_tail(path: Path) -> str:
    if not path.exists():
        return ""
    text = path.read_text(encoding="utf-8")
    index = text.find(ANALYSIS_MARKER)
    return text[index:] if index >= 0 else ""


def write_analysis_sections(markdown: str, path: Path = DOCS_PATH) -> None:
    """يستبدل (أو يضيف) أقسام التحليل في نهاية الملف دون المساس بما قبلها."""
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    index = text.find(ANALYSIS_MARKER)
    head = text[:index] if index >= 0 else text.rstrip("\n") + "\n\n"
    path.write_text(head + markdown, encoding="utf-8")


def run_stability(inputs: dict, repeat: int, client, first_runs: dict = None) -> dict:
    """يشغل parse_notice repeat مرة لكل مدخل {اسم: نص}. first_runs اختياري: {اسم: parsed} يُعد التشغيل الأول."""
    all_runs, calls = {}, 0
    for name, text in inputs.items():
        runs = [first_runs[name]] if first_runs and name in first_runs else []
        while len(runs) < repeat:
            runs.append(parse_notice(name, text, client=client))
            calls += 1
        all_runs[name] = runs
    per_input = {name: compare_runs(runs) for name, runs in all_runs.items()}
    return {"repeat": repeat, "inputs": len(inputs), "calls": calls, "per_input": per_input,
            "summary": summarize_stability(per_input), "runs": all_runs}


def run_analysis(repeat: int = 5, sample_step: int = 2, raw_path: Path = None, client=None, write_files: bool = True) -> dict:
    """يعيد استخدام سجلات آخر JSON محفوظ (بلا جلب جديد): تحليل التوضيح على كل السجلات، ثم الثبات."""
    import os

    from backend.agent.cost_tracker import UsageCountingClient, estimate_case_cost

    raw = json.loads((raw_path or latest_raw_path()).read_text(encoding="utf-8"))
    records = raw["records"]
    if client is None:
        from backend.agent.notice_parser import _get_client
        client = _get_client()
    case = {}
    counting = UsageCountingClient(client, case, "benchmark")
    model = os.getenv("RECALLCRAFT_MODEL", DEFAULT_MODEL)

    texts, parsed_first, reason_rows, per_record = {}, {}, [], []
    for index, record in enumerate(records):
        name = f"{index}:{record.get('recall_number') or '(no number)'}"
        text = build_notice_text(record)
        texts[name] = text
        parsed = parse_notice(name, text, client=counting)
        parsed_first[name] = parsed
        reasons = classify_missing(parsed, text)
        reason_rows.append(reasons)
        per_record.append({"name": name, "product": _short(record.get("product_description"), 70),
                           "missing": parsed.get("missing"), "reasons": reasons,
                           "rejected": parsed.get("rejected"), "strength": parsed.get("strength"),
                           "form": parsed.get("form")})
    clar = tabulate_missing(reason_rows)

    names = list(texts)[::sample_step]
    inputs = {name: texts[name] for name in names}
    for filename in OWN_NOTICES:
        inputs[filename] = (NOTICES_DIR / filename).read_text(encoding="utf-8")
    stability = run_stability(inputs, repeat, counting, first_runs={n: parsed_first[n] for n in names})

    usage = case.get("usage", {})
    try:
        cost = estimate_case_cost(case, model)
    except Exception:
        cost = {}
    result = {"clarification": clar, "per_record": per_record, "stability": stability, "usage": usage, "cost": cost}
    if write_files:
        RAW_DIR.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        (RAW_DIR / f"analysis-{stamp}.json").write_text(json.dumps(result, ensure_ascii=False, indent=1, default=list), encoding="utf-8")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Run parse_notice on real FDA recall notices.")
    parser.add_argument("--count", type=int, default=20)
    parser.add_argument("--repeat", type=int, default=0,
                        help="N>0: no new fetch; re-run parse_notice N times on the latest saved records "
                             "(clarification analysis + stability) and save runtime/benchmark/analysis-*.json")
    args = parser.parse_args()
    if args.repeat > 0:
        result = run_analysis(args.repeat)
        print(json.dumps({"clarification": result["clarification"], "stability": result["stability"]["summary"],
                          "calls": result["usage"].get("calls"), "cost": result["cost"]},
                         indent=1, ensure_ascii=False, default=list))
        return
    result = run_benchmark(args.count)
    print(json.dumps(result["totals"], indent=1))
    print("cost:", result["cost"])

if __name__ == "__main__":
    main()
