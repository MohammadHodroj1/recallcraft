"""حلقة Claude داخل حالات العمل: Claude يختار الأدوات والكود يحرس ويسجل وينقل."""
import json

from backend.agent import case_store
from backend.agent.alert_guard import build_alert_arguments
from backend.agent.alert_sender import add_branch_link, build_alert_facts, find_foreign_numbers
from backend.agent.case_lifecycle import (
    apply_transition,
    fingerprint_rows,
    log_case_event,
    read_inventory_hash,
    return_to_matching_if_rows_moved,
    stop_with_error,
)
from backend.agent.cost_tracker import UsageCountingClient, check_budget, record_usage
from backend.agent.explanations import build_explanations
from backend.agent.inventory_source import get_inventory_rows
from backend.agent.notice_checks import apply_checks
from backend.agent.notice_parser import get_model, _get_client
from backend.agent.phone_approvals import request_phone_approval
from backend.agent.prompts import build_system_prompt, build_user_message
from backend.agent.shortfall import send_compensation_alerts
from backend.agent.state_rules import (
    WORKING_STATES,
    check_tool_allowed,
    check_transition_allowed,
)
from backend.agent.tool_registry import (
    FORCED_ARGUMENT_NAMES,
    build_forced_arguments,
    call_tool,
    filter_agent_arguments,
    get_tool_schemas_for_state,
    read_case_date,
)
from backend.agent.verify_numbers import find_invented_numbers

FINISH_REMINDER = ("You ended your turn without a tool call. If the goal of this state is done, call finish_step now. "
                   "Otherwise call the next tool you need.")
MAX_TOKENS = 8000  # سقف لا هدف: التفكير يُحسب منه


def verify_inventory_unchanged(case: dict) -> bool:
    """يقارن بصمة المخزون الحالية ببصمة موافقة الخطة (الكود وحده، بلا Claude)."""
    return read_inventory_hash(case) == case["approved_hash"]


def may_have_left(alert: dict) -> bool:
    """هل يمكن أن يكون التنبيه وصل؟ «انتظار» مع سبب فشل معروف (لا SMTP مثلاً) لم يخرج من النظام."""
    return alert.get("status") == "sent" or alert.get("error") in (None, "unconfirmed")


def return_to_planning_if_inventory_changed(case: dict) -> bool:
    """إن تغير المخزون بعد الموافقة نبطلها ونعود للتخطيط. يعيد True إذا عدنا."""
    if any(may_have_left(alert) for alert in case["alerts"]) or verify_inventory_unchanged(case):
        return False  # خرج تنبيه: خطة جديدة تطلب الكمية نفسها مرتين. نكمل المعتمدة، والفرع يبلّغ إن وصله نقص
    case["approved_hash"] = None
    apply_transition(case, "planning", "agent", "inventory changed since approval, approval cleared")
    return True


def mark_last_tool_cacheable(tools: list) -> list:
    """نسخة من الأدوات بعلامة cache_control على آخر مخطط (لا نعدل الأصل أبداً)."""
    if not tools:
        return tools
    return tools[:-1] + [{**tools[-1], "cache_control": {"type": "ephemeral"}}]


def ask_claude(client, case: dict, messages: list):
    """يرسل المحادثة لـ Claude مع الأدوات المسموحة فقط. أي فشل يصبح RuntimeError."""
    check_budget(case, list_other_cases())  # قبل أي تكلفة: سقف القضية واليوم
    state = case["state"]
    system = [{"type": "text", "text": build_system_prompt(state), "cache_control": {"type": "ephemeral"}}]
    try:
        response = client.messages.create(
            model=get_model(), max_tokens=MAX_TOKENS,
            system=system, tools=mark_last_tool_cacheable(get_tool_schemas_for_state(state, case)),
            messages=messages)
    except Exception as error:
        raise RuntimeError(f"Claude API call failed: {error}") from error
    record_usage(case, response, "agent_loop")
    if response.stop_reason in ("max_tokens", "refusal"):
        raise RuntimeError(f"Claude stopped early: {response.stop_reason}")
    return response


