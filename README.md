# RecallCraft · أمان الدفعة

فريق **PillDealers** · مسابقة RoboCraft 2.0.0 · المرحلة الثانية · مسار الصيدلة والدواء

ابدأ من [لوحة الصيدلي](http://127.0.0.1:8000/live.html) بعد تشغيل الخادم. اختر **بلاغ مكتمل**، راجع الصفوف المتأثرة ثم اعتمد خطة النقل. افتح مهمة كل فرع على حدة لتسجيل استلام البديل ومتابعة الإغلاق.

**Hosted copy:** [recallcraft-3v47.onrender.com/live.html](https://recallcraft-3v47.onrender.com/live.html) runs the same code with the team's model key and email, so a new notice there spends team credit, and anyone with a branch link can confirm that branch's receipt. The [simulation](https://recallcraft-3v47.onrender.com/live.html?mock=1) is free.

**No API key?** Everything except a new live notice works without one: open the [browser simulation](http://127.0.0.1:8000/live.html?mock=1), or run the [recorded replay](#replays-tests-and-diagnostics) of a real case from notice to closure with a PDF report. A new notice needs `ANTHROPIC_API_KEY` in `.env`; without it the case stops with a message that says how to set it.

[Screen guide](docs/screens.md) · [Code map](docs/code-map.md) · [Technical description](docs/technical_description.md) ([2-page PDF](docs/technical_description.pdf)) · [Data sources](docs/superpowers/plans/data-source-statement.md) · [Benchmark](docs/benchmark.md) · [Attack Lab](docs/attack_lab.md) · [Phase 2 guide](https://robocraft.ras-ju.com/ar/guide)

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
| `RECALLCRAFT_NTFY_TOPIC`, `RECALLCRAFT_NTFY_URL` | Optional phone notifications. The current web app does not poll phone replies. |
| `GOOGLE_SAFE_BROWSING_KEY` | Optional URL reputation check, skipped when the key or links are absent. |

Leave `RECALLCRAFT_OFFLINE` and `RECALLCRAFT_RECORD` unset for ordinary live runs. The default model is `claude-sonnet-5-5` in [notice_parser.py](backend/agent/notice_parser.py). `RECALLCRAFT_MODEL` can override it. The bundled cost table covers only its listed model.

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

Keep one server worker because case locks and the busy set live in the process. Use a trusted local machine. The branch link identifies a case and site without authenticating the person opening it. The landing page's sample modal is illustrative. Use `live.html` for case data. The legacy `dashboard.html` and `backend/api/main.py` are separate from the live workflow.

### Run in a container (hosting)

The `Dockerfile` runs the same server with one worker and installs an Arabic font for the PDF report. It listens on `$PORT` (default 8000). `.dockerignore` keeps `.env` out of the image, so set the keys from the **Configure locally** table as environment variables on the host instead.

```sh
docker build -t recallcraft .
docker run --env-file .env -p 8000:8000 recallcraft
```

A hosted copy has the same limits as a local one: anyone with the address can start cases on the configured Claude key and confirm branch receipts, and cases are kept only until the container restarts.

## First run for a reviewer

Use [`case1_clear.txt`](backend/agent/notices/case1_clear.txt) from the [notice folder](backend/agent/notices/). The **بلاغ مكتمل** button loads its text. Paste a different synthetic notice to exercise the live agent on a new input.

1. Click **ابدأ تحليل البلاغ**. Keep the case ID. The page polls for saved results. Open **سجل القضية** for the actual tool sequence and **نتائج التحقّق والمصادر** for supporting evidence.
2. Review the suspension decision. With the supplied CSVs, lot `B-204` matches `B204` for Amoxicillin 500 mg capsules in Branch A (40 packs), Branch B (70) and the warehouse (60). Open the excluded rows to see why Branch C's 30 packs of 250 mg syrup do not belong in the **170**. Resolve any `review` row explicitly. Confirm only the intended rows. Suspension is recorded inside the case.
3. Inspect **خطة نقل البديل**. The confirmed rows must agree on product, strength and form. The agent uses that inventory identity (`confirmed_identity`) for impact, planning and validation, preserving the original notice. Conflicting rows return the case to clarification. In the reference run, `B311` supplied 40 packs to A and 50 to B. Reject the 50-pack line with a per-line cap of 40 to compare revisions, sources and any uncovered quantity. Review the new plan before approving it.
4. Approve the displayed revision. Open **فتح مهمة الفرع** for each distinct destination. Each [branch page](web/branch.html) shows that site's replacement lines. In the synthetic exercise, acknowledge the simulated receipt, then click **تأكيد استلام البديل**. Watch the pharmacist view update after each confirmation. Repeating the same site does not increase the count.
5. Reopen the saved case and expand **سجل القضية**. **فحص سلامة السجل** checks the original, a modified copy in memory, then the original again. Download the PDF or XML report here. Inspect `GET /api/cases/{case_id}` for `plan_revision`, `uncovered`, `alerts`, `received_sites`, `close_reason` and `audit_chain`. The local case file persists across server restarts.

**What the action proves.** The workflow creates branch tasks from the approved plan and records acknowledgements in the case. It does not move physical stock, write to a dispensing system or certify that a branch actually isolated a lot. Email without working SMTP stays `queued`. SMTP acceptance is `sent`. Set `RECALLCRAFT_DEMO_INBOX` with SMTP to receive the branch emails in a real inbox. Neither status proves delivery. There is no automatic queue retry worker.

| Closure reason | Meaning |
|---|---|
| `done` | Every destination acknowledged the approved quantities. Check **عجز متبقٍ بعد الخطة** for any remaining shortfall, which stays visible after closure. |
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
| `CASE-10fc8c` | Three Arabic-notice rows went to review. Confirmation resolved the inventory identity to Amoxicillin 500 mg Capsules and produced the same 40/50 plan. The audit log records why openFDA was skipped. |
| `CASE-ec081a` | Lot `b/204` matched `B204` in inventory. Both destinations acknowledged the same 40/50 plan. |

### Unseen notice, live run (15 Dec 2026)

After the final test round we wrote a new notice the agent had never seen: a manufacturer letter recalling Paracetamol 500 mg film-coated tablets, batch `P-100`. It ran live in `CASE-5e03dd` (12 model calls, about USD 0.19 by `cost_tracker.py`).

- The agent normalised `P-100` to `P100` and sent four rows to human review: A 80, B 50, Warehouse 100, and Branch D `P1O0` (letter O), which it named as a likely typo instead of guessing. `P200` and other products were excluded.
- The pharmacist confirmed all four rows. Planning raised A (3.75 days of cover) and B (3.3 days) with Warehouse `P200` (expiry 2028-11): 30 packs each, rounded down to packs of 10. The second reviewer raised no concerns.
- Both alerts stayed `queued` without SMTP. Both branches confirmed receipt and the case closed as `done`. The audit check on its 23 entries passed and detected a change at index 11 in a copy.
- RxNorm returned `acetaminophen 500 MG Oral Tablet`, the US name for paracetamol, and the name check wrongly rejected it. We fixed this afterwards with a short closed list of international and US names for the same substance (paracetamol/acetaminophen, salbutamol/albuterol and a few others). A live lookup now returns rxcui 198440. openFDA found no record for this synthetic batch. Both lookups were live.

### Hosted live run (15 Dec 2026)

The same image runs on Render (Frankfurt) with the model key and Gmail SMTP set as host environment variables. Case `CASE-54ef89` ran there through the API with `case1_clear.txt`:

- Matching returned A 40, B 70 and Warehouse 60 for `B204`. Branch C's `B204` syrup was excluded.
- An approval sent with an old `plan_revision` returned HTTP 409. The current revision moved 40 packs from the warehouse to A and 50 to B.
- Both alerts were `sent`, and both emails arrived in the team inbox. Both receipts closed the case as `done`. A repeated receipt changed nothing.
- The audit check passed on 23 entries and detected a change at index 11 in a copy. The PDF and XML exports downloaded from the hosted copy.
- 12 model calls. Suspension took 16 seconds, alerts 40 seconds and closure 42 seconds, with the receipts sent by script.

An earlier hosted run found that the first container font had no Latin letters, so PDF reports lost case IDs and English labels. The Dockerfile now installs DejaVu Sans, which covers both scripts.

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

- [Local UI simulation](http://127.0.0.1:8000/live.html?mock=1) uses a fixed browser fixture, limited scenarios and local storage. It exercises the UI without the API. Remove `?mock=1` for a live case.
- The command-line replay below uses the recorded case1 model and external lookup responses. It is limited to that input. Leave SMTP and ntfy unset for the replay. Answer the prompts yourself to see both human decisions. `--yes` is for automated testing.
- To export an existing case, use `backend.agent.agent.export_case(case, fmt)` with `pdf` or `xml`. Files default to `runtime/exports/`. PDF needs an Arabic-capable font. Set `RECALLCRAFT_PDF_FONT` if automatic discovery fails.

```powershell
.venv/Scripts/python.exe -m backend.agent.run_demo --offline --notice backend/agent/notices/case1_clear.txt --export pdf
```

Run tests from the root with `RECALLCRAFT_OFFLINE` unset. The live-app tests use a scripted Claude client and temporary case files. Full discovery also appends events to the local SQLite audit database, and a scripted [scenario test](tests/test_scenarios.py) can leave a case in the default history. Keep generated test files out of the submission. For a clean demonstration, start the server with `RECALLCRAFT_CASES_DIR` pointing to a separate folder. A `live` mode flag alone cannot distinguish a scripted test from a real run. Check the per-tool sources and case ID.

```powershell
.venv/Scripts/python -m unittest discover -s tests -t .
.venv/Scripts/python -m unittest tests.test_live_app
```

**Team test run · 404 of 404 passed**, also from a clean copy with only `requirements.txt` installed, no `.env` and no keys set. The suite makes no paid model calls.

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
