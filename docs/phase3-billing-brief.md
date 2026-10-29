# Phase 3 brief: billing foundation, punch to paid (v2, 2026-10-29)

Changes from v1 are the product owner's answers to the Step 0 review of 2026-10-29; they are marked **(v2)**.

## Goal
Turn approved hours into invoices, and invoices into recorded payments, for every company. Every date, limit and amount comes from the policy engine. There are no agents in this phase (they come in Phase 6): reminders and checks here are plain, rule-based code.

## Before starting
- Starts only after the Phase 2 gate (P2-08) and the manual screen checks (P2-06, P2-15) pass.
- New branch `phase3-billing` from `main`. Step 0: inspect, propose a file-by-file plan per step, and WAIT for approval.
- After every step:
  - the full PostgreSQL suite, plus the frontend build, lint and type-check;
  - update the Tracker with evidence (commit + test names). A step is not complete until its rows are Done with Verified = Yes.
- Screens follow `docs/ui-spec.md` and `docs/design/screens/`. Real data only.
- **(v2)** Each step ships a simple, working screen for what it builds. Step 9 brings the screens up to the board designs.
- No company-specific code. Everything company-specific is a policy, a setting or data.

## Decisions (product owner, 2026-10-29)
- **One-click client approval links** (P7-02) are pulled into this phase (Step 5b).
- **Second-person check** (maker-checker) for invoice submission and payment recording: a company setting, default off. It can't be switched on in a company with only one admin or owner.
- **Invoice PDF:** a generic, company-branded template now; Kalven's layout replaces it when its sample arrives.

## Facts and rules carried in
- Pay-when-paid: no (the field exists, default false).
- No submission deadline by default. A client window is optional and may void.
- An invoice can be raised only after its period ends. The invoice date = the day it is submitted, in the company's time zone.
- Invoice hours must equal confirmed hours exactly; short and over billing are refused. Regular and overtime hours are separate lines.
- Hours above a PO cap are never invoiced until the PO is amended; they wait in a held bucket.
- Required invoice fields: both legal names and addresses, a unique invoice number, invoice date, due date, PO number, rate, hours and total. Bank details are optional per company, stored encrypted.
- Approvals arrive by email, signed timesheet or portal (e.g. Beeline).
- **(v2) Vendor chains:** an assignment points to the **bill-to party**, with the end client kept as a reference. Policy resolves from the bill-to party only; nothing is inherited along the chain.
- Engagement type (W2 / C2C / 1099) is an assignment fact, not a policy. W2 hours are payable whether or not the client pays for them.
- Due dates for "from receipt" terms are set when the client's receipt date is recorded.
- **(v2) Pay is unchanged (D-18).** Assignments carry **bill rates only**; pay keeps using the employee's approved rate, frozen into each submission as today. Pay overtime is on the full week.

## Policy registry changes
- New: `require_client_approval`: bool, default true. Levels: party, assignment.
- New: `escalation_after_days`: int, default 2. Levels: company, party.
- **(v2) New:** `resubmission_numbering`: `same` | `new`, default `same`. Levels: company, party. Decides whether a rejected invoice keeps its number when it is fixed and resubmitted.
- **(v2) Retired:** `authorised_approvers` is replaced by the contacts' "can approve" flag (Step 3). A migration converts any values already set into contacts, or lists them for an admin when they can't be matched.

---

## Step 1: time entries, several per day (P2-14 moved here)
- Replace "one row per user per day" with **entries**. Each entry has:
  - user and date;
  - assignment (nullable, for internal work);
  - `entry_type`: work / holiday / time_off;
  - minutes;
  - billable;
  - note.
- **(v2) Billable:** the default comes from policy (`holidays_billable`, `time_off_billable`; work on a client assignment is billable). An admin may override it per entry; every override is audited.
- **(v2) Migration with a cutoff date:**
  - Back up the database first.
  - Each existing day becomes one entry.
  - Days on or after the cutoff: if the user has exactly one active assignment that day, link it. Otherwise leave it unassigned and list those days for an admin to assign.
  - Days before the cutoff stay unassigned, with no task created.
- Pay maths unchanged (D-18): pay sums a day's entries as today.
- Update the timesheet service, the exports (the ZIP gains Assignment and Type columns), the reminders and the timesheet editor.
- **(v2) Timesheet editor:** follows ui-spec §4.4 (rows per day: assignment, type, hours), with room for the deferred UI-17 layout (Reg / OT / DT / Time Off columns).
- **(v2) Billing overtime:** per assignment. It is earned chronologically within the week, counts work entries only and is attributed to the days earned. Example: 30 h for A + 20 h for B in one week bills no overtime to either client, while pay overtime counts the full 50 h.