def list_other_cases() -> list:
    """القضايا المحفوظة لكشف التكرار. أي فشل في القراءة لا يوقف التحليل."""
    try:
        from backend.agent.case_store import list_cases
        return list_cases()
    except Exception:
        return []


def store_tool_result(case: dict, tool_name: str, arguments: dict, result, checked_hash: str = None) -> None:
    """يخزن نتيجة الأداة في الحقل المناسب من القضية. checked_hash: بصمة المخزون قبل فحص الخطة."""
    if tool_name == "parse_notice":
        apply_checks(case, result, list_other_cases())  # الشك والتناقض والخطر: النتيجة نفسها تصل لـ Claude
        case["notice"], case["lines"] = result, []
        case["drug_identity"], case["fda_check"], case["link_check"] = None, None, None  # البلاغ تغير فالنتائج الخارجية قديمة
    elif tool_name == "check_notice_links":
        case["link_check"] = result
    elif tool_name == "lookup_drug_identity":
        case["drug_identity"] = result
    elif tool_name == "search_fda_recalls":
        case["fda_check"] = result
    elif tool_name == "find_matches":
        # بصمة ما رآه المسؤول بالضبط: تُفحص عند الموافقتين وقبل التخطيط
        case["lines"], case["rows_fingerprint"] = result, fingerprint_rows(result)
    elif tool_name == "compute_impact":
        case["impact"] = result
    elif tool_name == "propose_plan":
        case["plan"], case["uncovered"], case["validation"] = result["lines"], result["uncovered"], []
        case["plan_sources"] = result.get("sources", [])  # للشاشة: لماذا الكمية بهذا الحجم
        case["plan_revision"] = case.get("plan_revision", 0) + 1  # الموافقة تربط برقم النسخة
        case["validated_hash"] = None  # خطة جديدة تحتاج فحصاً جديداً
        case["plan_review"] = None  # ومراجعة جديدة
        if result["uncovered"]:
            log_case_event(case, "agent", "plan_uncovered", json.dumps(result["uncovered"], ensure_ascii=False))
    elif tool_name == "validate_plan":
        if read_inventory_hash(case) != checked_hash:
            raise RuntimeError("the inventory changed during the check, call propose_plan and validate_plan again")
        case["validation"], case["validated_hash"] = result, checked_hash
    elif tool_name == "review_plan":
        case["plan_review"] = result
    elif tool_name == "inventory_snapshot_hash":
        case["snapshot_hash"] = result["hash"]
    elif tool_name == "send_alert":
        pending = next(item for item in case["alerts"] if item["site"] == arguments["site"])
        pending.pop("error", None)
        pending.update({**arguments, **result})  # arguments فيها site و to
        case_store.save_case(case)  # انقطاع بعد الإرسال لا يعيد إيميلاً خرج


def reject_disallowed_tool(case: dict, reason: str) -> tuple:
    """يرفض أداة غير مسموحة دون تنفيذها، ويسجل الرفض. يعيد (نص, is_error)."""
    log_case_event(case, "agent", "tool_rejected", reason)
    return reason, True


def build_tool_arguments(case: dict, request, client) -> dict:
    """وسائط الأداة: ما في مخططها الموجه لـ Claude فقط، ثم ما يفرضه الكود فوقها."""
    agent_arguments = filter_agent_arguments(case, request.name, request.input)
    if request.name == "send_alert":
        agent_arguments = build_alert_arguments(case, agent_arguments)
        foreign = find_foreign_numbers(case, agent_arguments["site"],
                                       f"{agent_arguments['subject']}\n{agent_arguments['body']}")
        if foreign:
            raise ValueError(f"these numbers do not belong to {agent_arguments['site']} in the approved plan: {foreign}. "
                             "Rewrite the alert without them; the code appends the approved quantities itself")
        agent_arguments["body"] = f"{agent_arguments['body']}\n\n{build_alert_facts(case, agent_arguments['site'])}"
    return {**agent_arguments, **build_forced_arguments(case, request.name, client)}


