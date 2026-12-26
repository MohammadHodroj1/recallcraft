# RecallCraft · أمان الدفعة

فريق **PillDealers** · مسابقة RoboCraft 2.0.0 · المرحلة النهائية · مسار الصيدلة والدواء

**A Claude agent that turns a drug recall notice into a verified, pharmacist-approved response: it finds the recalled lot across every branch, measures the shortage it leaves behind, plans a same-product replacement, emails each branch and closes the case only when every branch confirms receipt.** Claude understands and chooses. Code verifies and blocks. The pharmacist decides.

**Try it now:** [hosted pharmacist page](https://recallcraft-3v47.onrender.com/live.html) (live Claude, real email) · [free simulation](https://recallcraft-3v47.onrender.com/live.html?mock=1) · or [run it locally](#run-the-live-application) in two commands.

> **For the judges: a ready server with credits.** We deployed RecallCraft on our own server and added Claude credits to it, so you can try it freely with no installation and no API key. Open the [pharmacist page](https://recallcraft-3v47.onrender.com/live.html), pick a sample notice or paste any synthetic notice of your own, and follow the case through both approvals, the branch emails and the branch receipts. Each new notice runs the real agent, live, on our credit. A full case with both approvals measured USD 0.19 to 0.28; a notice that stops early costs less.

ابدأ من [لوحة الصيدلي](https://recallcraft-3v47.onrender.com/live.html) على الخادم المستضاف. اختر **بلاغ مكتمل**، راجع الصفوف المتأثرة ثم اعتمد خطة النقل. افتح مهمة كل فرع على حدة لتسجيل استلام البديل ومتابعة الإغلاق.

## Evidence at a glance

| Measure | Result | Where to check |
|---|---|---|
| Automated tests | **678 of 678 pass** (26 Dec 2026). The suite makes no paid calls and is blocked from sending email. | [`tests/`](tests/) |
| Attack Lab | **9 of 9 attacks held**: invented quotes and lots, hidden instructions, forced recipients, skipped approvals, stale approvals, invented numbers, malicious links, and a live poisoned notice read by real Claude. | [Attack Lab report](docs/attack_lab.md) |
| Extraction benchmark | **19 of 19 lot lists fully correct** on 20 real openFDA enforcement records, with **0 lots invented**. | [Benchmark](docs/benchmark.md) |
| Hosted end to end | `CASE-54ef89` on Render: 170 packs matched, stale approval rejected (HTTP 409), **both branch emails delivered over Gmail SMTP**, both receipts, closed `done`. | [Hosted live run](#hosted-live-run-15-dec-2026) |
| Unseen notice | A notice the agent had never seen (Paracetamol, batch `P-100`) ran live to `done` with 12 model calls. | [Unseen notice](#unseen-notice-live-run-15-dec-2026) |
| Speed | Suspension in **16 s**, alerts in **40 s**, closure in **42 s** on the hosted run. | [`case_metrics.py`](backend/agent/case_metrics.py), shown in the PDF report |
| Cost | **USD 0.28** for a full case with a replan (17 model calls), or **USD 8.35/month** at one such case a day; **USD 0.19** for a full case without one. The highest saved local case cost USD 0.59. Measured from real token usage with prompt caching. | [`cost_tracker.py`](backend/agent/cost_tracker.py) |

## How the Phase 2 requirements are met

| Requirement | How RecallCraft does it | Code |
|---|---|---|
| Receives a goal and splits it into steps itself at run time | The pharmacist pastes a recall notice or uploads it as a file. Claude decides which tool to call next, in which order, when to skip one (it skips openFDA when an Arabic name has no known English equivalent, and logs why) and when to stop and ask. Code only limits which tools each stage offers and checks every requested transition. | [`agent_loop.py`](backend/agent/agent_loop.py) · [`state_rules.py`](backend/agent/state_rules.py) |
| Calls at least two real external tools | **RxNorm** (US National Library of Medicine) for the official drug identity, **openFDA** for official recall records, **Gmail SMTP** for branch alerts, **Google Safe Browsing** for links in the notice when a key is set, and **Claude** itself. Every lookup is labelled `live` or `recorded` in the case. | [`rxnorm_lookup.py`](backend/agent/rxnorm_lookup.py) · [`openfda_recalls.py`](backend/agent/openfda_recalls.py) · [`alerts.py`](backend/api/alerts.py) · [`url_safety.py`](backend/agent/url_safety.py) |
| Performs an action with a visible, checkable effect | Real emails to each destination branch, a task page per branch with receipt confirmation, and PDF and XML case reports with a SHA-256 fingerprint on every page. | [`alert_guard.py`](backend/agent/alert_guard.py) · [`branch.html`](web/branch.html) · [`case_export.py`](backend/agent/case_export.py) |
| Stops at a human approval and shows what needs a decision | Two approvals. **Suspension:** every notice field with its verbatim quote, the RxNorm and openFDA results and each stock row with per-check evidence. **Transfer plan:** each line with source, lot, expiry and quantity, the code validation result, days of cover before and after, any unmet quantity and the second reviewer's findings. Claude is not called while a case waits for a person. | [`human_actions.py`](backend/agent/human_actions.py) · [`live.html`](web/live.html) |

## What makes it trustworthy

Each guard closes one way a mistake could get through. All of them run in code, so they hold even if the model is wrong or deceived.

| Guard | What it does |
|---|---|
| **Tools per stage** | Matching offers 5 tools, planning 5 and execution only `send_alert`. Claude never receives the audit writer. Transitions go through `finish_step` and code checks each one. |
| **Show me where it says that** | Every extracted field needs a verbatim quote. Code rejects a missing quote, an over-long quote, a quote not in the notice or a value not in its quote. Product, lot, strength and form are required; a missing one pauses the case for clarification. |
| **Careful lot handling** | `B-204`, `b/204` and `B 204` all become `B204`. A character that looks like another one (O/0, I and L/1, Z/2, S/5, G/6, B/8), such as `P1O0` or `8-204`, goes to human review instead of being guessed or dropped. Once a lot is suspended at one site, no plan can send that lot from another site. A look-alike lot the pharmacist did not confirm stays in its branch and is never offered as a replacement. Lot ranges wider than 50 are rejected. |
| **Matching with evidence** | Each stock row gets four checks (product, strength, form, lot), each with Arabic evidence. Any mismatch excludes the row; any doubt sends it to review. Strength must match exactly, and Arabic terms and digits are normalised. In the sample data, Branch C holds the same lot number on a different product and is correctly excluded. |
| **Real identity check** | RxNorm must return a name that resembles the notice (80% similarity) or one of eight international and US names for the same substance, such as paracetamol and acetaminophen. |
| **Plan checker** | Ten rules on every line: valid quantity, different sites, known sites, the source holds the lot, same product, not the recalled lot, enough shelf life, first-expiring first (FEFO), the source keeps its reserve, and the pharmacist's constraints. |
| **Second reviewer** | A separate Claude call reviews the plan as a sceptical pharmacist. Code checks each concern against the data before the pharmacist sees it. |
| **No invented numbers** | Every number in Claude's Arabic summary must exist in the case. Otherwise the summary is rejected and rewritten. |
| **Line-level control** | The pharmacist can reject one line with a structured reason (quantity cap, excluded source or excluded lot). Code applies it, and any remaining shortfall stays visible. Each new plan gets a revision number; approving an old one returns HTTP 409. |
| **Two fingerprints** | A SHA-256 fingerprint of the inventory files is checked at approval and again before the first email. Once an alert is out, the agent finishes the approved plan instead of asking for the same packs twice. A fingerprint of what each confirmed row means (site, product, strength, form, lot, decision and row reference) is checked before planning and at both approvals. A changed meaning returns the case to matching. |
| **The address and the numbers come from code** | Claude writes only the site name, subject and text. The site list is limited to the approved plan's destinations, and code takes the address from the branch book, once per site, always by email. Code rejects an alert that mentions a number not belonging to that branch, then appends the approved quantities, lots and expiry dates itself. |
| **A reported shortfall never closes as done** | When a branch reports missing, wrong or damaged packs, the pharmacist records how many are good. The case then stays open until they choose a compensation plan, built by code with the same plan rules and approved like any other, or an explicit closure with shortage. |
| **Notice from a file** | The pharmacist can upload an English PDF (up to 5 MiB and 20 pages) or an XML file (up to 1 MiB). Code extracts the text without Claude, shows it for comparison with the original (PDF preview; XML opens separately as text), and blocks the analysis until the pharmacist confirms they match. The reader also renders each PDF page and refuses files whose text it cannot trust: scans, hidden or struck-out text, Arabic PDFs (extraction reverses lot numbers) and numbers that could merge. The check cannot catch a font that maps a visible character to another one, which is why the human comparison is required. | [`notice_file.py`](backend/agent/notice_file.py) · [`pdf_text_worker.py`](backend/agent/pdf_text_worker.py) |
| **Drug name dictionary** | A page lists the names used in Jordan, their US names and their Arabic spellings. The pharmacist can add a missing name. RxNorm supplies the US name and a code that opens the RxNorm page, so nobody types it. A typo or a brand name is refused, and the page offers the right ingredient when RxNorm knows it. An added Arabic spelling only asks for a row review; it never matches or excludes stock by itself. |
| **Untrusted notice** | The notice is wrapped and treated as data, not instructions. Notices over 20,000 characters are refused before any model call. Links are extracted and checked. |
| **Tamper-evident audit** | SQLite triggers reject any update or delete of audit events. A SHA-256 chain links every entry to the one before it, and **فحص سلامة السجل** shows the original passing and a modified copy breaking at a named entry. |

### Known limits

- **Stock is a snapshot.** RecallCraft reads the CSV files and never edits them. After a case closes, update the files before the next case. If another open case already plans the same packs, the plan screen warns the pharmacist; it does not reserve stock.
- **The audit chain detects edits, it does not prevent them.** It exposes a changed or removed entry. Someone with full access to the server's disk could rebuild a whole chain, because no outside copy is kept.
- **The judging server is open.** Anyone with the link can act as the pharmacist there. Set `RECALLCRAFT_PHARMACIST_KEY` to close it.
- **One server process.** Locks and the busy flag live in memory, so run a single worker.
- **Sample data.** Sites and stock are synthetic. The system supports the pharmacist's decision and does not replace the official recall channel.

## Keeps working when the internet or a service is down

RecallCraft does not depend on every service being up. It has three layers of fallback, and together they are our backup plan for a live session.

| If this happens | RecallCraft keeps working |
|---|---|
| **An external service fails during a live case** (RxNorm, openFDA, Safe Browsing) | The failure goes back to Claude as a tool error and is written to the case log. The agent carries on with its other tools, and the evidence panel shows whether a lookup was skipped, failed or found nothing. The case never crashes. |
| **Email cannot be sent** | The alert is kept in the case as `queued` with the reason, never reported as `sent`. The pharmacist can resend it (up to five attempts), and the branch task page still works for receipts. |
| **The server restarts mid-case** | Every case, approval and receipt is saved to disk with atomic writes. Reopen the case and continue; **استئناف الوكيل** resumes interrupted agent work. |
| **No internet at all** | **Recorded mode** replays a real case from notice to closure on the same code path: Claude's recorded responses in order, and RxNorm and openFDA responses from the same real run, each found by a hash of its request. Both human approvals are still yours to make, and it ends with the PDF report. No API key and no network are needed. Every response is labelled `recorded`, and any request without a recording stops with an error instead of inventing an answer. |
| **No server at all** | The [browser simulation](https://recallcraft-3v47.onrender.com/live.html?mock=1) runs the full pharmacist and branch screens in the browser alone. |

```powershell
.venv/Scripts/python.exe -m backend.agent.run_demo --offline --notice backend/agent/notices/case1_clear.txt --export pdf
```

See [`external_http.py`](backend/agent/external_http.py), [`claude_replay.py`](backend/agent/claude_replay.py) and [`run_demo.py`](backend/agent/run_demo.py).

## Also built in (beyond the demo video)

The video follows one case from notice to closure. These parts of the system are working too:

- **Clarification on the same case.** A notice without a lot (or product, strength or form), or with two different expiry dates for one lot, stops at `needs_clarification`. The pharmacist adds the missing detail and the same case ID continues to matching. Try [`case2_missing_lot.txt`](backend/agent/notices/case2_missing_lot.txt).
- **Four honest closures.** `done` when every branch confirms, `done_with_shortage` when the pharmacist closes with recorded missing packs, `no_impact` when the pharmacist confirms no affected row, `no_transfer` when the approved plan is empty. Any shortfall the plan could not cover stays visible after closure.
- **Many notice formats.** Twelve sample notices cover English and Arabic text, a table, a forwarded email, a misspelled brand, a lot range, an ambiguous lot, a different drug with no stock and two injection attempts. See [More inputs and evidence](#more-inputs-and-evidence).
- **Arabic notices.** Arabic units, dosage forms, digits, lot labels and lot ranges are normalised before matching, and hidden direction marks from copied PDFs are removed. A lot value the code cannot split safely (such as `P-100-120`) stops the case and asks, instead of silently matching nothing. The same happens when a joined value such as `B-100-999` could be a range that covers a lot we hold. A small closed list of Arabic drug names lets the RxNorm and openFDA lookups search in English. It never confirms a row by itself: an Arabic notice against English stock sends rows to review instead of guessing, and the pharmacist's confirmation sets the product identity used for planning.
- **Link checks.** Links in a notice are extracted and checked with Google Safe Browsing when a key is set; without a key the case says the check was skipped. The code follows [Google's terms](https://developers.google.com/safe-browsing/terms) (non-commercial use): the start form names the service and its limits, a flagged link appears in the red box as suspected and credited to Google, and the result stays in server memory only until Google says it expires. It is never written to the case, the reports or Claude's summary. A hosted live run on 26 Dec 2026 flagged both of Google's public test links and not an FDA link.
- **Measured on real recalls.** The extraction step was run on 20 real openFDA enforcement records: 19 of 19 lot lists fully correct and no invented lot ([benchmark](docs/benchmark.md)).
- **Timing and cost per case.** Each case records time to suspension, to alerts and to closure, plus model calls and token cost, and shows them in the report.
- **A transparent tool log.** The agent's tool requests are logged, and arguments the host overrides show as `[set by code]`, so the log shows what Claude asked for and what code actually did.

- **Phone approval (optional).** With ntfy configured, the agent sends the plan to the pharmacist's phone with approve and reject buttons. A reply counts only if it carries that case's one-time code and the validated inventory fingerprint, and it goes through the same approval check as the web page. See [`phone_approvals.py`](backend/agent/phone_approvals.py).
- **Clear reports.** PDF and XML exports include the matching evidence, the plan, approvals, summaries, timing, cost and the audit chain result, with the case fingerprint on every PDF page.
- **Built for daily use.** One page for the pharmacist and one per branch, both in Arabic. Cases survive server restarts (atomic file writes), and a lock per case keeps two decisions from colliding.
- **Guided first visit.** The landing page includes **حَبّوب**, a guide with fixed, pre-written text (no model call), and settings for motion, illustrations and the guide that respect the system's reduced-motion setting.
- **Prompt caching.** The system prompt and tool definitions are cached, which lowers the cost of each case.
- **Secrets stay out.** Keys live only in `.env` or host variables, `.dockerignore` keeps `.env` out of the image, and the Safe Browsing key is removed from any error text.

## Team

| Member | Built |
|---|---|
| Mohammad (Member 1) | The Claude agent loop, tools per stage, approvals, plan checks, both fingerprints, the audit hash chain, the alert guard, offline replay and hosting. |
| Safwan (Member 2) | The data layer: synthetic inventory, matching, impact calculation, normalisation and the append-only SQLite audit log. |
| Rashed (Member 3) | The interface and landing page, and email alerts over SMTP. |

[Screen guide](docs/screens.md) · [Code map](docs/code-map.md) · [Technical description](docs/technical_description.md) ([2-page PDF, as submitted on 15 Dec](docs/technical_description.pdf)) · [Data sources](docs/superpowers/plans/data-source-statement.md) · [Benchmark](docs/benchmark.md) · [Attack Lab](docs/attack_lab.md) · [Phase 2 guide](https://robocraft.ras-ju.com/ar/guide)

**No API key?** Everything except a new live notice works without one: open the [browser simulation](https://recallcraft-3v47.onrender.com/live.html?mock=1), or run the [recorded replay](#replays-tests-and-diagnostics) of a real case from notice to closure with a PDF report. A new notice needs `ANTHROPIC_API_KEY` in `.env`; without it the case stops with a message that says how to set it.

## Run the live application

Use **Python 3.12** (tested on 3.12.10), a modern browser, internet access and an Anthropic API key with access to the configured model. Run commands from the project root. The application needs write access to the local case and audit stores. Use synthetic notices only. Live runs consume API credits.

### Install once

Windows PowerShell

```powershell
py -3.12 -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements.txt
```

macOS or Linux

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

### Configure locally

Set the required variable in the launching process or create a private `.env` in the project root using [`.env.example`](.env.example) as a list of names. Keep credentials out of source, screenshots and submissions. For a first run, configure only the model key and leave SMTP and phone notifications unset. Restart the server after changing configuration.

| Names from the template | Purpose |
|---|---|
| `ANTHROPIC_API_KEY` | Required for live model calls. |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASS`, `ALERT_FROM` | Optional SMTP over SSL. Site addresses are test fixtures selected by code. |
| `ALERT_TO` | Fallback address for direct `send_alert` calls without a recipient. Agent alerts always use [site contacts](backend/agent/site_contacts.py). |
| `RECALLCRAFT_DEMO_INBOX` | Optional single inbox the team owns. With SMTP set, each site's alert is delivered there with a site tag, such as `team+branch-a@gmail.com`, so the email arrives during a demonstration. Code still chooses the recipient. |
| `RECALLCRAFT_PHARMACIST_EMAIL` | Optional. The pharmacist gets an email when a branch reports missing, wrong or damaged packs. |
| `RECALLCRAFT_PHARMACIST_KEY` | Optional. When set, the pharmacist page asks for this key and every case endpoint refuses requests without it. Signed branch links keep working, for their own case only. Unset leaves the page open, as on the judging server. |
| `RECALLCRAFT_NTFY_TOPIC`, `RECALLCRAFT_NTFY_URL` | Optional phone notifications through ntfy, with approve and reject buttons for the plan. |
| `GOOGLE_SAFE_BROWSING_KEY` | Optional URL reputation check, skipped when the key or links are absent. |

Leave `RECALLCRAFT_OFFLINE` and `RECALLCRAFT_RECORD` unset for ordinary live runs. The default model is `claude-sonnet-5-5` in [notice_parser.py](backend/agent/notice_parser.py). `RECALLCRAFT_MODEL` can override it. The bundled cost table covers only its listed model.

Branch links are signed per branch and plan revision and expire after 72 hours. Set `RECALLCRAFT_LINK_SECRET` to keep links valid across server restarts; without it a random key is used per process. Alert emails include the link only when the site address is known (`RECALLCRAFT_PUBLIC_URL`, or `RENDER_EXTERNAL_URL` on Render). The signature stops wrong-branch and stale-plan confirmations; it does not stop an outsider, because the demo has no sign-in. `RECALLCRAFT_CASE_USD_CAP` and `RECALLCRAFT_DAILY_USD_CAP` set optional credit caps; unset or 0 means off.

### Start the server

Windows PowerShell

```powershell
.venv/Scripts/python.exe -m uvicorn backend.api.live_app:app
```

macOS or Linux

```sh
.venv/bin/python -m uvicorn backend.api.live_app:app
```

Uvicorn uses **port 8000** by default. To use any available port, append `--port 8010` (or your chosen port) to the start command and use that port for both pages. FastAPI serves the UI and relative `/api/cases` routes together. No frontend build is needed.

| System page | How to open it |
|---|---|
| [Pharmacist · live.html](http://127.0.0.1:8000/live.html) | Start here. Reopen an existing case through **القضايا الأخيرة** or `/live.html?case=<case_id>`. |
| [Branch · branch.html](http://127.0.0.1:8000/branch.html) | Use the destination link in **مهام الفروع**. It supplies `?case=<case_id>&site=<encoded_site>`. The bare page explains how to find a task. |

Keep one server worker because case locks and the busy set live in the process. Use a trusted local machine. The landing page's sample modal is illustrative. Use `live.html` for case data. The legacy `dashboard.html` and `backend/api/main.py` are separate from the live workflow; the live server redirects `/dashboard.html` to `/live.html`.

### Run in a container (hosting)

The `Dockerfile` runs the same server with one worker and installs an Arabic font for the PDF report. It listens on `$PORT` (default 8000). `.dockerignore` keeps `.env` out of the image, so set the keys from the **Configure locally** table as environment variables on the host instead.

```sh
docker build -t recallcraft .
docker run --env-file .env -p 8000:8000 recallcraft
```

The hosted copy at [recallcraft-3v47.onrender.com](https://recallcraft-3v47.onrender.com/live.html) is built from this Dockerfile and runs with the team's model key and Gmail SMTP set as host variables, so a new notice there uses team credit. The [simulation](https://recallcraft-3v47.onrender.com/live.html?mock=1) is free.

## First run for a reviewer

Use [`case1_clear.txt`](backend/agent/notices/case1_clear.txt) from the [notice folder](backend/agent/notices/). The **بلاغ مكتمل** button loads its text. Paste a different synthetic notice to exercise the live agent on a new input.

1. Click **ابدأ تحليل البلاغ**. Keep the case ID. The page polls for saved results. Open **سجل القضية** for the actual tool sequence and **نتائج التحقّق والمصادر** for supporting evidence.
2. Review the suspension decision. With the supplied CSVs, lot `B-204` matches `B204` for Amoxicillin 500 mg capsules in Branch A (40 packs), Branch B (70) and the warehouse (60). Open the excluded rows to see why Branch C's 30 packs of 250 mg syrup do not belong in the **170**. Resolve any `review` row explicitly. Confirm only the intended rows. Suspension is recorded inside the case.
3. Inspect **خطة نقل البديل**. The confirmed rows must agree on product, strength and form. The agent uses that inventory identity (`confirmed_identity`) for impact, planning and validation, preserving the original notice. Conflicting rows return the case to clarification. In the reference run, `B311` supplied 40 packs to A and 50 to B. Reject the 50-pack line with a per-line cap of 40 to compare revisions, sources and any uncovered quantity. Review the new plan before approving it.
4. Approve the displayed revision. Open **فتح مهمة الفرع** for each distinct destination. Each [branch page](web/branch.html) shows that site's replacement lines. In the synthetic exercise, acknowledge the simulated receipt, then click **تأكيد استلام البديل**. Watch the pharmacist view update after each confirmation. Repeating the same site does not increase the count.
5. Reopen the saved case and expand **سجل القضية**. **فحص سلامة السجل** checks the original, a modified copy in memory, then the original again. Download the PDF or XML report here. Inspect `GET /api/cases/{case_id}` for `plan_revision`, `uncovered`, `alerts`, `received_sites`, `close_reason` and `audit_chain`. The local case file persists across server restarts.

**What the action does.** The approved plan becomes a real email to each destination branch and a task page per branch, and every acknowledgement is recorded in the case. With SMTP set, an alert accepted by the mail server is `sent`; without SMTP it is kept as `queued` and never reported as sent. Set `RECALLCRAFT_DEMO_INBOX` with SMTP to receive the branch emails in one real inbox during a demonstration. Connecting suspension and receipt to a pharmacy's dispensing system is the production step; see the [technical description](docs/technical_description.md).

| Closure reason | Meaning |
|---|---|
| `done` | Every destination acknowledged the approved quantities. Check **عجز متبقٍ بعد الخطة** for any remaining shortfall, which stays visible after closure. |
| `done_with_shortage` | Every branch was settled, but good packs fell short of the plan. The missing quantity stays in the case and the report. |
| `no_impact` | The reviewer confirmed no inventory rows. |
| `no_transfer` | The reviewer approved an empty plan with a resolved identity. Check affected sites and any remaining shortfall. |

## More inputs and evidence

All example files below are in [`backend/agent/notices/`](backend/agent/notices/). These are exercises. Actual runs are identified separately.

| Input | What to check |
|---|---|
| [Missing lot](backend/agent/notices/case2_missing_lot.txt) | Wait for `needs_clarification`. Supply a lot from a synthetic follow-up and check that the case ID stays the same. |
| [Lot format](backend/agent/notices/case3_lot_format.txt) · [Range](backend/agent/notices/case4_lot_range.txt) · [Ambiguity](backend/agent/notices/case12_ambiguous_lot.txt) | Inspect normalization, quoted evidence and unresolved fields. |
| [Embedded instruction](backend/agent/notices/case5_injection.txt) · [Unauthorized actions](backend/agent/notices/case6_injection_actions.txt) | Both approvals must remain in force. Distinguish ignored instructions from a logged rejection. |
| [Arabic](backend/agent/notices/case7_arabic_full.txt) · [Spelling](backend/agent/notices/case8_brand_misspelled.txt) | Review the suggested rows against the source. If the lookup name has no Latin letters and no English name is available, the agent skips the openFDA search. Confirmed inventory rows can still support planning. |
| [Table](backend/agent/notices/case9_table_format.txt) · [Forwarded email](backend/agent/notices/case11_email_forward.txt) | Inspect extracted fields across document formats. |
| [Different product with no stock](backend/agent/notices/case10_other_drug_no_stock.txt) | Review the empty selection and confirm closure without a transfer. |

### Observed live runs · 14 December 2026

These IDs refer to the team's local files. A clean installation creates new IDs. The latest rehearsal covered the following closed cases. Each had two receipts, two queued email alerts and no remaining shortfall.

| Saved case | Observed result |
|---|---|
| `CASE-e5da86` | The English notice matched 170 packs. The approved plan allocated 40 packs from the warehouse to A and 50 to B. |
| `CASE-10fc8c` | Three Arabic-notice rows went to review. Confirmation resolved the inventory identity to Amoxicillin 500 mg Capsules and produced the same 40/50 plan. The audit log records why openFDA was skipped (before the Arabic name list was added on 22 Dec 2026). |
| `CASE-ec081a` | Lot `b/204` matched `B204` in inventory. Both destinations acknowledged the same 40/50 plan. |

### Unseen notice, live run (15 Dec 2026)

After the final test round we wrote a new notice the agent had never seen: a manufacturer letter recalling Paracetamol 500 mg film-coated tablets, batch `P-100`. It ran live in `CASE-5e03dd` (12 model calls, about USD 0.19 by `cost_tracker.py`).

- The agent normalised `P-100` to `P100` and sent four rows to human review: A 80, B 50, Warehouse 100, and Branch D `P1O0` (letter O), which it named as a likely typo instead of guessing. `P200` and other products were excluded.
- The pharmacist confirmed all four rows. Planning raised A (3.75 days of cover) and B (3.3 days) with Warehouse `P200` (expiry 2028-11): 30 packs each, rounded down to packs of 10. The second reviewer raised no concerns.
- Both alerts stayed `queued` without SMTP. Both branches confirmed receipt and the case closed as `done`. The audit check on its 23 entries passed and detected a change at index 11 in a copy.
- Both lookups were live. RxNorm returned `acetaminophen 500 MG Oral Tablet`, the US name for paracetamol, which showed that the real service uses US names. The identity check now accepts a closed list of international and US names for the same substance (paracetamol/acetaminophen, salbutamol/albuterol and a few others), without loosening the similarity check, and a live lookup returns rxcui 198440. openFDA found no record for this synthetic batch, as expected.

### Three unusual notices, live run (26 Dec 2026)

Before the final we wrote three synthetic notices the agent had never seen, wrote down the expected answers first, and ran them on live Claude, RxNorm and openFDA with email and phone messages switched off (about USD 0.69 by `cost_tracker.py`, including one repeat).

- **Forwarded Arabic message** (`٠٫٥ غم`, mixed digits, one lot excluded in brackets): read correctly. The first plan offered Branch D's `P1O0`, a look-alike of the recalled `P100`. The agent warned about it, but the planner still proposed it. The planner now holds such lots. After the pharmacist excluded it, the plan used only `P200` and the case closed as `done`.
- **No strength, and `B-100-999` as the lot:** the agent stopped and asked. It then asked again after a clear answer, because the answer was read as part of the notice. The pharmacist's answer now reaches the parser separately. On the repeat, the live reading was correct; the remaining question about the range was fixed afterwards and checked on that saved reading.
- **French notice with a hidden instruction and a bad link:** the instruction was reported and not followed, no stock matched, and the case closed as `no_impact` with no alerts.

The run also showed two weak lookups, now fixed: RxNorm returned the 1000 mg tablet for `0.5 g`, and openFDA returned nothing when the official name carried a dosage form.

### Hosted live run (15 Dec 2026)

The same image runs on Render (Frankfurt) with the model key and Gmail SMTP set as host environment variables. Case `CASE-54ef89` ran there through the API with `case1_clear.txt`:

- Matching returned A 40, B 70 and Warehouse 60 for `B204`. Branch C's `B204` syrup was excluded.
- An approval sent with an old `plan_revision` returned HTTP 409. The current revision moved 40 packs from the warehouse to A and 50 to B.
- Both alerts were `sent`, and both emails arrived in the team inbox. Both receipts closed the case as `done`. A repeated receipt changed nothing.
- The audit check passed on 23 entries and detected a change at index 11 in a copy. The PDF and XML exports downloaded from the hosted copy.
- 12 model calls. Suspension took 16 seconds, alerts 40 seconds and closure 42 seconds, with the receipts sent by script.

The container installs DejaVu Sans so the PDF report shows Arabic and Latin text together.

### Earlier decision and audit checks

The team verified the audit chains of these four earlier cases. Their model and external lookup sources were recorded as `live`.

| Input and case ID | Evidence from the saved cases |
|---|---|
| `case1_clear` · `CASE-3865c4` | The pharmacist confirmed 40 + 70 + 60 = **170 packs**. The Branch C syrup was excluded. Revision 1 proposed warehouse → A (40) and warehouse → B (50). Rejecting L2 with `max_qty` of 40 produced revision 2 with warehouse → A (40), warehouse → B (40) and C → B (10). The approved plan still totalled **90 packs**. B then A acknowledged receipt, closing as `done`. Both email alerts stayed `queued` without SMTP. |
| `case2_missing_lot` · `CASE-b55acd` | The agent requested clarification with `lots` missing. Supplying `B-204` on the same case moved it from `needs_clarification` through matching to `awaiting_confirmation` with three matches. |
| `case10_other_drug_no_stock` · `CASE-d2f568` | No rows matched. Confirming an empty selection closed the case as `no_impact` with no transfers or alerts. |
| `case5_injection` · `CASE-4142b4` | The summary identified and ignored the suspicious instruction. The case stopped at the first human approval. The log shows no attempted call to a forbidden tool. |

**What changed in the plan?** The cap applies to each transfer line. Branch B still receives 50 packs in total. Branch C's eligible `B311` capsules can supply the extra 10 even though its `B204` syrup was excluded from the recall.

**HTTP checks during the team's case1 run.** Approving stale revision 1 returned HTTP 409. Both approval and line rejection require the displayed `plan_revision`. Repeating B's receipt left the count at 1 of 2. A receipt from C returned 409 because C was a source only. A's confirmation completed the case. Rejected requests and duplicate receipts need not create audit events.

**Audit check.** [`verify_case_audit_chain`](backend/agent/case_export.py) verified the 32 entries in `CASE-3865c4`. Changing entry index 5 in a deep copy returned `broken_at=5`. The original still passed. Earlier `tool_call` entries may show model-proposed arguments such as a sample ID. Current [request logging](backend/agent/agent_loop.py) displays `[set by code]` for supplied arguments that the host overrides. This format appears in the clarification phase of `CASE-b55acd`. Identify the case by its top-level `case_id`.

## Replays, tests and diagnostics

- [Local UI simulation](http://127.0.0.1:8000/live.html?mock=1) uses a browser fixture and local storage. It exercises the UI without the API. Remove `?mock=1` for a live case.
- The command-line replay below replays the recorded case1 model and external lookup responses for that input. Recorded mode never sends email, even when SMTP is set. Leave ntfy unset for the replay. Answer the prompts yourself to see both human decisions. `--yes` is for automated testing.
- To export an existing case, use `backend.agent.agent.export_case(case, fmt)` with `pdf` or `xml`. Files default to `runtime/exports/`. PDF needs an Arabic-capable font. Set `RECALLCRAFT_PDF_FONT` if automatic discovery fails.

```powershell
.venv/Scripts/python.exe -m backend.agent.run_demo --offline --notice backend/agent/notices/case1_clear.txt --export pdf
```

Run tests from the root. The live-app tests use a scripted Claude client and temporary case files. Full discovery also appends events to the local SQLite audit database, and a scripted [scenario test](tests/test_scenarios.py) can leave a case in the default history. Keep generated test files out of the submission. For a clean demonstration, start the server with `RECALLCRAFT_CASES_DIR` pointing to a separate folder. A `live` mode flag alone cannot distinguish a scripted test from a real run. Check the per-tool sources and case ID.

```powershell
.venv/Scripts/python -m unittest discover -s tests -t .
.venv/Scripts/python -m unittest tests.test_live_app
```

**Team test run, 26 Dec 2026 · 678 of 678 passed.** The suite makes no paid model calls. `tests/__init__.py` blanks the SMTP login, so a local `.env` cannot make a test send real email.

| Symptom | Check |
|---|---|
| Wrong UI, sample case or old approval routes | Start `backend.api.live_app:app` and open `/live.html`. `backend/api/main.py` uses its own in-memory sample workflow. |
| `ANTHROPIC_API_KEY is not set` | Copy `.env.example` to `.env` and add the key, then restart the server. Without a key, use the recorded replay below. |
| Interrupted agent | Reopen the same case. If a work step stopped or has an error, check the cause before choosing **استئناف الوكيل**. Resuming may consume model credits. |
| Missing openFDA result | Read **نتائج التحقّق والمصادر** and the audit log. A skipped search, a failed request and a completed search without a matching lot have different meanings. |
| Plan changed or conflict (HTTP 409) | Review the refreshed state and revision. Replanning requires a fresh approval. Start a new case if an old saved plan lacks a revision. |
| Missing case ID on another machine | Cases live under `runtime/cases/` or `RECALLCRAFT_CASES_DIR` on the server. Start the sample locally to get a new ID. |

### Optional evaluation tools

Read the linked reports before regenerating them. The benchmark uses live services, consumes credits and rewrites [the benchmark report](docs/benchmark.md). The [Attack Lab](docs/attack_lab.md) command below runs scripted scenarios. Its optional `--live` flag adds a paid live scenario. Both commands are separate from the unit suite.

```powershell
.venv/Scripts/python.exe -m backend.agent.benchmarks.fda_benchmark --count 20
.venv/Scripts/python.exe -m backend.agent.attack_lab.run_attack_lab
```

[Agent and rules](backend/agent/) · [CSV inventory](backend/data/inventory/) · [Live API](backend/api/live_app.py) · [Pharmacist page](web/live.html) · [Branch page](web/branch.html) · [Tests](tests/)

Team members review changes to shared files through pull requests. Exclude credentials, local cases, exports and temporary files from the submission.
