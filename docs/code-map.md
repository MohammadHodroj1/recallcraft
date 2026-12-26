# RecallCraft code map

Use [the run instructions](../README.md#start-the-server) to start `backend.api.live_app:app`. The [screen guide](screens.md) maps the Arabic controls to case states. The [technical description](technical_description.md) covers architecture, model costs and limits.

## 1. Live request path

```
 web/live.html                  web/branch.html
       |                              |
       +--------- /api/cases ---------+
                      |
             backend/api/live_app.py
                |               |
           human_actions    agent_loop
                |               |
                +-------+-------+
                        |
         case_lifecycle + case_store
              |                 |
    SQLite audit events   JSON case + audit_chain
```

Both pages read the same saved case. A single server worker serializes changes with a lock per case. Reads return the last atomic save plus `busy` while work continues. `backend/data/inventory/*.csv` supplies the inventory snapshot. Suspensions and receipts are recorded in the case and leave the CSVs unchanged.

## 2. Files, one line each

### backend/agent (Member 1)

| File | Role |
|---|---|
| `agent.py` | Public API: re-exports `new_case`, `run_step`, `run_until_wait`, `confirm_lines`, `approve_plan`, `reject_line`, `clarify`, `confirm_receipt`, `check_phone_approval`, `export_case`, `TOOLS`, `TRANSITIONS`, `call_tool` |
| `agent_loop.py` | Tool-use loop per working state; routes each Claude request (allowed? forced arguments? finish_step?); stops safely with an error on any failure |
| `state_rules.py` | Pure rules: transition table, waiting/working states, per-state tool allow-list, transition guards |
| `tool_registry.py` | Builds per-state tool schemas and forces case arguments. `planning_notice` overlays the confirmed inventory identity for impact, planning, validation and review, preserving the original lots and notice. |
| `prompts.py` | System prompt, goal per state, compact case summary for Claude (notice text only in `matching`, inside `<notice>` tags) |
| `notice_text.py` | Escapes `<notice>` tags in raw text so the notice cannot close its own tag |
| `case_lifecycle.py` | `new_case`, `apply_transition`, `log_case_event`, `stop_with_error`, inventory hash read |
| `human_actions.py` | Handles clarification, row confirmation, approval, rejection and receipts. Stores `confirmed_identity` when selected rows agree on product, strength and form. Conflicts return to clarification. |
| `case_store.py` | One JSON file per case (`runtime/cases` or `RECALLCRAFT_CASES_DIR`) |
| `tools.py` | Tool entry points: `parse_notice`, `propose_plan`, `validate_plan`; re-exports the three external tools |
| `notice_parser.py` | `parse_notice`: Claude with forced JSON schema, then code verifies quotes, cleans/expands/normalizes lots, decides `needs_clarification`; also `_get_client` (live / record / replay) |
| `verify_quotes.py` | Deterministic check that each extracted field's quote is verbatim in the notice and contains the value |
| `product_text.py` | One definition of "same product" (name, strength, concentration) shared by matching and planning |
| `stock_overlap.py` | Finds packs that another open case already plans to move; a warning, not a reservation |
| `plan_builder.py` | Pure planning: need per site, FEFO sources, same product, shelf-life, reserve, constraints, uncovered sites |
| `plan_validator.py` | Validates each line and checks the combined quantity from each source and normalized lot against stock. Also checks product, recall status, expiry, FEFO, reserve and constraints. |
| `plan_critic.py` | `review_plan`: second Claude critiques the plan; code verifies each concern (confirmed with evidence or dismissed) |
| `explanations.py` | Arabic explanation sentences built by code from real numbers |
| `verify_numbers.py` | Rejects numbers in Claude's `summary_ar` that are not in the case |
| `alert_guard.py` | Validates `send_alert`: site must be a plan destination, one alert per site, recipient chosen from contacts |
| `site_contacts.py` | Fixed fake recipient address per site |
| `inventory_source.py` | Reads site CSVs from `backend/data/inventory/` and converts inventory quantities and demand to numbers. |
| `external_http.py` | GET/POST JSON with timeout and clean errors; record and offline replay of tool responses; hides secrets |
| `rxnorm_lookup.py` | `lookup_drug_identity` (NLM RxNorm, no key) |
| `openfda_recalls.py` | Searches openFDA drug enforcement reports. A search name without Latin letters stops the lookup before the HTTP request. |
| `url_safety.py` | `check_notice_links` (Google Safe Browsing; skipped without key) |
| `phone_notifier.py` | Talks to ntfy only: publish with buttons, read replies |
| `phone_approvals.py` | Optional ntfy approval uses a single-use nonce, state and plan hash. The live web UI does not poll phone replies. |
| `audit_chain.py` | Hash-chained audit entries and `verify_audit_chain` |
| `case_metrics.py` | Time to suspension, to alerts, to close, from the audit chain |
| `cost_tracker.py` | Token usage per case, cost with and without prompt cache |
| `claude_replay.py` | `RecordingClient` and `ReplayClient` for the offline demo |
| `case_export.py` | XML and PDF export with fingerprint (Arabic via HarfBuzz; font from `RECALLCRAFT_PDF_FONT`) |
| `try_agent.py` | Live run of case1 to the first wait state (prints tool calls) |
| `try_parse_notice.py` | Small script to try `parse_notice` alone |
| `notices/` | 12 synthetic notices (case1..case12) |
| `recorded/` | Recorded model and lookup responses for the offline case1 replay |
| `benchmarks/fda_benchmark.py` | Benchmark of `parse_notice` on real openFDA notices; writes `docs/benchmark.md` |
| `attack_lab/run_attack_lab.py` | Runs the 9 attacks, writes `docs/attack_lab.md` and `runtime/attack_lab/results.json`; `attack_lab/notices/` has 2 attack notices |

### Other parts

| File | Role |
|---|---|
| [backend/data/tools.py](../backend/data/tools.py) | CSV matching and evidence, impact, inventory snapshot hashing and SQLite event access. Keeps decimal strength values distinct and routes additional Latin ingredients to review. |
| [backend/api/live_app.py](../backend/api/live_app.py) | Serves the UI, reads cases, dispatches decisions, checks plan revisions, resumes work, verifies the audit chain and exports reports. |
| [backend/api/http_guard.py](../backend/api/http_guard.py) | Security headers, request size limits and safe error bodies for the live app. |
| [backend/api/alerts.py](../backend/api/alerts.py) | Records alert status. Without working SMTP, email stays `queued`. SMTP acceptance is `sent`. |
| [web/index.html](../web/index.html) | Public introduction with an illustrative sample and links to both live pages. |
| [web/live.html](../web/live.html) | Pharmacist view, review gates, transfer map, uncovered quantities, case history and reports. |
| [web/branch.html](../web/branch.html) | Destination-specific tasks and receipt confirmation, selected by `case` and `site`. |
| `backend/api/main.py` and `web/dashboard.html` | Legacy sample workflow. The live app uses separate routes and persisted cases. |
| [tests/](../tests/) | Includes scripted model clients, live API coverage and regression checks. See the [test results](../README.md#replays-tests-and-diagnostics). |

## 3. From notice to receipt

1. `new_case(raw_text)` (`case_lifecycle`) creates the case in `matching`.
2. `run_until_wait(case)` -> `run_step` -> `run_working_state` (`agent_loop`) loops while the state is a working state.
3. `ask_claude` sends the state prompt (`prompts`) and the tool schemas for that state (`tool_registry.get_tool_schemas_for_state`), with prompt caching, and counts usage (`cost_tracker`).
4. `handle_tool_request` logs each request through `case_lifecycle.log_case_event`.
   - For `finish_step`, the agent checks the transition, builds explanations and verifies numbers in `summary_ar` before applying the transition. The plan approval state supports an optional phone notification.
   - For other tools, the agent checks the per-state allow-list, filters arguments and applies the case values. `alert_guard` checks alert requests. `tool_registry.call_tool` executes the tool and `store_tool_result` saves its result.
5. In `matching`, `parse_notice` verifies quoted fields. Missing data leads to `needs_clarification`. `find_matches` compares the notice with the CSVs. Available checks include RxNorm, openFDA and URL reputation.
6. At `awaiting_confirmation`, `confirm_lines` accepts selected references. An empty selection closes as `no_impact`. A consistent identity allows planning. A conflict requires clarification on the same case.
7. In `planning`, `compute_impact` excludes the recalled lot from available stock. `propose_plan` produces lines and `uncovered`, and increments `plan_revision`. The agent can call `review_plan`. Validation and the inventory snapshot must agree before approval.
8. At `awaiting_plan_approval`, both decisions require the current revision. `reject_line` adds a constraint and returns to planning. `approve_plan` checks the inventory hash before execution. An approved empty plan with resolved identity closes as `no_transfer`.
9. In `executing`, the agent checks the hash again and prepares alerts for distinct destinations. In `awaiting_receipt`, `confirm_receipt` records each destination once. All destinations must acknowledge receipt for `done`. Any remaining `uncovered` quantity stays visible.
10. The audit check compares the original chain, a modified in-memory copy and the original again. `case_export` generates PDF and XML reports.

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
