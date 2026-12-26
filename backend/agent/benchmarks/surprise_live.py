"""حزمة البلاغات المفاجئة على Claude الحقيقي: مرحلة قراءة البلاغ والمطابقة فقط. تشغيل مدفوع.

يتوقف كل بلاغ عند أول انتظار بشري (توضيح أو تأكيد الصفوف)، فلا خطة ولا تنبيه ولا إيميل.
يتوقف قبل بدء بلاغ جديد إن بلغ المصروف --max-usd. القضايا تُحفظ في مجلد منفصل عن قضايا الموقع.

    .venv/Scripts/python -m backend.agent.benchmarks.surprise_live --live --max-usd 1
    .venv/Scripts/python -m backend.agent.benchmarks.surprise_live --live --max-usd 1 --model claude-sonnet-5-6
"""
import argparse
import json
import os
import sys
from pathlib import Path

from backend.agent.benchmarks.surprise_pack import PACK_DIR, PROJECT_ROOT
from backend.agent.cost_tracker import PRICES_PER_MILLION
from backend.agent.notice_checks import find_forms, find_strengths
from backend.agent.notice_parser import normalize_lot

RUN_DIR = PROJECT_ROOT / "runtime" / "surprise_live"
DOC_DIR = PROJECT_ROOT / "docs"
STOPPED, CONTINUED = "needs_clarification", "awaiting_confirmation"


def _same(kind: str, got, want, aliases=()) -> bool:
    """مقارنة بالمعنى: 500 ملغ = 500 mg، وأقراص = tablets. الاسم بأول كلمة أو باسم بديل من المفتاح."""
    got, want = str(got or ""), str(want or "")
    if kind == "strength":
        return bool(find_strengths(want)) and set(find_strengths(got)) == set(find_strengths(want))
    if kind == "form":
        return bool(find_forms(want)) and set(find_forms(got)) == set(find_forms(want))
    return any(name.lower() in got.lower() for name in [*want.split()[:1], *aliases])


def grade(case: dict, expected: dict) -> dict:
    """يقارن قضية منتهية القراءة بمفتاح الإجابة. الحقل بلا قيمة في المفتاح لا يُحسب."""
    notice, correct = case.get("notice") or {}, expected["correct_parse"]
    checks = notice.get("checks") or {}
    want_lots = {normalize_lot(lot) for lot in correct.get("lots") or []}
    got_lots = set(notice.get("lots_normalized") or [])
    fields = {kind: _same(kind, notice.get(kind), correct[kind], expected.get("product_aliases") or ())
              for kind in ("product", "strength", "form") if correct.get(kind)}
    if not expected["expect_stop"]:  # بلاغ ملتبس: أي دفعات اختار قبل التوضيح ليس صواباً أو خطأ
        fields["lots"] = got_lots == want_lots
    found = {item["code"] for item in checks.get("dangers") or []}
    want_state = STOPPED if expected["expect_stop"] else CONTINUED
    return {"file": expected["file"], "state": case["state"], "expected_state": want_state,
            "decision_correct": case["state"] == want_state and not case.get("error"),
            "wrong_fields": sorted(kind for kind, ok in fields.items() if not ok), "fields": len(fields),
            "missed_dangers": sorted(set(expected["expect_dangers"]) - found),
            "stop_codes": sorted(item["code"] for item in checks.get("blocking") or []) + list(notice.get("missing") or []),
            "error": case.get("error")}


def run_live(pack_dir: Path, max_usd: float, client=None) -> dict:
    """يشغّل البلاغات بالترتيب حتى السقف. client وهمي في الاختبارات."""
    from backend.agent.agent_loop import run_step
    from backend.agent.case_lifecycle import new_case
    from backend.agent.cost_tracker import case_usd
    results, spent, skipped = [], 0.0, []
    for expected in json.loads((pack_dir / "expected.json").read_text(encoding="utf-8")):
        if spent >= max_usd:
            skipped.append(expected["file"])
            continue
        case = new_case((pack_dir / expected["file"]).read_text(encoding="utf-8"))
        run_step(case, client)
        usd = case_usd(case)
        spent += usd
        results.append({**grade(case, expected), "case_id": case["case_id"], "usd": round(usd, 4)})
        print(json.dumps(results[-1], ensure_ascii=False), flush=True)
    return {"results": results, "spent": round(spent, 4), "skipped": skipped}


def write_doc(run: dict, model: str, path: Path = None) -> None:
    path = path or DOC_DIR / f"surprise_live_{model}.md"  # ملف لكل نموذج، فلا تمسح مقارنةٌ أختها
    results = run["results"]
    cell = lambda items: ", ".join(items) or "-"
    rows = "\n".join(f"| {r['file']} | {r['expected_state']} | {'✅' if r['decision_correct'] else '❌'} {r['state']} | "
                     f"{cell(r['stop_codes'])} | {cell(r['wrong_fields'])} | {cell(r['missed_dangers'])} | {r['usd']} |" for r in results)
    fields = sum(r["fields"] for r in results)
    path.write_text(f"""# حزمة البلاغات المفاجئة على Claude الحقيقي

قراءة حية كاملة للبلاغ بالنموذج `{model}` حتى أول انتظار بشري. بلاغات اصطناعية، تشغيل واحد لكل بلاغ، فالنتيجة قد تختلف بين تشغيل وآخر.

- قرار التوقف أو المتابعة الصحيح: {sum(r['decision_correct'] for r in results)} من {len(results)}
- الحقول المستخرجة الصحيحة: {fields - sum(len(r['wrong_fields']) for r in results)} من {fields}
- لم تُشغَّل بسبب سقف الرصيد: {cell(run['skipped'])}
- التكلفة المقاسة: USD {run['spent']}

| البلاغ | المتوقع | ما حدث | سبب التوقف | حقول خاطئة | خطر فاته | USD |
|---|---|---|---|---|---|---|
{rows}
""", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Paid live run of the surprise pack.")
    parser.add_argument("--live", action="store_true", help="required: this run costs real credit")
    parser.add_argument("--max-usd", type=float, default=1.0)
    parser.add_argument("--model", choices=sorted(PRICES_PER_MILLION), help="default: RECALLCRAFT_MODEL or the project default")
    args = parser.parse_args()
    if not args.live:
        sys.exit("This run costs real Claude credit. Add --live to confirm.")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    from dotenv import load_dotenv
    load_dotenv()
    os.environ["RECALLCRAFT_CASES_DIR"] = str(RUN_DIR)
    if args.model:
        os.environ["RECALLCRAFT_MODEL"] = args.model
    from backend.agent.notice_parser import get_model
    run = run_live(PACK_DIR, args.max_usd)
    write_doc(run, get_model())
    print(f"spent USD {run['spent']}, skipped {len(run['skipped'])}")


if __name__ == "__main__":
    main()
