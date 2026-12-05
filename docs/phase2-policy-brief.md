# Phase 2 brief: policy layer v1 (v2, 2026-10-28)

Changes from v1 are the answers to the brief review of 2026-10-28; they are marked **(v2)**.

## Goal
Each company's billing rules live as versioned data, enforced by code. Phase 3 (invoices, POs, payments) calls this layer for every date, limit and amount. Agents never calculate; they read results from here. There are no invoice, PO or payment features in this phase.

## Step 0: inspect, plan, wait for approval
- New branch `phase2-policy` from `main`, **after the ui-v2 PR has merged**.
- Report the plan file by file and wait for approval.
- After every step: the full PostgreSQL suite, plus the frontend build, lint and type-check.
- Update the Tracker (P2-01 … P2-11) as we go.

## Facts from Kalven (inputs)
- **Pay-when-paid:** no. Payment is due on net terms regardless of upstream payment.
- **Submission deadline:** none by default. Some clients have one (under 1 month, or 2–3 months), and receivables can be carried forward. A per-client deadline is optional.
- **Raising an invoice:** only after its billing period has ended. **(v2)** The earliest invoice date is the period end + 1 day.
- **Invoice date:** the day the invoice is submitted. Never future, never backdated.
- **Rejection causes:** invoice hours ≠ approved timesheet hours (short billing or over billing); invoice date not today.
- **Invoice contents:** both legal names and addresses, a unique invoice number, invoice date, due date, PO number, rate, regular and overtime hours as separate lines, and the total. Bank details are optional per company.
- **(v2) Due date:**
  - Terms counted from the invoice date: due date = invoice date + net days.
  - Terms counted from receipt: the invoice shows "Net N from receipt", and the due date is set once the receipt date is known. **Receipt date = the day the client received the invoice.**
- **Overtime:** a weekly threshold (e.g. 40 h) and a multiplier (e.g. 1.5). Whether overtime is billable, and whether holidays and time off are billable, vary by client.
- **POs** carry the bill-to (client) address, vendor address, rate, start date and net terms, plus number, end date and cap. There are no real POs yet, so dummy POs are used.
- **Approvals** arrive by email, signed timesheet, or vendor portal (e.g. Beeline).
- **Vendor chains:** the bill-to party may be a prime vendor, not the end client.

## 1. Foundations
- **Parties:**
  - Columns: `id`, `company_id`, `name`, `type` (`client` / `prime_vendor` / `sub_vendor` / `end_client_reference`), `legal_name`, `address`.
  - **(v2)** An optional `parent_party_id` links vendor chains; the chain logic comes in Phase 3.
  - Row-level security like every company table.
- **(v2) Assignments (minimal):**
  - Employee ↔ party, with start and end dates.
  - One person may have overlapping assignments (two clients at once).
  - Time entries are linked to assignments in Phase 3.
  - Row-level security.
- **(v2) Time entry type:** `work` / `holiday` / `time_off`, default `work`. Billing overtime counts only `work` hours. Calendars come in Phase 3 (the client's calendar for billing, the company's for pay).
- **(v2) Company time zone:** `companies.time_zone`, editable on the Company page. Kalven = `America/Chicago`. All policy dates use it.

## 2. Policy schema v1
Each field has a type, a default, and the levels where it may be set.

**Payment**
| Field | Type and default | Levels |
|---|---|---|
| `payment_terms_days` | int, default 30 | company, party |
| `terms_counted_from` | `invoice_date` \| `receipt_date`, default `invoice_date` | company, party |
| `pay_when_paid` | bool, default false | company, party |

**Invoicing**
| Field | Type and default | Levels |
|---|---|---|
| `invoice_frequency` | `weekly` \| `biweekly` \| `semi_monthly` \| `monthly`, default `monthly` | party |
| **(v2)** `period_anchor_date` | date; required for `biweekly` | party |
| `submission_window_days` | int or null, default null (no deadline) | party |
| `missed_window_effect` | `none` \| `void`, default `none` | party |
| `require_timesheet_attachment` | bool, default false. Attach the timesheet to the **invoice**; today's attachment-on-submission rule stays. | party |
| `submission_channel` | `email` \| `portal`, plus `portal_name` | party |
| `invoice_number_format` | prefix + yearly sequence, unique per company, default `INV-{YYYY}-{seq}`. **(v2)** Stored and validated now; number allocation comes in Phase 3. | company |
| `show_bank_details` | bool, default false | company, party |
| `dispute_window_days` | int or null | party |

