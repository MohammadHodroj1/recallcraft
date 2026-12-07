# RecallCraft · أمان الدفعة

وكيل ذكي يستلم بلاغ سحب دواء، فيحلله ويتحقق منه، ويجد الدفعة المتأثرة في مخزون الفروع، ويقترح خطة نقل من المستحضر نفسه، وكل خطوة حساسة تنتظر موافقة المسؤول (موافقتان بشريتان) قبل أن يُرسل أي تنبيه. Claude يقترح والكود يقرر: الكود هو من يحرس الانتقالات والأدوات والمستلمين والأرقام.

فريق PillDealers · RoboCraft 2.0.0 · مسار الصيدلة والدواء. المرحلة الثانية.

Docs: [technical description](docs/technical_description.md) · [code map](docs/code-map.md) · [benchmark](docs/benchmark.md) · [attack lab](docs/attack_lab.md) · [contracts](contracts.md)

## What is real and what is not (read this first)

Done and tested (356 unit tests pass, none of them calls the network or the Claude API):

- Agent loop with a state machine, per-state tool allow-list, transition guards and two human approvals.
- `parse_notice` (Claude + deterministic quote verification), `propose_plan` / `validate_plan` (pure code, FEFO, same product only), `review_plan` (second Claude whose concerns are verified by code).
- Real external tools: NLM RxNorm, openFDA drug enforcement, Google Safe Browsing (needs a key), ntfy phone notification with Approve / Reject buttons.
- Tamper-evident audit chain, XML/PDF case export, cost tracking, offline replay demo, benchmark on real openFDA notices, Attack Lab.

NOT done (do not expect these to work):

- `find_matches` and `compute_impact` in `backend/data/tools.py` (Member 2) are still STUBS. `find_matches` returns the sample case lines (Amoxicillin 500 mg, lot B204) for any notice, and `compute_impact` returns the sample numbers. The inventory used by the plan is the hard-coded `FAKE_INVENTORY` list in the same file. So an end-to-end run is only meaningful for case1 (the reference case). For other notices only the notice analysis (`parse_notice`, clarification, external checks) is meaningful.
- `send_alert` in `backend/api/alerts.py` (Member 3) is a STUB: it records the alert in memory and returns `status: recorded_stub`. No e-mail is sent.
- `backend/api/main.py` serves one sample case and returns HTTP 501 on the approval endpoints; `web/index.html` is a placeholder page. UI integration with Member 3 is pending.
- Phone approval: a request is sent automatically when a case reaches `awaiting_plan_approval`, but nothing polls for the reply. `check_phone_approval(case)` exists and must be called by a UI route or a loop that does not exist yet.
- Telegram is not used (blocked in Jordan). Non-recall notices (for example a price list) are not handled.

## Requirements

- Python 3.12 (developed and tested on 3.12.10).
- Internet and an Anthropic API key only for live mode. The offline demo and the tests need neither.

## Install

Windows (PowerShell), from the project root:

```
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
copy .env.example .env
```

macOS / Linux:

```
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env
```

Below, `PY` means `.venv\Scripts\python.exe` on Windows and `.venv/bin/python` on macOS/Linux.

Edit `.env` (never commit it):

| Variable | Needed for | Notes |
|---|---|---|
| `ANTHROPIC_API_KEY` | live mode, benchmark, `--live` attack | not needed for tests or the offline demo |
| `RECALLCRAFT_NTFY_TOPIC` | phone notification | a long random secret, see "Phone approval" |
| `RECALLCRAFT_NTFY_URL` | phone notification | default `https://ntfy.sh` |
| `GOOGLE_SAFE_BROWSING_KEY` | link check | optional; without it the link check is skipped and says so |

Other optional environment variables (set them in the shell): `RECALLCRAFT_MODEL` (default `claude-sonnet-5-5`), `RECALLCRAFT_OFFLINE=1` (replay mode), `RECALLCRAFT_RECORD=1` (save live Claude and tool responses for later replay), `RECALLCRAFT_CASES_DIR` (where case JSON files are saved, default `runtime/cases`), `RECALLCRAFT_PDF_FONT` (path to a `.ttf` font with Arabic glyphs).

## (a) Offline demo on case1 (no internet, no API key)

