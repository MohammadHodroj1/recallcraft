# Member 3 Delivery Plan — RecallCraft Phase 2

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Convert all Member 3 stubs to real, working tools before 6 Dec 2026: real `send_alert` (Gmail SMTP + dashboard), working approval API endpoints (no more 501), a real UI with both approvals, a "time to safety" counter and a received-link that updates the screen, plus the data-source statement, two-page tech doc, README test case, and a ≤10-minute video — ready for the 8 Dec full-path demo and 14 Dec submission.

**Architecture:** Member 3 owns the API layer (`backend/api/`) and the frontend (`web/`). Member 1 supplies real `parse_notice`/`propose_plan`/`validate_plan`; Member 2 supplies real `find_matches`/`compute_impact`/`log_event`/`inventory_snapshot_hash` backed by SQLite. Member 3's code consumes those through the existing `TOOL_FUNCTIONS` contract in `backend/agent/agent.py` and the FastAPI app in `backend/api/main.py`. Email goes through Python `smtplib` using a Gmail App Password stored only in `.env` (never in code, never on GitHub). Dashboard alerts are stored in-memory (append-only list, matching the `log_event` pattern) and exposed to the UI via JSON.

**Tech Stack:** Python 3, FastAPI, `smtplib` (stdlib), `python-dotenv`, `fastapi.testclient` + `unittest`, vanilla HTML/JS (the `web/index.html` page), Gmail SMTP with App Password.

**Spec:** `contracts.md` (sections 1–3), `README.md`, `docs/screens.md`, `docs/mockup/recallcraft_screens.html`, `backend/shared_sample/sample_case.json`.

## Global Constraints