**Purchase orders**
| Field | Type and default | Levels |
|---|---|---|
| `po_required` | bool, default true | company, party |
| `po_cap_type` | `hours` \| `amount` \| `both` | party, assignment |
| `overrun_behavior` | `hold_for_amendment` \| `block`, default `hold_for_amendment` | company, party |

**Time and rates**
| Field | Type and default | Levels |
|---|---|---|
| `overtime_weekly_threshold_hours` | default 40 | company, party |
| `overtime_billable` | bool, default true | party, assignment |
| `overtime_multiplier` | decimal, default 1.5 | party, assignment |
| `holidays_billable` | bool, default false | party |
| `time_off_billable` | bool, default false | party |

**Approvals**
| Field | Type and default | Levels |
|---|---|---|
| `approval_channel` | `email` \| `signed_timesheet` \| `portal` \| `mixed` | party |
| `authorised_approvers` | list of names, emails or roles | party |
| `approval_due_rule` | text (e.g. "Monday after week end") | party |

**Expenses**
| Field | Type and default | Levels |
|---|---|---|
| `expenses_billable` | `yes` \| `no` \| `some`, default `no` | party |
| `billable_expense_categories` | list. **(v2)** The receipts' existing categories. | party |
| `receipt_required_above` | money, default 0 | company |
| `expense_markup_pct` | default 0 | party |

