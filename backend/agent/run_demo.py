"""تشغيل قضية كاملة من الطرفية، والإنسان يوافق بنفسه عند كل نقطة موافقة.

مثال:
    python -m backend.agent.run_demo                      (بلاغ case1، live)
    python -m backend.agent.run_demo --offline            (وضع العرض المسجل، بلا إنترنت)
    python -m backend.agent.run_demo --notice path.txt    (بلاغ جديد)
    python -m backend.agent.run_demo --yes                (يوافق تلقائياً: للاختبار فقط)
"""
import argparse
import os
import sys

DEFAULT_NOTICE = os.path.join("backend", "agent", "notices", "case1_clear.txt")
RECORDED_AS_OF = "2026-12-05"  # التاريخ الذي سُجل عليه العرض المسجل


def read_notice(path: str) -> str:
    """يقرأ نص البلاغ من ملف UTF-8."""
    with open(path, encoding="utf-8") as file:
        return file.read()


def ask_human(question: str, auto_yes: bool) -> bool:
    """نقطة الموافقة البشرية: يسأل في الطرفية (y/n)."""
    if auto_yes:
        print(f"{question} [auto yes]")
        return True
    return input(f"{question} [y/n] ").strip().lower() in ("y", "yes", "نعم")


def show_state(case: dict) -> None:
    """يطبع الحالة وآخر ملخص كتبه الوكيل."""
    print(f"\n=== state: {case['state']}  (mode: {case.get('demo_mode')}) ===")
    if case.get("error"):
        print("error:", case["error"])
    summaries = case.get("summaries") or {}
    if case["state"] == "closed":  # ملخص الإغلاق من الكود، لا ملخص مرحلة سابقة
        print(f"case closed by the code (reason: {case.get('close_reason')})")
    elif summaries:
        stage, text = list(summaries.items())[-1]
        print(f"agent summary (written at {stage}):", text)
    for alert in case.get("alerts") or []:  # الحقيقة من الكود، لا من كلام النموذج
        print(f"  alert to {alert.get('site')}: {alert.get('status')}"
              + (" (no SMTP configured: saved in the outbox, not emailed)"
                 if alert.get("status") == "queued" else ""))
    if case.get("received_sites"):
        print("  receipts confirmed by the human:", ", ".join(case["received_sites"]))


def show_matches(case: dict, auto_yes: bool = False) -> list:
    """يعرض أسطر المطابقة وأسبابها، ويعيد row_ref للمطابقة وما أكده الإنسان من صفوف المراجعة.

    صف المراجعة قرار إنسان: --yes لا يؤكده، ولا يُسقط بصمت."""
    reasons = (case.get("explanations") or {}).get("matching", {}).get("lines", {})
    for line in case["lines"]:
        print(f"  [{line['decision']}] {line['site']} lot {line['lot']} qty {line['qty']}"
              f" - {reasons.get(line.get('row_ref'), '')}")
    chosen = [line["row_ref"] for line in case["lines"] if line["decision"] == "matched"]
    for line in case["lines"]:
        if line["decision"] != "review":
            continue
        if auto_yes:
            print(f"  not confirmed, needs a person: {line['site']} lot {line['lot']} (use the web page or run without --yes)")
        elif ask_human(f"Is {line['site']} lot {line['lot']} part of this recall?", auto_yes):
            chosen.append(line["row_ref"])
    return chosen


def show_plan(case: dict) -> None:
    """يعرض أسطر الخطة وسبب كل سطر والمواقع الناقصة."""
    plan_text = (case.get("explanations") or {}).get("plan", {})
    for line in case["plan"]:
        print(f"  {line['line_id']}: {line['from']} -> {line['to']} lot {line['lot']} qty {line['qty']}")
        print(f"     why: {plan_text.get('lines', {}).get(line['line_id'], '')}")
    for text in plan_text.get("uncovered", []):
        print("  uncovered:", text)


def run_case(raw_text: str, offline: bool, auto_yes: bool) -> dict:
    """يشغل القضية حتى الإغلاق أو التوقف، مع موافقتين بشريتين."""
    from backend.agent import agent
    case = agent.new_case(raw_text, as_of=RECORDED_AS_OF if offline else None)
    agent.run_until_wait(case)
    show_state(case)
    if case["state"] == "awaiting_confirmation":
        matched = show_matches(case, auto_yes)
        if not matched and any(line["decision"] == "review" for line in case["lines"]):
            print("Stopped at approval 1: every candidate row needs a person's decision.")
            return case
        if not ask_human("Approval 1: suspend these lines?", auto_yes):
            print("Stopped by the human at approval 1.")
            return case
        agent.confirm_lines(case, matched)
        agent.run_until_wait(case)
        show_state(case)
    if case["state"] == "awaiting_plan_approval":
        show_plan(case)
        if not ask_human("Approval 2: approve this transfer plan?", auto_yes):
            print("Stopped by the human at approval 2.")
            return case
        agent.approve_plan(case)
        agent.run_until_wait(case)
        show_state(case)
    if case["state"] == "awaiting_receipt":
        for site in sorted({line["to"] for line in case["plan"]}):
            if ask_human(f"Did {site} receive its transfer?", auto_yes):
                agent.confirm_receipt(case, site)
        show_state(case)
    return case


def main() -> None:
    """نقطة الدخول من سطر الأوامر."""
    parser = argparse.ArgumentParser(description="Run one RecallCraft case end to end.")
    parser.add_argument("--notice", default=DEFAULT_NOTICE, help="path to a notice text file")
    parser.add_argument("--offline", action="store_true", help="replay recorded responses (case1 only)")
    parser.add_argument("--yes", action="store_true", help="auto-approve (testing only)")
    parser.add_argument("--export", choices=["pdf", "xml"], help="export the case at the end")
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if args.offline:
        os.environ["RECALLCRAFT_OFFLINE"] = "1"
    from dotenv import load_dotenv
    load_dotenv()
    case = run_case(read_notice(args.notice), args.offline, args.yes)
    print(f"\nFinal state: {case['state']}  close_reason: {case.get('close_reason')}")
    if args.export:
        from backend.agent.agent import export_case
        print("Exported to:", export_case(case, args.export))


if __name__ == "__main__":
    main()