- No real key in code or on GitHub — `.env` only, and `.env` is in `.gitignore`.
- `channel=email` sends via SMTP; `channel=dashboard` shows the alert in the UI.
- Approval endpoints (`confirm-lines`, `approve-plan`, `reject-line`, `tasks/{id}/confirm`, `POST /cases`) must work — no more 501.
- UI follows the agreed design in `docs/mockup/recallcraft_screens.html`; both approvals must be clearly visible (the video must show an approval point).
- Data is synthetic; a data-source statement is a mandatory component.
- Inventory must be diverse (multiple drugs, batches, branches) because the judge will give a new alert we haven't seen.
- Video ≤ 10 minutes, real screen recording, must show an approval.
- Six mandatory components: working model · repo with committee access · README with test case · two-page tech doc (with monthly cost and what we honestly haven't finished) · data-source statement · video ≤ 10 minutes.
- Deadlines: 6 Dec all tools real · 8 Dec full path from alert to email · 14 Dec submission (official 15 Dec, buffer day).

## Review Focus

1. **New unseen alert (judge, 16–17 Dec):** `find_matches`/`compute_impact` are Member 2's code, but Member 3's API/UI must not hard-code CASE-001 — any `case_id` from `GET /cases/{id}` must flow through approval → email.
2. **SMTP failure / no internet:** `send_alert` must not crash the whole path; dashboard channel must still work when email cannot send (contingency for net outage).
3. **Lot look-alike `B2O4` (letter O) vs `B204` (zero):** decision `review`, reason "حرف O مكان صفر" — Member 2's matching rule; UI must display `review` rows clearly in Approval 1.
4. **`dispensed_before_stop` (dispensed before stop, in the contract):** part of `compute_impact` input; must appear in impact rows.
5. **Rejected plan line returns to `planning` with a new constraint:** `reject-line` → `constraints[]` → `propose_plan` again; UI must show the reject reason and allow re-planning.

## File Map

- Modify: `backend/api/alerts.py` — real `send_alert` (SMTP email + dashboard storage).
- Modify: `backend/api/main.py` — working `POST /cases`, `confirm-lines`, `approve-plan`, `reject-line`, `tasks/{id}/confirm`; case state machine persistence.
- Modify: `web/index.html` — real UI: case page, Approval 1 (confirm lines), Approval 2 (approve/reject plan lines), impact view, audit log, "time to safety" counter, received-link button that updates the screen.
- Modify: `contracts.md` — Section 3 (API endpoints and case states) written by Member 3, approved by team.
- Modify: `.env.example` — add SMTP variables (`SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASS`, `ALERT_FROM`, `ALERT_TO`).
- Modify: `tests/test_api.py` — tests for the new approval endpoints (no 501).
- Create: `docs/superpowers/plans/data-source-statement.md` — data source statement (mandatory component).
- Create: `docs/tech-doc.md` — two-page technical document (monthly cost + what we haven't finished).
- Create: video (≤ 10 min, screen recording, shows an approval) — published/submitted per competition rules.
- Modify: `README.md` — run instructions, test case, and Member 3 delivery notes.

---

### Task 1: Real `send_alert` (SMTP email + dashboard)

**Files:**
- Modify: `backend/api/alerts.py`
- Create: `tests/test_alerts.py`

**Interfaces:**
- Consumes: none new (uses existing `send_alert(to, subject, body, case_id, channel)` signature).
- Produces: `{"alert_id": ..., "status": "sent" | "queued"}`; email sent via Gmail SMTP when `channel=email`; dashboard alerts stored in an append-only `SENT_ALERTS` list exposed for the UI.

- [ ] **Step 1: Write the failing test**

```python
def test_send_alert_email_status(self):
    r = send_alert("branch_a@example.com", "Recall alert", "Body", "CASE-001", "email")
    self.assertEqual(set(r), {"alert_id", "status"})
    self.assertIn(r["status"], {"sent", "queued"})

def test_send_alert_dashboard(self):
    r = send_alert("branch_a@example.com", "Recall alert", "Body", "CASE-001", "dashboard")
    self.assertEqual(r["status"], "queued")

def test_send_alert_bad_channel_raises(self):
    with self.assertRaises(ValueError):
        send_alert("x", "s", "b", "CASE-001", "sms")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests/test_alerts.py -v`
Expected: FAIL — `status` is `recorded_stub` for both channels; `sms` branch may not raise.

- [ ] **Step 3: Implement `send_alert`**

Read SMTP settings from `os.environ` / `python-dotenv` (`.env`). If `SMTP_USER`/`SMTP_PASS` are missing, email status = `queued` (do not crash). `channel=email` → `smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT)`, `login`, `sendmail`; on success status = `sent`, on failure status = `queued` (error logged, not raised). `channel=dashboard` → append to `SENT_ALERTS`, status = `queued`.

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m unittest tests/test_alerts.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/api/alerts.py tests/test_alerts.py
git commit -m "feat(member3): real send_alert via SMTP + dashboard queue"
```

---

### Task 2: Working approval API endpoints

**Files:**
- Modify: `backend/api/main.py`
- Modify: `tests/test_api.py`

**Interfaces:**
- Consumes: case state from `load_sample_case()` (initially) and Member 1/Member 2 tool functions via `backend.agent.agent.call_tool` / `TOOL_FUNCTIONS`.
- Produces: JSON case objects with `state` transitions per README (`matching` → `awaiting_confirmation` → `planning` → `awaiting_plan_approval` → `executing` → `awaiting_receipt` → `closed`), and alerts/tasks arrays.

- [ ] **Step 1: Write the failing test**

```python
def test_confirm_lines_moves_to_planning(self):
    r = self.client.post("/cases/CASE-001/confirm-lines")
    self.assertEqual(r.status_code, 200)
    self.assertEqual(r.json()["state"], "planning")

def test_approve_plan_moves_to_executing(self):
    self.client.post("/cases/CASE-001/confirm-lines")
    r = self.client.post("/cases/CASE-001/approve-plan")
    self.assertEqual(r.status_code, 200)
    self.assertEqual(r.json()["state"], "executing")

def test_reject_line_returns_to_planning(self):
    r = self.client.post("/cases/CASE-001/reject-line", json={"line_id": "L1", "reason": "test"})
    self.assertEqual(r.status_code, 200)
    self.assertEqual(r.json()["state"], "planning")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests/test_api.py -v`
Expected: FAIL — all five endpoints return 501.

- [ ] **Step 3: Implement the five endpoints**

`POST /cases` → create a new case (state `matching`), return 201 with case.
`POST /cases/{id}/confirm-lines` → validate confirmed lines, transition to `planning` (or `closed`/`no_impact` if none confirmed).
`POST /cases/{id}/approve-plan` → approve all lines → `executing`; single line approval updates `approval` field.
`POST /cases/{id}/reject-line` → add reason to constraints, transition to `planning`.
`POST /tasks/{id}/confirm` → mark task confirmed; when all branches confirm → `closed`/`done`.

Use `log_event` for every transition and `inventory_snapshot_hash` check before executing (Member 2's tools).

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m unittest tests/test_api.py -v`
Expected: PASS; no endpoint returns 501.

- [ ] **Step 5: Commit**

```bash
git add backend/api/main.py tests/test_api.py
git commit -m "feat(member3): working approval API endpoints, no more 501"
```

---

### Task 3: Real UI with both approvals, counter, and received-link

**Files:**
- Modify: `web/index.html` (replace the placeholder page; keep RTL Arabic, dark theme from mockup)
- Optional: `web/app.js` / inline script for fetch logic

**Interfaces:**
- Consumes: `GET /cases/{id}`, `POST /cases/{id}/confirm-lines`, `POST /cases/{id}/approve-plan`, `POST /cases/{id}/reject-line`, `POST /tasks/{id}/confirm`.
- Produces: rendered case page with Approval 1 (matched/review/excluded rows with evidence), Approval 2 (plan lines with approve/reject), KPI cards, audit log, "time to safety" counter, and a "استلمت" (received) button per branch that calls `POST /tasks/{id}/confirm` and refreshes the screen.

- [ ] **Step 1: Write the failing test (browser smoke)**

Manual check: open `http://127.0.0.1:8000/` after starting uvicorn; page shows case ID, state, product, lot.

- [ ] **Step 2: Verify the placeholder fails**

Run: `.venv\Scripts\python.exe -m uvicorn backend.api.main:app --reload` then open the page.
Expected: placeholder text only ("صفحة مؤقتة").

- [ ] **Step 3: Implement the UI**

Single HTML page (internal CSS/JS, RTL). Fetch `GET /cases/CASE-001` on load. Render:
- Top bar: case ID, product, class, state badge.
- KPI cards: affected sites, suspended boxes, branches below threshold, lowest days of cover.
- Approval 1 panel (when `state == awaiting_confirmation`): rows grouped by `decision`, evidence badges, "تأكيد الأسطر وتعليق الدفعة" button → `POST /cases/{id}/confirm-lines`.
- Approval 2 panel (when `state == awaiting_plan_approval`): plan lines, valid/invalid badges, approve/reject per line → `POST /cases/{id}/approve-plan` or `/reject-line`.
- Impact panel (from `planning` onward): `impact[]` rows with `days_cover`, `below_threshold` color, `dispensed_before_stop`, `shortage_date`.
- "الوقت للأمان" counter: lowest `coverage_after[].days_cover_after` converted to days/hours, updated on refresh.
- "استلمت" button per branch (in `awaiting_receipt`): calls `POST /tasks/{id}/confirm`, then refetches and updates task status on screen.
- Audit log panel: `audit[]` rows, newest at bottom, read-only.

- [ ] **Step 4: Verify the UI works**

Run uvicorn, click through Approval 1 → Approval 2 → executing → awaiting_receipt → confirm receipt → closed. Confirm the screen updates after each action without reload.

- [ ] **Step 5: Commit**

```bash
git add web/index.html
git commit -m "feat(member3): real UI with both approvals, counter, and received-link"
```

---

### Task 4: Contracts Section 3 (Member 3 API contract)

**Files:**
- Modify: `contracts.md` — Section 3.

**Interfaces:**
- Produces: written Section 3 listing endpoints (`GET /cases`, `GET /cases/{id}`, `POST /cases`, `POST /cases/{id}/confirm-lines`, `POST /cases/{id}/approve-plan`, `POST /cases/{id}/reject-line`, `POST /tasks/{id}/confirm`), request/response shapes, and state transitions; agreed with Members 1 and 2.

- [ ] **Step 1: Draft Section 3**

Based on `docs/screens.md` and README states; include `line_id`/`reason` for reject-line, `alerts[]`/`tasks[]` shapes for the executing screen.

- [ ] **Step 2: Team agreement**

Announce the change to the team the same day (per README rule); Members 1 and 2 confirm their tools produce the shapes Section 3 expects.

- [ ] **Step 3: Commit**

```bash
git add contracts.md
git commit -m "docs(member3): contracts Section 3 API and case states"
```

---

### Task 5: Environment example and data-source statement

**Files:**
- Modify: `.env.example` — add SMTP vars (no real values).
- Create: `docs/superpowers/plans/data-source-statement.md`.

**Interfaces:**
- `.env.example`: `ANTHROPIC_API_KEY=`, `SMTP_HOST=`, `SMTP_PORT=465`, `SMTP_USER=`, `SMTP_PASS=`, `ALERT_FROM=`, `ALERT_TO=`.
- Data-source statement: states all data is synthetic (case, inventory, branches, demand), generated for the competition; lists which files are synthetic vs real code.

- [ ] **Step 1: Update `.env.example`**

Add commented SMTP variables with placeholders; note App Password goes in `.env` only.

- [ ] **Step 2: Write data-source statement**

One page: synthetic data sources, no real patient data, no real pharmacy systems, lot format normalization rule (`B-204 = B204`), `B2O4` → `review` rule.

- [ ] **Step 3: Commit**

```bash
git add .env.example docs/superpowers/plans/data-source-statement.md
git commit -m "feat(member3): env example and data-source statement"
```

---

### Task 6: Two-page technical document

**Files:**
- Create: `docs/tech-doc.md`.

**Interfaces:**
- Produces: two-page document covering architecture, Member 3 components (API, UI, email), monthly cost estimate (Gmail free tier, FastAPI/uvicorn on a small instance or Render free tier, domain), and an honest "what we haven't finished" section.

- [ ] **Step 1: Write the tech doc**

Include: stack, endpoints, email flow (SMTP + dashboard fallback), UI screens, cost breakdown, unfinished items (per README "مؤجل لضيق الوقت" list: n8n, SMS, OCR, mobile app, multi-alert merge, etc.).

- [ ] **Step 2: Commit**

```bash
git add docs/tech-doc.md
git commit -m "docs(member3): two-page technical document with cost and gaps"
```

---

### Task 7: Full-path demo (alert → email) and video

**Files:**
- Video file (≤ 10 min, screen recording).

**Interfaces:**
- Consumes: the complete working path (Member 1 + Member 2 real tools + Member 3 API + UI).
- Produces: a video showing a new alert → parse → match → impact → Approval 1 → Approval 2 → email sent (dashboard shown too) → execution → receipt → closed.

- [ ] **Step 1: End-to-end check**

Run all tests: `python -m unittest discover -s . -p "test_*.py"`. Start uvicorn, walk the full path in the UI.

- [ ] **Step 2: Record the video**

Screen recording in Arabic, ≤ 10 minutes, showing both approval points clearly and the email/dashboard alert.

- [ ] **Step 3: Commit/push and prepare submission**

Push `main` with all Member 3 work; ensure `.env` is not committed; prepare repo access for the committee.

- [ ] **Step 4: Commit**

```bash
git add -A . :! .env
git commit -m "feat(member3): full path demo ready, video recorded"
```

---

## Self-Review

1. **Spec coverage:** Every phase-2 requirement from the messages and README maps to a task: real tools (Task 1, Task 2), real email (Task 1), working approvals (Task 2), UI with both approvals (Task 3), "time to safety" counter + received-link (Task 3), contracts Section 3 (Task 4), env + data-source statement (Task 5), tech doc (Task 6), video (Task 7). Gaps: none identified.
2. **Step scan:** Each step lets one person write exactly one reasonable thing; no step is "TBD" or "handle edge cases."
3. **Type consistency:** `send_alert(to, subject, body, case_id, channel)` signature kept; `alert_id`/`status` shape kept; API responses match `sample_case.json` shapes (`alerts[]`, `tasks[]`, `state`).
4. **Review Focus:** all five failure modes from the spec are addressed: unseen alert (API takes any `case_id`), SMTP failure (queued fallback, dashboard still works), `B2O4`/`B204` review rule (UI shows `review` rows), `dispensed_before_stop` (impact rows), reject-line → planning with constraint (API + UI).
5. **Proportion:** plan is concise relative to the spec; code blocks are only tests and signatures, not transcripts.

---

**Plan complete and saved to `docs/superpowers/plans/2026-12-03-member3-delivery.md`. Please review the plan. Does it capture what you want, and which execution approach should we use?**

- **Subagent-driven** — A fresh subagent implements each task and a fresh reviewer checks it before the next starts, then a whole-branch review at the end. Most thorough; costs a fresh context per task and per review.
- **Native** — I implement every task myself in this session, then one fresh reviewer on the most capable model checks the whole branch. Cheapest and fastest; no independent review until the end.

Given the tight 6 Dec deadline and the heavily interdependent interfaces (API ↔ UI ↔ Member 1/2 tools), I recommend **Native** so we can keep the whole path in one context and finish before the deadline.