**Aging alerts** (used in Phase 6, stored now)
| Field | Type and default | Levels |
|---|---|---|
| `unbilled_aging_alert_days` | list, default [30, 60, 90] | company |
| **(Step 7)** `deadline_warning_days` | int, default 7, at least 2 (calendar days; the Deadline guard's first submission warning, a second comes 1 day before) | company, party |
| **(Step 7)** `po_end_warning_days` | int, default 14 (calendar days before a PO ends, when someone is assigned past its end) | company, party |

**Tax and currency**
| Field | Type and default | Levels |
|---|---|---|
| `currency` | default USD | company, party |
| `tax_applicable` | bool, default false | party |

**Agent autonomy** (used in Phase 6, stored now)
| Field | Type and default | Levels |
|---|---|---|
| **(v2)** a map of action → `suggest` \| `draft` \| `act`; the actions are defined in Phase 6 | default `suggest` | company |
| **(as built, Step 7)** `agent_autonomy`: a map of action **or agent** (e.g. `internal_flag`, `deadline_guard`) → `off` \| `propose` \| `act`. A proposal gets the lower of its agent's and its action's levels. `act` only for internal flags and staff reminders, never in the demo. The Deadline guard is **off in production** until the owner sets it | not listed = `propose` (the Deadline guard: `off` in production) | company |

**Fixed system rules** (not configurable):
- An invoice is raised only after its period ends: earliest invoice date = period end + 1 day.
- Invoice date = submission date.
- Invoice hours must equal approved hours exactly.
- Invoice numbers never repeat.

## 3. Precedence, versioning, permissions
- **Resolution order:** platform default → company → party → assignment. The most specific wins.
- **(v2) One versioned set per scope** (company, party or assignment). Every change creates a new immutable version with `effective_from`, `changed_by` and `reason`.
- **(v2) `effective_from` must be today or later.** The exception is a scope's **first** version, which may start in the past (onboarding history). A future version can be replaced before it starts.
- **Resolution is "as of a date":** past items keep the rules that applied then. Every result returns the version ids it used, one per level.
- **(v2) Permissions:**
  - Admins edit party and assignment policies.
  - Only the **owner** edits company-level policy.
  - Every change is audited.
  - Regular users can't see policies.

## 4. Policy engine interface (Phase 3 codes against this)
- `resolve_policy(company, party=None, assignment=None, as_of)` → values + version ids
- `can_raise_invoice(period_end, today)` → bool. **(v2)** True from `period_end + 1 day`.
- `payment_due_date(invoice_date, receipt_date, policy)` → date, or None while a receipt-based due date waits for its receipt date
- `submission_deadline(period_end, policy)` → date or None
- `aging_status(period_end, today, policy)` → none or **(v2)** the highest configured threshold passed
- `split_hours(week_entries, policy)` → regular and overtime hours.
  - **(v2)** Only `work` hours count toward overtime.
  - Overtime is earned chronologically within the Sun–Sat week and belongs to the days it's earned, so a week that crosses a period end is split correctly.
  - Billing overtime is weekly and policy-driven. Pay overtime keeps today's rules (D-18).
- `billable_lines(hours_split, rate, policy)` → invoice lines.
  - **(v2)** Hours in minutes, money in integer cents. Multiply exactly and round half-up **once per line**.
  - The overtime rate = rate × multiplier; an explicit overtime rate from the PO comes in Phase 3.
- `check_invoice_hours(invoice_hours, approved_hours)` → `ok` \| `short_billing` \| `over_billing`. **(v2)** The total decides short or over billing, and a regular/overtime split mismatch is also flagged.

**(v2) Billing periods:** weekly = Sun–Sat · semi-monthly = 1–15 / 16–end · monthly = calendar month · biweekly = from `period_anchor_date`. Dates use the company's time zone, and no floating point is used for money.

## 5. Dry run
Before a policy change is saved, show its effect on **open items**: which dates change, from what to what. Nothing changes until confirmed. **(v2)** An open item = an assignment's billing period that ended in the last **120 days** (a named constant) with approved hours.

## 6. Policies screen
Owner and admins view and edit policies, within the permissions above, with version history and a dry-run preview before saving. Every change is audited. Regular users can't see policies.

## 7. Seed data
Give the fictional companies' clients varied policies:
- one with a 30-day window that voids
- one with no window
- one with Net 45 from receipt
- one where overtime isn't billable
- one using portal approval

Seed parties and assignments too.

## 8. Required tests (worked examples)
- **(v2, corrected)** October's invoice dated 2026-11-01, Net 30 from invoice date → due 2026-12-01.
- Net 45 from receipt, received 2026-11-03 → due 2026-12-18.
- Period end 2026-10-31, window 45 days → deadline 2026-12-15.
- No window → deadline None. Aging alerts on 2026-11-30, 2026-12-30 and 2027-01-29.
- 50-hour week, $40/h, threshold 40, multiplier 1.5 → $1,600 regular + $600 overtime = $2,200.
- Overtime not billable for a client → only $1,600 billable.
- Invoice on or before the period end → refused. **(v2)** 2026-10-31 for October is refused; 2026-11-01 is allowed.
- Invoice 160 h vs approved 168 h → `short_billing`; 168 h vs 160 h → `over_billing`. **(v2)** Same total but a different regular/overtime split → flagged.
- Net 30 changed to Net 45 effective 2026-12-01 → an invoice dated 2026-11-20 keeps Net 30.
- **(v2)** A first version dated in the past is accepted; a later version dated in the past is refused; a future version can be replaced before it starts.
- Precedence: an assignment's overtime multiplier overrides the party's, and the party's overrides the company's.
- **(v2)** Holiday and time-off hours never count toward billing overtime.
- **(v2)** A week crossing a period end: overtime lands on the days it's earned.
- **(v2)** Rounding: e.g. 10 h 15 m × $33.33 × 1.5 → rounded half-up once per line.
- **(v2)** Permissions: an admin can't edit company-level policy; a regular user can't read policies.
- Isolation: company A can't read or change company B's policies, parties or assignments (also covered by the sweep).

## Out of scope for Phase 2
Invoices, POs, payments and their screens (Phase 3); linking time entries to assignments (Phase 3); holiday calendars (Phase 3); agents (Phase 6); bank details storage (Phase 3, encrypted).

## Open, non-blocking
- **P2-09:** when Kalven's questionnaire answers arrive, map every answer to a field and add fields for gaps.
- Confirm per client: net terms counted from invoice date or receipt date, and overtime billability.
- A real redacted PO is needed later for the PO-reading agent (Phase 6).

## Done when
- All worked examples pass on PostgreSQL.
- Policies are editable, with history and dry run.
- The seed covers the variety above.
- The Tracker is updated with evidence.
- A summary of files and any deviations is written.

## Decisions at plan approval (Step 0, 2026-10-28)
Agreed after this brief; the build follows them.
- **Pay is unchanged** for holidays and time off (D-18): the entry type affects billing only. Whether they should count toward pay overtime is open with payroll (P2-12).
- **One entry type per day** in Phase 2. A mixed day (e.g. 4 h work + 4 h time off) is recorded as its main type with a note (P2-14). The Phase 3 brief must include "several entries per day, one per assignment and type" (P3-04).
- The **employee** sets the type per day. The approver sees totals by type on the review row, and the timesheet ZIP has a Type column; daily entries stay off-screen.
- **Clients and assignments** live under Billing (Phase 2: a simple list; Phase 3: the full "Assignments and POs" board with POs).
- **Policy-change audit** is visible to the owner and every admin.
- **Reminder times** stay on the global `REMINDER_TIMEZONE`; per-company times are P2-13.
- **Dry run with overlapping assignments:** results are marked "approximate until Phase 3", with no totals across overlaps.
- **Navigation** is regrouped per `docs/ui-spec.md` §2 (Home · Work · Billing · Admin; tabs for unbuilt pages are hidden).
- **Seed:** the prime vendor gets no policy, because vendor chains aren't followed until Phase 3.