def execute_tool_request(case: dict, request, client, tools_called: set) -> tuple:
    """ينفذ أداة مسموحة بوسائط يفرضها الكود. الاستثناء يصبح خطأ للنموذج لا انهياراً."""
    try:
        arguments = build_tool_arguments(case, request, client)
        if request.name in ("parse_notice", "review_plan"):  # أدوات تنادي Claude بنفسها: نعد استهلاكها
            arguments["client"] = UsageCountingClient(arguments["client"], case, request.name)
        call_arguments = {name: value for name, value in arguments.items() if name != "site"}
        if request.name == "send_alert":
            call_arguments["body"] = add_branch_link(case, arguments)
            # نسجل المحاولة قبل الإرسال: انقطاع بعد خروج الإيميل يظهر «غير مؤكد» ولا يرسله مرتين
            pending = {**arguments, "status": "queued", "error": "unconfirmed"}
            case["alerts"].append(pending)
            case_store.save_case(case)
        checked_hash = read_inventory_hash(case) if request.name == "validate_plan" else None
        try:
            result = call_tool(request.name, **call_arguments)
        except ValueError:
            if request.name == "send_alert":  # الأداة نفسها رفضت، فلم يخرج إيميل
                case["alerts"].remove(pending)
                case_store.save_case(case)
            raise
        arguments.pop("client", None)
        store_tool_result(case, request.name, arguments, result, checked_hash)
    except Exception as error:
        message = f"{request.name} failed: {error}"
        log_case_event(case, "agent", "tool_error", message)
        return message, True
    tools_called.add(request.name)
    if request.name == "parse_notice":
        tools_called.discard("find_matches")  # البلاغ تغير فالمطابقة قديمة
    return json.dumps(result, ensure_ascii=False, default=str), False


def find_summary_problem(case: dict, summary) -> str:
    """سبب رفض summary_ar (ناقص أو فيه أرقام غير موجودة في القضية)، أو None إن سلم."""
    if not isinstance(summary, str) or not summary.strip():
        return "summary_ar is required: a short Arabic summary for the admin"
    invented = find_invented_numbers(summary, case)
    if invented:
        return (f"summary_ar contains numbers that are not in the case: {invented}. "
                "Rewrite it using only numbers that appear in the case summary.")
    return None


def send_phone_request_safely(case: dict) -> None:
    """يرسل طلب موافقة الهاتف تلقائياً. أي فشل يُسجل ولا يوقف الوكيل."""
    try:
        request_phone_approval(case)
    except Exception as error:
        log_case_event(case, "agent", "phone_error", str(error))


def finish_state_step(case: dict, request, tools_called: set) -> tuple:
    """يعالج finish_step: ينقل الحالة إن اجتاز الانتقال الحراس وسلم الملخص، وإلا يعيد السبب."""
    next_state = request.input.get("next_state")
    allowed, reason = check_transition_allowed(case, next_state, tools_called)
    if not allowed:
        log_case_event(case, "agent", "transition_rejected", reason)
        return reason, True
    explanations = build_explanations(case, get_inventory_rows(), read_case_date(case))
    summary = request.input.get("summary_ar")
    problem = find_summary_problem({**case, "explanations": explanations}, summary)
    if problem:
        log_case_event(case, "agent", "transition_rejected", problem)
        return problem, True
    case["explanations"] = explanations
    case.setdefault("summaries", {})[case["state"]] = summary.strip()
    apply_transition(case, next_state, "agent", request.input.get("reason", ""))
    if next_state == "awaiting_plan_approval":
        send_phone_request_safely(case)
    return "ok", False


def describe_tool_request(request) -> str:
    """نص سجل طلب الأداة: ما طلبه Claude، والوسائط التي يفرضها الكود تظهر [set by code] لا قيمة Claude."""
    forced = set(FORCED_ARGUMENT_NAMES.get(request.name, []))
    shown = {name: "[set by code]" if name in forced else value for name, value in request.input.items()}
    return f"{request.name} {json.dumps(shown, ensure_ascii=False, default=str)}"


