# RecallCraft: technical description

RecallCraft reads a drug recall notice, finds the affected lot in the branch inventory, proposes a transfer plan with the same product, and sends alerts only after a pharmacist approves twice. Rule: Claude proposes, code decides.

## 1. Architecture

- **Agent loop** (`agent_loop.py`): in each working state Claude receives only the tools allowed for that state and chooses their order. Code executes every tool, forces the sensitive arguments (case id, notice, suspended lots, plan), logs everything and checks every state change.
- **Rules in code**: `state_rules.py` holds the transition table, the per-state tool allow-list and transition guards. `plan_builder.py` and `plan_validator.py` are pure code: FEFO, same product (name, strength, form), minimum 3 months shelf life, warehouse reserve, 5-day threshold.
- **Human actions** (`human_actions.py`): confirm lines, approve or reject plan, confirm receipt. Waiting states never call Claude.
- **Trust layer**: `verify_quotes` (every extracted field needs a verbatim quote found in the notice), `verify_numbers` (numbers in Claude's Arabic summary must exist in the case), hash-chained audit log, inventory fingerprint binding the approval.
- **Output**: code-built Arabic explanations, XML/PDF export, time-to-safety metrics, cost tracker.

```
matching -> awaiting_confirmation -> planning -> awaiting_plan_approval -> executing -> awaiting_receipt -> closed
   |  ^         | (no rows)             ^  ^           |   | (empty plan)     |  (stock changed)           (done)
   v  |         v                       |  +-----------+   v                  v
 needs_clarification   closed(no_impact)+-- reject line   closed(no_transfer)  back to planning
```

Working states (Claude runs): matching, planning, executing. Waiting states (human acts): needs_clarification, awaiting_confirmation, awaiting_plan_approval, awaiting_receipt.

## 2. External tools (real calls)

| Tool | Role |
|---|---|
| NLM RxNorm (no key) | Official drug identity (rxcui, name) of the notice product; catches misspelled brands |
| openFDA drug enforcement (no key) | Checks whether official FDA recall records exist for the product and lots (none is normal for local recalls) |
| Google Safe Browsing (key needed) | Checks links inside the notice. Without a key the check is skipped and reported as skipped |
| ntfy (free) | Phone notification with Approve / Reject buttons; reply topic, single-use nonce bound to case, state and plan hash |
| Email (SMTP) | Member 3's part: **stub today** (`backend/api/alerts.py` records the alert in memory, sends nothing) |

External answers are untrusted data; they can be recorded and replayed offline.

## 3. Why Claude (claude-sonnet-5-5)

- **Structured outputs and tool use**: parsing uses a forced JSON schema with `{value, quote}` per field; the agent loop uses native tool use with a schema narrowed per state (for example `send_alert.site` is an enum of the plan's destinations, with no recipient field).
- **Arabic and English notices** (benchmark and Arabic notice test: same lots in 5 of 5 runs).
- **Reliability**: the model is never the last line of defence. Hostile or wrong output is caught by code: invented lots are rejected (0 of 20 real notices), forbidden tools and transitions are refused, the recipient is chosen by code.
- **Cost control**: prompt caching on the system prompt and tool schemas.
- A second Claude call (`review_plan`, a skeptical pharmacist) critiques the plan; code verifies each concern and dismisses unsupported ones.

## 4. Human approval points

1. **Approval 1 (awaiting_confirmation)**: the pharmacist sees each inventory row with decision (matched / review / excluded), evidence, the verified notice fields with their quotes, the RxNorm and openFDA results and any unsafe link. Confirming nothing closes the case as `no_impact`.
2. **Approval 2 (awaiting_plan_approval)**: the pharmacist sees every plan line with a code-built Arabic explanation, uncovered sites with missing quantity, validation results and the verified reviewer concerns. A rejected line adds a structured constraint (exclude source, exclude lot, max quantity) and returns to planning. Approval is tied to the inventory hash: if stock changes, it is cancelled and the case replans.
3. **Receipt**: each destination site confirms receipt before the case closes `done`.
4. Optional: the same plan on the phone (ntfy). Reject only logs; Approve uses the normal `approve_plan`.

## 5. Measured results (from the repository docs)

- 20 real openFDA notices: lots 19 of 19 correct, 0 invented lots, product 100%. Clarification was requested for 55-60%; the analysis shows most were genuinely missing strength/form (small sample, approximate ground truth, US text only).
- Attack Lab: 9 of 9 defended (8 offline scripted, 1 live with the real Claude).
- Unit tests: 330 in `tests/` (356 with `backend/agent`), none calling the network or Claude.

## 6. Not done (everything else in this document is implemented and tested)

- Member 2's `find_matches` and `compute_impact` are stubs returning sample data; the inventory is a fixed fake list. Only case1 is meaningful end to end.
- Email sending (`send_alert`) is a stub; the API returns 501 on approval endpoints; the web page is a placeholder. UI integration pending.
- Phone-approval polling needs a UI route or loop (`check_phone_approval` exists).
- Telegram is not used (blocked in Jordan). Non-recall notices are not handled.
- The offline demo covers case1 only.

## 7. Monthly operating cost estimate

Only the Claude API is a paid per-use item. Formula: `monthly cost = cases per month x cost per case`.

Real number: one full live case1 run = 9 Claude calls, about $0.07 with prompt caching (about $0.094 without). Prices come from `cost_tracker.py` (input $2 and output $10 per million tokens; its cache multipliers are marked "confirm on the official pricing page").

| Scenario | Cases / month | With caching (x $0.07) | Without caching (x $0.094) |
|---|---|---|---|
| Small chain, 3 branches | 30 | $2.10 | $2.82 |
| Medium | 100 | $7.00 | $9.40 |
| Larger chain | 300 | $21.00 | $28.20 |

Caveats: based on one case; more lots, rejected plan lines (each replans) or clarification loops cost more. Parsing alone cost about $0.006 per notice in the benchmark ($0.1125 for 20). RxNorm and openFDA are free public APIs; Safe Browsing needs a Google key (pricing not checked here); ntfy has a free tier. Hosting cost is not included and depends on the deployment (not decided).
