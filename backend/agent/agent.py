"""واجهة الوكيل العامة: تعيد تصدير الدوال الرئيسية من وحدات كل منها بمسؤولية واحدة."""
from backend.agent.agent_loop import run_step, run_until_wait
from backend.agent.case_export import export_case
from backend.agent.case_lifecycle import new_case
from backend.agent.human_actions import (approve_plan, clarify, confirm_lines, confirm_receipt,
                                         reject_line)
from backend.agent.phone_approvals import check_phone_approval
from backend.agent.state_rules import TRANSITIONS
from backend.agent.tool_registry import TOOL_FUNCTIONS, TOOL_SCHEMAS, call_tool

# اسم قديم يستخدمه test_contracts وغيره
TOOLS = TOOL_SCHEMAS

__all__ = ["TRANSITIONS", "TOOLS", "TOOL_FUNCTIONS", "call_tool", "new_case", "run_step",
           "run_until_wait", "clarify", "confirm_lines", "approve_plan", "reject_line",
           "confirm_receipt", "check_phone_approval", "export_case"]
