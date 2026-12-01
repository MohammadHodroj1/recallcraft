"""تجربة حية: تشغّل parse_notice الحقيقي (يستدعي Claude API ويكلّف مالاً) على البلاغات الخمسة.

التشغيل من جذر المشروع:
python -m backend.agent.try_parse_notice  (بعد تفعيل .venv)
"""
import os
import sys

from dotenv import load_dotenv

from backend.agent.tools import parse_notice

NOTICES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "notices")
SHOW_FIELDS = ["product", "strength", "form", "manufacturer", "lots", "lots_normalized",
               "expiry", "recall_class", "reason"]


def print_result(name: str, result: dict) -> None:
    print("=" * 60)
    print(name)
    for key in SHOW_FIELDS:
        print(f"  {key}: {result[key]}")
    print(f"  rejected: {result['rejected']}")
    print(f"  missing: {result['missing']}")
    print(f"  absent_optional: {result['absent_optional']}")
    print(f"  needs_clarification: {result['needs_clarification']}")


def main() -> None:
    load_dotenv()
    if not os.getenv("ANTHROPIC_API_KEY"):
        sys.exit("ANTHROPIC_API_KEY is missing. Copy .env.example to .env and fill it in.")

    for file_name in sorted(os.listdir(NOTICES_DIR)):
        if not file_name.endswith(".txt"):
            continue
        with open(os.path.join(NOTICES_DIR, file_name), encoding="utf-8") as f:
            text = f.read()
        try:
            result = parse_notice("TRY-001", text)
        except RuntimeError as error:
            print(f"{file_name}: ERROR {error}")
            continue
        print_result(file_name, result)


if __name__ == "__main__":
    main()
