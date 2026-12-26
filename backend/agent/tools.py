"""أدوات العضو 1: parse_notice (حقيقي) و propose_plan و validate_plan (حقيقية)."""
from datetime import date

from backend.agent.inventory_source import get_inventory_rows
from backend.agent.notice_parser import parse_notice as _parse_notice
from backend.agent.openfda_recalls import search_fda_recalls  # noqa: F401  (يُعاد تصديره للسجل)
from backend.agent.plan_builder import build_plan
from backend.agent.plan_validator import validate_plan_lines
from backend.agent.rxnorm_lookup import lookup_drug_identity  # noqa: F401
from backend.agent.url_safety import check_notice_links  # noqa: F401


def parse_notice(case_id: str, raw_text: str, client=None, clarifications: list = None) -> dict:
    """يستخرج حقول البلاغ بـ Claude ويتحقق من الاقتباسات (المنطق في notice_parser.py).

    client اختياري: نمرر عميلاً وهمياً في الاختبارات.
    """
    return _parse_notice(case_id, raw_text, client=client, clarifications=clarifications)


def propose_plan(case_id: str, constraints: list, notice: dict = None, suspended: list = None,
                 today: date = None) -> dict:
    """يبني خطة نقل للمستحضر نفسه بـ FEFO ويحترم constraints (المنطق في plan_builder.py).

    يعيد {"lines": [...], "uncovered": [{"site", "missing_qty"}]}: المواقع التي تبقى
    ناقصة بعد الخطة. notice وsuspended وtoday يفرضها الكود (ليست من Claude).
    """
    if notice is None:
        raise ValueError("propose_plan needs the parsed notice (run parse_notice first)")
    return build_plan(get_inventory_rows(), notice, constraints, today or date.today(), suspended)


def validate_plan(plan: list, notice: dict = None, constraints: list = None,
                  suspended: list = None, today: date = None) -> list:
    """يفحص كل سطر بالكود على المخزون الحالي (المنطق في plan_validator.py).

    يعيد [{"line_id", "valid", "invalid_reason"}] بترتيب الخطة. notice وconstraints
    وsuspended وtoday يفرضها الكود (ليست من Claude).
    """
    if notice is None:
        raise ValueError("validate_plan needs the parsed notice (run parse_notice first)")
    return validate_plan_lines(plan, get_inventory_rows(), notice, constraints or [],
                               today or date.today(), suspended)
