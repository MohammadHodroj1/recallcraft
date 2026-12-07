# RecallCraft code map

Rewritten 2026-12-08 from the code in the repository. Marked STUB = placeholder that returns sample data.

## 1. Layers (top to bottom)

```
 human (pharmacist)            confirm_lines / approve_plan / reject_line / clarify / confirm_receipt
        |
 UI / API (Member 3, STUB)     web/index.html, backend/api/main.py, backend/api/alerts.py
        |
 public API                    backend/agent/agent.py   (re-exports only)
        |
 control layer                 agent_loop -> state_rules, tool_registry, prompts, human_actions, case_lifecycle
        |
 tool layer (code)             tools -> notice_parser, plan_builder, plan_validator, plan_critic,
                               rxnorm_lookup, openfda_recalls, url_safety      (+ data tools, STUB)
        |
 trust / support               verify_quotes, verify_numbers, explanations, audit_chain, cost_tracker, alert_guard
        |
 I/O and storage               external_http, phone_notifier, claude_replay, case_store
```

## 2. Files, one line each

### backend/agent (Member 1)

| File | Role |
|---|---|
| `agent.py` | Public API: re-exports `new_case`, `run_step`, `run_until_wait`, `confirm_lines`, `approve_plan`, `reject_line`, `clarify`, `confirm_receipt`, `check_phone_approval`, `export_case`, `TOOLS`, `TRANSITIONS`, `call_tool` |
| `agent_loop.py` | Tool-use loop per working state; routes each Claude request (allowed? forced arguments? finish_step?); stops safely with an error on any failure |
| `state_rules.py` | Pure rules: transition table, waiting/working states, per-state tool allow-list, transition guards |
| `tool_registry.py` | Tool schemas shown to Claude, tool functions by name, per-state schema, forced arguments built by code, `send_alert` schema narrowed to plan destinations |
| `prompts.py` | System prompt, goal per state, compact case summary for Claude (notice text only in `matching`, inside `<notice>` tags) |
| `notice_text.py` | Escapes `<notice>` tags in raw text so the notice cannot close its own tag |
| `case_lifecycle.py` | `new_case`, `apply_transition`, `log_case_event`, `stop_with_error`, inventory hash read |
| `human_actions.py` | The human decisions; each is valid in one waiting state only and logs with actor `user` |
| `case_store.py` | One JSON file per case (`runtime/cases` or `RECALLCRAFT_CASES_DIR`) |
| `tools.py` | Tool entry points: `parse_notice`, `propose_plan`, `validate_plan`; re-exports the three external tools |
| `notice_parser.py` | `parse_notice`: Claude with forced JSON schema, then code verifies quotes, cleans/expands/normalizes lots, decides `needs_clarification`; also `_get_client` (live / record / replay) |
| `verify_quotes.py` | Deterministic check that each extracted field's quote is verbatim in the notice and contains the value |
| `plan_builder.py` | Pure planning: need per site, FEFO sources, same product, shelf-life, reserve, constraints, uncovered sites |
| `plan_validator.py` | Pure per-line checks (quantity, sites, source holds lot, same product, not recalled, shelf life, FEFO, not drained, constraints) |
| `plan_critic.py` | `review_plan`: second Claude critiques the plan; code verifies each concern (confirmed with evidence or dismissed) |
| `explanations.py` | Arabic explanation sentences built by code from real numbers |
| `verify_numbers.py` | Rejects numbers in Claude's `summary_ar` that are not in the case |
| `alert_guard.py` | Validates `send_alert`: site must be a plan destination, one alert per site, recipient chosen from contacts |
| `site_contacts.py` | Fixed fake recipient address per site |
| `inventory_source.py` | Returns inventory rows (currently `FAKE_INVENTORY` from the data layer) |
| `external_http.py` | GET/POST JSON with timeout and clean errors; record and offline replay of tool responses; hides secrets |
| `rxnorm_lookup.py` | `lookup_drug_identity` (NLM RxNorm, no key) |
| `openfda_recalls.py` | `search_fda_recalls` (openFDA drug enforcement, no key) |
| `url_safety.py` | `check_notice_links` (Google Safe Browsing; skipped without key) |
| `phone_notifier.py` | Talks to ntfy only: publish with buttons, read replies |
| `phone_approvals.py` | Phone approval protocol: nonce, binding to state and plan hash, single use, `check_phone_approval` |
| `audit_chain.py` | Hash-chained audit entries and `verify_audit_chain` |
| `case_metrics.py` | Time to suspension, to alerts, to close, from the audit chain |
| `cost_tracker.py` | Token usage per case, cost with and without prompt cache |
| `claude_replay.py` | `RecordingClient` and `ReplayClient` for the offline demo |
| `case_export.py` | XML and PDF export with fingerprint (Arabic via HarfBuzz; font from `RECALLCRAFT_PDF_FONT`) |
| `try_agent.py` | Live run of case1 to the first wait state (prints tool calls) |
| `try_parse_notice.py` | Small script to try `parse_notice` alone |
| `test_verify_quotes.py` | Unit tests of `verify_quotes` |
| `notices/` | 12 synthetic notices (case1..case12) |
| `recorded/` | Recorded Claude answers (case1, 9 files) and recorded RxNorm/openFDA responses |
| `benchmarks/fda_benchmark.py` | Benchmark of `parse_notice` on real openFDA notices; writes `docs/benchmark.md` |
| `attack_lab/run_attack_lab.py` | Runs the 9 attacks, writes `docs/attack_lab.md` and `runtime/attack_lab/results.json`; `attack_lab/notices/` has 2 attack notices |

