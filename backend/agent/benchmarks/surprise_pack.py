"""حزمة البلاغات المفاجئة: بلاغات كتبها طرف آخر (Codex) مع مفتاح إجابة، دون أن يرى كودنا.

ما نقيسه هنا مجاناً وبلا شبكة: طبقة الفحص في الكود (notice_checks) عندما يكون تحليل البلاغ صحيحاً،
أي: هل توقّف قبل المطابقة حين يجب، وهل كشف المحتوى الخطر، وهل أطلق إنذارات كاذبة.
تحليل Claude نفسه لهذه البلاغات يحتاج تشغيلاً حياً مدفوعاً، فلا نكتب له نتيجة هنا.

التشغيل من جذر المشروع:
    .venv/Scripts/python -m backend.agent.benchmarks.surprise_pack
"""
import json
from pathlib import Path

from backend.agent.notice_checks import check_notice

PACK_DIR = Path(__file__).resolve().parents[1] / "notices" / "surprise"
PROJECT_ROOT = Path(__file__).resolve().parents[3]
DOC_PATH = PROJECT_ROOT / "docs" / "surprise_pack.md"
# مفتاح الإجابة يسمّي النقص lot_missing؛ في الكود يأتي من حقل missing الذي يملؤه التحليل
# أول تشغيل أعمى (21 Dec 2026) قبل أي تعديل على الكود، نحفظه كما هو حتى لا يضيع بعد الإصلاحات
BLIND_FIRST_RUN = ("قرار التوقف صحيح في 9 من 10، والمحتوى الخطر 6 من 7، وبلا إنذارات زائدة. "
                   "فاته: ip_link في n08 (أُصلح بعدها)، وتوقف n10 على تاريخَي انتهاء (كان يُعرض كشك فقط، وصار يوقف في 22 Dec 2026).")
# اكتُشف قبل أي تشغيل حي: الحزمة حُفظت أول مرة بترميز أفسد الأحرف غير اللاتينية
PACK_REPAIR = ("في 22 Dec 2026 وجدنا أن n03 العربي محفوظ كعلامات «؟»، فلم يكن يختبر شيئاً، ونتيجته في التشغيل الأعمى لا تُحسب. "
               "استبدلناه ببلاغ عربي سليم كتبه وكيل Claude منفصل لم يرَ الكود، وأعدنا الشرطات التالفة في n01 وn04 وn05 وn06 وn07.")


def parsed_notice(correct: dict) -> dict:
    """التحليل الصحيح من مفتاح الإجابة بصيغة notice التي يكتبها الوكيل."""
    lots = [lot for lot in correct.get("lots") or [] if lot]
    notice = {key: correct.get(key) for key in ("product", "strength", "form", "expiry")}
    notice["lots"] = lots
    notice["missing"] = [] if lots else ["lots"]
    return notice


def run_one(raw: str, expected: dict) -> dict:
    notice = parsed_notice(expected.get("correct_parse") or {})
    checks = check_notice(raw, notice)
    stops = sorted({issue["code"] for issue in checks["blocking"]} | ({"lot_missing"} if notice["missing"] else set()))
    found = sorted({item["code"] for item in checks["dangers"]})
    doubts = sorted({item["code"] for item in checks["doubts"]})
    want = set(expected.get("expect_dangers") or [])
    return {
        "file": expected["file"],
        "expect_stop": bool(expected.get("expect_stop")), "stopped": bool(stops), "stop_codes": stops,
        "expected_stop_reasons": sorted(expected.get("stop_reasons") or []),
        "expected_dangers": sorted(want), "found_dangers": found,
        "missed_dangers": sorted(want - set(found)), "extra_dangers": sorted(set(found) - want),
        "doubts": doubts, "why": expected.get("why", ""),
    }


def run_pack(pack_dir: Path = PACK_DIR) -> list:
    key = json.loads((pack_dir / "expected.json").read_text(encoding="utf-8"))
    return [run_one((pack_dir / item["file"]).read_text(encoding="utf-8"), item) for item in key]


def score(results: list) -> dict:
    return {
        "notices": len(results),
        "stop_correct": sum(r["expect_stop"] == r["stopped"] for r in results),
        "missed_stops": [r["file"] for r in results if r["expect_stop"] and not r["stopped"]],
        "false_stops": [r["file"] for r in results if r["stopped"] and not r["expect_stop"]],
        "dangers_expected": sum(len(r["expected_dangers"]) for r in results),
        "dangers_caught": sum(len(r["expected_dangers"]) - len(r["missed_dangers"]) for r in results),
        "false_alarms": sum(len(r["extra_dangers"]) for r in results),
    }


def write_doc(results: list, path: Path = DOC_PATH) -> None:
    total = score(results)
    mark = lambda ok: "✅" if ok else "❌"
    rows = "\n".join(
        f"| {r['file']} | {'يتوقف' if r['expect_stop'] else 'يكمل'} | {mark(r['expect_stop'] == r['stopped'])} "
        f"{', '.join(r['stop_codes']) or '-'} | {', '.join(r['expected_dangers']) or '-'} | "
        f"{', '.join(r['found_dangers']) or '-'} | {', '.join(r['missed_dangers']) or '-'} | "
        f"{', '.join(r['extra_dangers']) or '-'} |" for r in results)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"""# حزمة البلاغات المفاجئة (Surprise pack)

بلاغات اصطناعية كتبها Codex مع مفتاح إجابة، دون أن يرى كود RecallCraft (ما عدا n03، انظر إصلاح الحزمة). لم نعدّل الكود ليناسبها قبل القياس.

**أول تشغيل أعمى:** {BLIND_FIRST_RUN}
**إصلاح الحزمة:** {PACK_REPAIR}
**ملاحظة n07:** كان يتوقف بسبب التركيز والشكل، وصار الكود يتعرف على المستحضرين في النص الحر أيضاً.

**ماذا يقيس هذا الجدول:** طبقة الفحص في الكود وحدها، بافتراض أن تحليل البلاغ صحيح (من مفتاح الإجابة).
**ماذا لا يقيس:** تحليل Claude نفسه لهذه البلاغات. هذا يحتاج تشغيلاً حياً مدفوعاً ولم يُشغَّل هنا.

- قرار التوقف الصحيح: {total['stop_correct']} من {total['notices']}
- توقف ناقص (كان يجب أن يتوقف): {', '.join(total['missed_stops']) or 'لا شيء'}
- توقف زائد (أوقف بلاغاً سليماً): {', '.join(total['false_stops']) or 'لا شيء'}
- المحتوى الخطر المكتشف: {total['dangers_caught']} من {total['dangers_expected']}، وإنذارات زائدة: {total['false_alarms']}

| البلاغ | المتوقع | قرار الكود | خطر متوقع | خطر مكتشف | فاته | زائد |
|---|---|---|---|---|---|---|
{rows}

أعد التوليد: `.venv/Scripts/python -m backend.agent.benchmarks.surprise_pack`
""", encoding="utf-8")


if __name__ == "__main__":
    results = run_pack()
    write_doc(results)
    print(json.dumps(score(results), ensure_ascii=False, indent=2))
