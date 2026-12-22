# RecallCraft · Technical description

**PillDealers · RoboCraft 2.0.0 · Pharmacy track · Phase 2**

RecallCraft traces a recalled lot through synthetic pharmacy stock, proposes transfers of the same product and records branch receipts. A pharmacist controls suspension and transfer approval.

## How one case moves through the system

The pharmacist uses `web/live.html`. Each destination opens `web/branch.html`. Both read the same case through [FastAPI](../backend/api/live_app.py). A per-case lock serializes decisions and background work within one server process. [case_store](../backend/agent/case_store.py) atomically replaces a JSON file per case. Polling reads the last saved version and a busy flag. The legacy `main.py` flow is separate.

The [agent loop](../backend/agent/agent_loop.py) runs until a human decision, closure or an error. We use `claude-sonnet-5-5` by default for Arabic and English extraction, structured tool calls and a separate plan critique. We chose it because recall notices arrive in mixed Arabic and English formats, and it reads both reliably while keeping a case under about USD 0.30. Claude selects the next available tool at runtime. [State rules](../backend/agent/state_rules.py) restrict tools and check transitions requested through `finish_step`. The host supplies sensitive arguments, labels overrides `[set by code]` in new logs and checks quoted evidence, summary numbers and critique findings.

| Working state | Available operations |
|---|---|
| `matching` | Parse the notice, inspect links, match inventory, look up drug identity and search recalls. Missing required information pauses the case for clarification. |
| `planning` | Calculate impact, propose transfers, validate each line, review the plan and fingerprint inventory. |
| `executing` | Request alerts only for approved destinations. Code resolves recipients from site contacts, fixes the channel to email, rejects numbers that do not belong to the branch and appends the approved quantities. |

[RxNorm](../backend/agent/rxnorm_lookup.py) queries RxNav for a candidate and its official name. [openFDA](../backend/agent/openfda_recalls.py) searches drug enforcement reports and compares lots in up to five recent results. [The HTTP client](../backend/agent/external_http.py) labels live and recorded responses. A missed match cannot rule out a recall. Google Safe Browsing requires a key and an extracted URL.

## Approval and evidence

Nothing is suspended, moved or sent until the pharmacist approves it in `web/live.html`. Each approval screen shows the evidence behind the decision:

| Approval | What the pharmacist sees before deciding |
|---|---|
| Suspension (inventory) | Each notice field with its verbatim quote from the notice. The RxNorm identity, the openFDA lot result and the link check result. Every stock row with its per-check evidence (product, strength, form, lot) and its decision: matched, needs review or excluded. |
| Transfer plan | Each line with source, destination, lot, expiry and quantity. The code validation result per line, with the reason when invalid. Days of cover after the suspension and after the plan, the unmet quantity, the second-reviewer findings and the inventory fingerprint. |

1. **Inventory.** The pharmacist confirms row references from the CSV matches and resolves uncertain rows. Excluded rows are rejected. An empty selection closes as `no_impact`. Row references are `file:line`, so an inserted CSV row could make an approved reference point at another medicine. Code stores a fingerprint of what each non-excluded row means when matches are shown, and checks it at both approvals and before planning. A changed meaning returns the case to `matching` and clears the confirmation. Quantity-only changes keep it and replan. The planner prioritizes sites below five days of cover, targets seven days and uses first-expiring eligible stock while protecting source reserves. It reports unmet quantities in `uncovered`.
2. **Transfers.** Rejecting a line adds a per-line quantity cap or excludes a source or lot. Each proposal increments `plan_revision`. Approval of a stale revision returns HTTP 409. A lot that the notice mentions and the pharmacist has not ruled out can never be a replacement source. Code compares the SHA-256 fingerprint of CSV names and contents at validation, plan approval (an empty plan too) and entry into execution. Changed stock sends the case back for planning. Approving an empty plan closes as `no_transfer`.
3. **Receipt.** Each destination acknowledges its replacement once. All destinations must confirm before `done`. If good packs fall short, the pharmacist chooses a code-built compensation plan, which needs its own approval, or closure as `done_with_shortage`. The case retains alert statuses separately. SQLite records audit events with update and delete guards. A [SHA-256 chain](../backend/agent/audit_chain.py) links events inside the case and detects inconsistent entries. There is no independent signed checkpoint.

## Monthly model cost

Live case `CASE-3865c4` included a replan and 17 model calls. [cost_tracker.py](../backend/agent/cost_tracker.py) counts 101,118 ordinary input, 6,282 cache-write, 18,302 cache-read and 5,861 output tokens. Its local rates are USD 2 per million input and 10 per million output, with input multipliers of 1.25 for writes and 0.05 for reads. This yields **USD 0.2784 per case**, or **USD 8.35/month** assuming one comparable case per day for 30 days (USD 9.30 without caching). This scenario excludes hosting and notification services. Actual usage varies with retries and plan changes.

## Scope and remaining work

**Working now.** In live case `CASE-3865c4`, the web workflow recorded 170 packs for suspension and two receipts after replanning. PDF and XML exports are available from code. Setting `RECALLCRAFT_DEMO_INBOX` with SMTP delivers each branch alert to one team inbox with a site tag. A hosted copy runs on Render from the repository's Dockerfile. There, live case `CASE-54ef89` closed as `done` and both branch alerts were delivered to the team inbox over SMTP. The [attack lab](attack_lab.md) records 9 of 9 attacks held. Eight run free on every lab run; the ninth is a saved earlier result of live Claude reading a poisoned notice, rerun only with `--live`.

**Not done yet.** Suspension and receipt are case records, not changes in a real dispensing system. All inventory is synthetic. Production needs authenticated users, a dispensing-system integration and automatic delivery retries (a failed email shows its reason and the pharmacist can resend it). The web app does not poll ntfy decisions. See [run evidence and test limitations](../README.md) and [data sources](superpowers/plans/data-source-statement.md).