## Step 2: assignments, bill rates and engagement type
- **(v2) Bill rate only**, in cents, effective-dated: a rate history that is never edited in place.
- Engagement type: W2 employee / C2C via vendor / 1099. For C2C, a pay-to party (sub-vendor).
- **(v2)** Engagement type is **recorded only** in Phase 3: shown on the assignment and in exports. No behaviour depends on it yet.
- Margin (bill rate minus the employee's approved pay rate) is shown to admins, never stored.
- Consultants never see bill rates or margins.

## Step 3: client contacts and recipients (P3-16)
- Contacts per party: name, email, role. Party data, not policy.
- **(v2)** Contact flags: **can approve** (replaces `authorised_approvers`) and **escalation contact**.
- Default recipients per message type (PO request or amendment, approval request and reminder, invoice submission, payment reminder): To, CC and BCC, chosen from contacts.
- BCC only for internal copies (our own staff); never to client contacts by default.
- Escalation: the first reminder goes To only. After `escalation_after_days` with no action, the next reminder adds the escalation contact in CC.
- **(v2) Drafts and sending:**
  - **Client-facing one-off emails** (invoice submission, PO request or amendment, payment reminders in Phase 3) open as drafts whose To/CC/BCC can be edited before sending.
  - **Approval reminders** are sent automatically with the default recipients and escalation.
  - **Internal emails** (temporary passwords, admin alerts, employee reminders) are unchanged.
- Track actions (link clicked, reply recorded, evidence uploaded), not email opens.
- **(v2) Profile client fields:**
  - The employee profile's client name, project and client manager fields become read-only, shown from the assignment and its contacts.
  - A one-time helper converts the existing profile client information into clients and contacts. It shows a preview, an admin confirms it, and it is audited.

## Step 4: purchase orders
- A PO has:
  - number and bill-to party;
  - linked assignment(s);
  - cap type (hours / amount / both) and cap values;
  - start and end dates;
  - the net terms printed on the PO;
  - a document upload (PDF);
  - a status.
- Amendments are immutable versions (raise the cap, extend the dates), with visible history.
- **(v2) PO terms that differ from the client's policy** are flagged for a person to resolve. Until then the policy applies, and no invoice on that PO can reach Ready. The resolution is audited.
- **(v2) Shared cap:**
  - one cap per PO, shared by all its assignments;
  - consumed in date order;
  - amount caps count labour only (not expenses).
- Usage: approved hours and amounts are consumed against the cap.
- **(v2) Overrun, by policy (`overrun_behavior`):**
  - `hold_for_amendment`: hours above the cap are approved but kept off invoices, in the held bucket; an amendment releases them.
  - `block`: hours above the cap can't be approved until the PO is amended.
- `po_required` stays default true.
- Seed: dummy POs with the fields Kalven described (both addresses, rate, start date, net terms).

## Step 5: client approvals
- **(v2)** One approval record per assignment and **date range**, a week by default. It holds:
  - channel and status: requested → reminded → received → confirmed, or disputed;
  - approved minutes (regular and overtime);
  - approver (a contact flagged "can approve");
  - evidence file and timestamps.
- Manual entry with evidence upload for all three channels.
- Flag any difference between internally approved and client-confirmed hours.
- Rule-based, automatic reminders with the Step 3 recipients and escalation.
- **5b (approved):** a one-click approval link.
  - Signed, single-use and expiring.
  - Shows only that timesheet.
  - Records the approver's name, email and time.
  - Offers "Request changes" with a note.

## Step 6: expenses, reimbursable or billable **(v2: was Step 7)**
- Each expense is tagged reimbursable, or billable to a party/assignment. Policy decides which categories are billable, the receipt threshold and the markup.
- Billable expenses flow into the next invoice for that client and period, with their receipts attached.

## Step 7: invoices **(v2: was Step 6)**
- **(v2) Invoice grouping:**
  - **one invoice per PO per billing period**;
  - for a client without POs: one invoice per bill-to party per period, with one line per consultant.
- Built only from confirmed hours (client-confirmed when `require_client_approval`, otherwise internally approved), excluding held hours.
- Lines come from the engine: regular, overtime, and billable expenses at cost plus the policy markup.
- **(v2)** An invoice is built when every day of its period is confirmed. Invoicing a partially confirmed period is an explicit admin action, recorded in the audit trail.
- Every PO-related field is copied from the PO record, and party details from the party; never typed.
- Invoice numbers are allocated at submission from the company format. They are unique and never reused, also under concurrent submissions.
- Lifecycle:
  - Draft → Ready (all checks pass) → Submitted → Accepted | Rejected (reason recorded; fix and resubmit) → Paid.
  - Overdue is computed from the due date.
  - Expired only where a client window with `missed_window_effect = void` has passed.
- **(v2) Resubmission** follows `resubmission_numbering`: `same` keeps the number (the history records each submission); `new` voids the rejected number and allocates a new one.
- **(v2) One currency per invoice**, the client's (`currency` policy); no currency conversion.
- **(v2) Tax:** if `tax_applicable` is true, the invoice can't reach Ready ("tax not supported yet").
- Partial invoicing by default; supplementary invoices for hours released later.
- Generic, company-branded PDF: logo, colours, both addresses, optional bank details.
- **(v2) Bank details** are encrypted with a key in `.env` (added by the owner by hand). It moves to the secrets manager in P4-05.
- Second-person check (if enabled): the submitter can't be the person who prepared the invoice.
- Everything is audited in the protected audit trail, including financial actions.

## Step 8: payments and aging
- Record payments: date, amount, reference, method. Allocate to one or more invoices, partial allowed; an unapplied remainder stays visible.
- Record the client's receipt date for "from receipt" terms; the due date is set then.
- Receivables aging (not yet due, 1–30, 31–60, 61–90, 90+) and unbilled aging (company thresholds).
- Second-person check for payment recording, if enabled.

## Step 9: screens (P3-14), per `docs/ui-spec.md`
Brings the simple screens from Steps 1–8 up to the board designs:
- Approvals right column (4.3)
- Assignments and POs full design (4.5)
- Invoices (4.6)
- Invoice record, without the agent parts (4.7)
- Deadlines (4.8)
- Payments (4.9)
- Home "At a glance" (4.2)
- contacts and recipients on the client page.

Unhide the Billing tabs as each page ships.

## Step 10: bulk import (P3-15)
Excel templates for clients, contacts, assignments and POs: upload → row-by-row validation → preview → confirm. Nothing is saved if any row fails; errors are listed per row. Audited.

## Step 11: per-company reminder times (P2-13 moved here)
Reminder schedules use each company's time zone and its own reminder settings.

## Step 12: seed, one full fictional month
- a vendor chain and overlapping assignments;
- a 162 h / 160 h PO overrun with an amendment;
- all three approval channels;
- a rejected-then-fixed invoice;
- Net 45 from receipt, and a client with a voiding window;
- an overdue invoice and a partial payment.

`--reset` recreates it identically.

## Step 13: gate (P3-12)
- A full fictional month runs end to end through the UI.
- Invoicing beyond a PO is impossible.
- The isolation sweep covers every new route.
- All worked examples pass on PostgreSQL.

---

## Required worked examples
- 162 h confirmed vs a PO cap of 160 h at $50 → an invoice for 160 h = $8,000.00, with 2 h held. An amendment of +2 h → a supplementary invoice of $100.00.
- A 50 h week at $40, threshold 40, multiplier 1.5 → $1,600.00 + $600.00 = $2,200.00.
- The same week with overtime not billable → $1,600.00.
- **(v2)** 30 h client A + 20 h client B in one week → no billing overtime on either; pay overtime on 50 h is unchanged.
- An invoice dated on or before its period end → refused.
- Invoice hours ≠ confirmed hours → refused as short_billing or over_billing.
- Two submissions at the same moment → two different invoice numbers; none reused.
- **(v2)** A rejected invoice resubmitted with `resubmission_numbering = same` keeps its number; with `new` it gets a new one and the old one is void.
- Net 45 from receipt, receipt recorded 2026-11-03 → due 2026-12-18; before that, no due date.
- A $10,000 payment split across two invoices → aging and statuses update.
- A week straddling month end → overtime billed in the period of the days it was earned.
- One person, same day, 4 h client A + 4 h client B → billed on two separate invoices.
- Reminder 1 goes To only; after 2 days without action, reminder 2 adds the escalation contact in CC.
- One-click link: works once, expires, and returns 404 for another company's timesheet.
- **(v2)** `overrun_behavior = block`: approving hours beyond the cap is refused until the PO is amended.
- **(v2)** `tax_applicable = true` → the invoice can't reach Ready.
- Bulk import with one bad row → nothing saved; the bad row reported.
- Isolation: no new route leaks across companies (sweep).

## Out of scope
- Agents (Phase 6).
- Accounting-system push, VMS imports, bank-statement import (Phase 7).
- GST e-invoicing; sales tax on invoices.
- Payroll processing, and pay rates per assignment.
- Behaviour driven by engagement type.
- Per-company invoice layouts beyond branding.
- **(v2)** A proper sending domain for client-facing email: before the pilot, in Phase 4 (tracker P4).