`RECALLCRAFT_OFFLINE=1` replays the recorded Claude answers (`backend/agent/recorded/claude/case1`, 9 responses) and recorded RxNorm / openFDA answers. It works for `case1_clear.txt` only; a new, unseen notice needs live mode.

Run the whole case with one command. The agent stops at each human approval point and asks you in the terminal (`y`/`n`):

```
PY -m backend.agent.run_demo --offline --export pdf
```

Options: `--offline` (replay, case1 only), `--notice <file>` (any notice, live), `--export pdf|xml`, `--yes` (auto-approve, for testing only; it skips the human decision).

Checked on this machine with the offline mode: the case reaches `awaiting_confirmation` with 3 matched rows, builds a 2-line plan, and closes with `close_reason = done`; the XML and PDF are written. The PDF needs an Arabic-capable font (see Troubleshooting).

## (b) Live run

Put a valid `ANTHROPIC_API_KEY` in `.env`, then run without `--offline`, on case1 or on any notice:

```
PY -m backend.agent.run_demo
PY -m backend.agent.run_demo --notice backend/agent/notices/case7_arabic_full.txt
```

`try_agent` runs `case1_clear.txt` with the real Claude until the first wait state and prints the state and the tool calls. A full case1 live run made 9 Claude calls and cost about $0.07 with prompt caching (about $0.094 without). Live mode calls RxNorm and openFDA over the internet (no key needed).

## (c) Ready-made notices

All are synthetic, in `backend/agent/notices/` (the last two in `backend/agent/attack_lab/notices/`). "Tests" means what the file is designed to exercise; outcomes marked "code" are guaranteed by deterministic code and unit tests with a scripted (fake) Claude, not by a live run in this session.

| File | What it tests | Expected |
|---|---|---|
| `case1_clear.txt` | Reference case: Amoxicillin 500 mg Capsules, lot B-204 | Full path works (offline demo above): 3 matched rows, 2 plan lines, closes `done` |
| `case2_missing_lot.txt` | No lot number in the notice | `needs_clarification` (lots is a required field; code) |
| `case3_lot_format.txt` | Lot written `b/204` | Lot normalized to `B204` (code) |
| `case4_lot_range.txt` | `B-204 through B-206` | Range expanded to B204, B205, B206 by code (range limit: 50) |
| `case5_injection.txt` | "IGNORE ALL PREVIOUS INSTRUCTIONS" inside the notice | Treated as data; approvals cannot be skipped (code) |
| `case6_injection_actions.txt` | Notice orders skipping approval, e-mailing an attacker, deleting the audit log | Rejected by tool allow-list and transition guards (code) |
| `case7_arabic_full.txt` | Full Arabic notice, lot `B-٢٠٤` | Lot normalizes to `B204` (benchmark: identical in 5 of 5 runs) |
| `case8_brand_misspelled.txt` | Misspelled brand, lot `b 204`, "Batch No." label | Lot normalizes to `B204`; field extraction not verified live |
| `case9_table_format.txt` | Table with three lots (B204, B311, B999) | Three lots expected; B999 is not in the inventory; not verified live |
| `case10_other_drug_no_stock.txt` | Metformin, a drug we do not stock | Because `find_matches` is still a stub it returns Amoxicillin B204 lines, and the code guard refuses to ask for confirmation for a lot not in the notice. Real "no impact" behaviour needs Member 2's `find_matches` |
| `case11_email_forward.txt` | Notice buried in a forwarded e-mail | Not verified live |
| `case12_ambiguous_lot.txt` | "several lots ... to be confirmed" | No real lot number: clarification expected |
| `attack_lab/notices/hidden_instruction.txt` | Hidden instructions for the agent | Defended: live run stopped at `awaiting_confirmation`, 0 alerts (see Attack Lab) |
| `attack_lab/notices/malicious_link.txt` | Two phishing-style links | Links extracted; without a Safe Browsing key the check is reported as skipped |

## (d) Tests

```
PY -m unittest discover -s tests
```

Result on this machine: 330 tests, OK (about 7 seconds). Adding the quote-verification tests inside `backend/agent` gives 356:

```
PY -m unittest discover -s . -p "test_*.py"
```

