"""تجربة حية: تشغّل الوكيل الحقيقي (يستدعي Claude API ويكلّف مالاً) على case1_clear.txt.

التشغيل من جذر المشروع:
python -m backend.agent.try_agent  (بعد تفعيل .venv)
"""
import os
import sys

from dotenv import load_dotenv

from backend.agent.agent import new_case, run_until_wait
from backend.data.tools import get_events

NOTICE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "notices", "case1_clear.txt")


def main() -> None:
    """يشغل القضية حتى أول انتظار ويطبع الحالة والأدوات المستدعاة والخطأ."""
    load_dotenv()
    if not os.getenv("ANTHROPIC_API_KEY"):
        sys.exit("ANTHROPIC_API_KEY is missing. Copy .env.example to .env and fill it in.")

    with open(NOTICE_PATH, encoding="utf-8") as notice_file:
        case = new_case(notice_file.read())
    run_until_wait(case)

    print(f"case: {case['case_id']}")
    print(f"state: {case['state']}")
    print("tool calls:")
    for event in get_events(case["case_id"]):
        if event["action"] == "tool_call":
            print(f"  {event['details']}")
    print(f"error: {case['error']}")


if __name__ == "__main__":
    main()