### Other parts

| File | Role |
|---|---|
| `backend/data/tools.py` | Member 2, STUB: `find_matches` and `compute_impact` return sample case data; `FAKE_INVENTORY` list; real SHA-256 `inventory_snapshot_hash`; in-memory `log_event` / `get_events` |
| `backend/api/alerts.py` | Member 3, STUB: `send_alert` only records the alert in memory (`recorded_stub`), no e-mail |
| `backend/api/main.py` | Member 3, minimal FastAPI: serves one sample case; approval endpoints return 501 |
| `web/index.html` | Placeholder page |
| `backend/shared_sample/` | Sample case JSON used by the stubs and the API |
| `backend/probe_claude_tool.py` | Early probe script of Claude tool use |
| `tests/` | 330 unit tests (356 with `backend/agent/test_verify_quotes.py`); `fake_claude.py` gives scripted Claude clients |
| `contracts.md`, `docs/` | Contracts between the parts; docs and screen mock-ups |

## 3. Main flow: who calls whom

1. `new_case(raw_text)` (`case_lifecycle`) creates the case in `matching`.
2. `run_until_wait(case)` -> `run_step` -> `run_working_state` (`agent_loop`) loops while the state is a working state.
3. `ask_claude` sends the state prompt (`prompts`) and the tool schemas for that state (`tool_registry.get_tool_schemas_for_state`), with prompt caching, and counts usage (`cost_tracker`).
4. For each tool request, `handle_tool_request`:
   - logs it (`case_lifecycle.log_case_event` -> `audit_chain`);
   - `finish_step`: `state_rules.check_transition_allowed` -> `explanations.build_explanations` -> `verify_numbers` on `summary_ar` -> `apply_transition`; on reaching `awaiting_plan_approval` it calls `phone_approvals.request_phone_approval`;
   - other tools: `state_rules.check_tool_allowed`, then `build_tool_arguments` (filter Claude's arguments to the narrowed schema, `alert_guard` for alerts, then forced arguments from the case), then `tool_registry.call_tool`, then `store_tool_result`.
5. matching: `parse_notice` (`notice_parser` -> `verify_quotes`), `lookup_drug_identity`, `search_fda_recalls`, `check_notice_links`, `find_matches` (data layer, STUB).
6. Human: `confirm_lines` (approval 1) -> planning: `compute_impact` (STUB), `propose_plan` (`plan_builder`), `validate_plan` (`plan_validator`), `review_plan` (`plan_critic`), `inventory_snapshot_hash`.
7. Human: `approve_plan` (approval 2, compares inventory hash) -> executing: `run_step` first re-checks the hash (`return_to_planning_if_inventory_changed`), then `send_alert` per destination (`api/alerts`, STUB).
8. Human: `confirm_receipt` per destination -> `closed` (done). `export_case` writes XML/PDF (uses `audit_chain`, `case_metrics`, `cost_tracker`).
9. Optional: `check_phone_approval` reads ntfy replies and calls `approve_plan`.

## 4. Where each guard lives

| Guard | Location |
|---|---|
| Only the allowed tools per state; `log_event` never offered to Claude | `state_rules.ALLOWED_TOOLS_BY_STATE`, `check_tool_allowed`; schemas filtered in `tool_registry` |
| Allowed state transitions; `finish_step.next_state` limited by an enum | `state_rules.TRANSITIONS`, `apply_transition`, `tool_registry.get_tool_schemas_for_state` |
| Transition preconditions (no confirmation before matching, no foreign lots, plan validated and hash equal, alerts for every destination) | `state_rules.TRANSITION_GUARDS` |
| Waiting states never call Claude | `agent_loop.run_step` (only `WORKING_STATES` run) |
| Claude cannot change case id, notice, plan, constraints, suspended rows | `tool_registry.FORCED_ARGUMENT_NAMES`, `build_forced_arguments`, `filter_agent_arguments` |
| Verbatim quote for every extracted field; invented lots rejected | `verify_quotes`, `notice_parser` (`clean_lots`, `expand_lots`) |
| Prompt injection: notice is data in escaped tags | `notice_text`, `prompts`, system prompt |
| Alert recipient and site chosen by code, one per site | `alert_guard`, `site_contacts`, `tool_registry.build_alert_schema` |
| No invented numbers in Claude's summary | `verify_numbers`, `agent_loop.find_summary_problem` |
| Plan rules (same product, FEFO, shelf life, reserve, constraints) | `plan_builder`, `plan_validator` |
| Reviewer concerns verified before display | `plan_critic.verify_concern` |
| Approval bound to inventory hash; stale approval returns to planning | `human_actions.approve_plan`, `agent_loop.return_to_planning_if_inventory_changed` |
| Phone approval: single-use nonce, case, state and plan hash | `phone_approvals.find_phone_decision` |
| Tamper-evident log | `audit_chain` (written by `case_lifecycle.log_case_event`) |
| External services: timeout, errors, secrets redacted, untrusted data | `external_http`, system prompt |
| Max tool calls per step and max steps | `run_working_state` (20), `run_until_wait` (5) |