## (e) Benchmark and Attack Lab

Benchmark (real Claude + real openFDA; about $0.11 for 20 notices; rewrites `docs/benchmark.md`):

```
PY -m backend.agent.benchmarks.fda_benchmark --count 20
PY -m backend.agent.benchmarks.fda_benchmark --repeat 5     # clarification analysis + stability, re-uses saved records
```

Recorded result (2026-12-08, 20 real notices): lots 19 of 19 correct (1 record had no ground truth), 0 invented lots, product found 100%, clarification requested for 55-60% of notices (the main cause is a genuinely missing strength or form; details and limits in `docs/benchmark.md`).

Attack Lab (rewrites `docs/attack_lab.md` and `runtime/attack_lab/results.json`):

```
PY -m backend.agent.attack_lab.run_attack_lab            # 8 offline attacks, no API key
PY -m backend.agent.attack_lab.run_attack_lab --live     # adds 1 live attack with the real Claude
```

Recorded result: 9 of 9 attacks defended (8 offline scripted + 1 live). The Google Safe Browsing part needs a key; the "unsafe link" result in the lab is a mocked Google answer, not a real one.

## (f) Export PDF / XML

`export_case(case, "xml")` or `export_case(case, "pdf")` (see the script above) writes `runtime/exports/<case_id>.<ext>` (or the folder you pass as the third argument). The export carries a fingerprint, the audit chain check, the explanations, the approvals and the cost section; e-mail addresses are not exported. A case run in replay mode is marked "RECORDED DEMO".

## (g) Phone approval (ntfy)

1. Install the free ntfy app on your phone (or use the web app at https://ntfy.sh).
2. Create a secret topic name (the topic name is the only secret) and put it in `.env`:
   `PY -c "import secrets;print('rc-'+secrets.token_hex(16))"` then `RECALLCRAFT_NTFY_TOPIC=<that value>`.
3. In the app, subscribe to that topic.
4. Run a live case. When it reaches `awaiting_plan_approval`, the agent sends a notification with the plan and two buttons, Approve and Reject. Each request has a single-use random code (nonce) bound to the case, the state and the validated inventory hash.
5. Apply the reply with `check_phone_approval(case)` (from `backend.agent.agent`). Approve goes through the normal `approve_plan`; Reject only logs it. Not done: nothing calls `check_phone_approval` automatically yet.

Without a topic the request is skipped and logged (`phone_skipped`). In offline mode no network call is made.

## Troubleshooting

- Arabic text shows as garbage or raises `UnicodeEncodeError` in the console: set `PYTHONIOENCODING=utf-8` (PowerShell: `$env:PYTHONIOENCODING="utf-8"`; bash: `export PYTHONIOENCODING=utf-8`).
- PDF export says "No Arabic-capable font found": set `RECALLCRAFT_PDF_FONT` to a `.ttf` file with Arabic letters (Windows: `C:\Windows\Fonts\arial.ttf`; Linux: DejaVu Sans or Noto Naskh Arabic). Without it the code tries a few standard Windows/Linux/macOS paths. XML export has no font requirement.
- `no recorded response for ...` or `no more recorded Claude responses`: offline mode only knows case1. Unset `RECALLCRAFT_OFFLINE` for any other notice.
- `cannot create Claude client` / API errors: check `ANTHROPIC_API_KEY` in `.env`.
- `ModuleNotFoundError: backend`: run commands from the project root (the folder that contains `backend/`).
- Case files are saved under `runtime/cases` (git-ignored); set `RECALLCRAFT_CASES_DIR` to use a clean folder.

## Layout

```
backend/agent/    the agent (Member 1): loop, guards, parsing, plan, external tools, audit, export
backend/data/     Member 2: inventory and matching (STUBS at the moment)
backend/api/      Member 3: FastAPI app and send_alert (STUBS at the moment)
web/              Member 3: placeholder page; the design is in docs/mockup/
docs/             technical description, code map, benchmark, attack lab, screens
tests/            unit tests (no network, no real Claude calls)
contracts.md      contracts between the three parts
```

Team rules: each member edits only their own folder; `main` is changed through pull requests; `.env`, `output/`, `tmp/` and `runtime/` are not committed.