def save_progress(case: dict, running_tool: str = None) -> None:
    """يحفظ القضية بين الخطوات حتى يرى الصيدلي التقدم. فشل هذا الحفظ لا يوقف التحليل؛ الحفظ النهائي بعده."""
    case["running_tool"] = running_tool
    try:
        case_store.save_case(case)
    except OSError:
        pass


def handle_tool_request(case: dict, request, client, tools_called: set) -> tuple:
    """يوجه طلب أداة واحد: finish_step أو أداة مرفوضة أو أداة منفذة. يعيد (نص, is_error)."""
    log_case_event(case, "agent", "tool_call", describe_tool_request(request))
    if request.name == "finish_step":
        return finish_state_step(case, request, tools_called)
    allowed, reason = check_tool_allowed(case["state"], request.name)
    if not allowed:
        return reject_disallowed_tool(case, reason)
    if request.name == "send_alert" and return_to_planning_if_inventory_changed(case):
        return "the inventory changed since approval, back to planning", True
    save_progress(case, running_tool=request.name)
    try:
        return execute_tool_request(case, request, client, tools_called)
    finally:
        save_progress(case)


def run_working_state(case: dict, client, max_tool_calls: int) -> None:
    """حلقة tool use: نكرر حتى ينجح finish_step أو يحدث توقف آمن (خطأ في القضية)."""
    state = case["state"]
    messages = [{"role": "user", "content": build_user_message(case)}]
    tools_called = set()
    calls_made, reminded = 0, False
    while True:
        try:
            response = ask_claude(client, case, messages)
        except RuntimeError as error:
            return stop_with_error(case, str(error))
        requests = [block for block in response.content if block.type == "tool_use"]
        if not requests:
            if reminded:
                return stop_with_error(case, "Claude ended its turn without calling finish_step")
            reminded = True  # تذكير واحد فقط: نسيان الخطوة الأخيرة لا يوقف قضية سليمة، ولا يفتح حلقة تكلفة
            log_case_event(case, "agent", "finish_reminder", state)
            messages += [{"role": "assistant", "content": response.content}, {"role": "user", "content": FINISH_REMINDER}]
            continue
        messages.append({"role": "assistant", "content": response.content})
        tool_results = []
        for request in requests:
            calls_made += 1
            if calls_made > max_tool_calls:
                return stop_with_error(case, f"max_tool_calls ({max_tool_calls}) exceeded")
            text, is_error = handle_tool_request(case, request, client, tools_called)
            if case["state"] != state:
                return
            tool_results.append({"type": "tool_result", "tool_use_id": request.id,
                                 "content": text, "is_error": is_error})
        messages.append({"role": "user", "content": tool_results})


def run_step(case: dict, client=None, max_tool_calls: int = 20) -> dict:
    """يشغل حالة عمل واحدة. الحالات الأخرى (انتظار/إغلاق) تعاد كما هي."""
    if case["state"] not in WORKING_STATES:
        return case
    case["error"] = None
    if case["state"] == "planning":
        try:
            if return_to_matching_if_rows_moved(case, "agent"):
                return case
        except Exception as error:
            stop_with_error(case, f"inventory hash check failed: {error}")
            return case
    if case["state"] == "executing" and not case.get("compensation"):
        try:
            if return_to_planning_if_inventory_changed(case):
                return case
        except Exception as error:
            stop_with_error(case, f"inventory hash check failed: {error}")
            return case
    if case["state"] == "executing" and case.get("compensation"):
        try:
            send_compensation_alerts(case)  # بالكود وحده: لا حاجة لـ Claude ولا تكلفة
        except Exception as error:
            stop_with_error(case, f"compensation alerts failed: {error}")
        return case
    try:
        client = client or _get_client()
    except Exception as error:
        stop_with_error(case, f"cannot create Claude client: {error}")
        return case
    run_working_state(case, client, max_tool_calls)
    return case


def run_until_wait(case: dict, client=None, max_steps: int = 5) -> dict:
    """يكرر run_step حتى حالة انتظار أو إغلاق أو خطأ (أو حد الخطوات)."""
    for _ in range(max_steps):
        if case["state"] not in WORKING_STATES or case["error"]:
            break
        run_step(case, client)
    return case
