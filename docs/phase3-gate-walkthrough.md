# Phase 3 gate walkthrough (P3-12)

A step-by-step check, through the UI, that one full fictional month runs from punch to paid, and that
nothing can be invoiced beyond a PO. It uses the demo seed (`scripts/seed.py`, Phase 3 Step 12).
Tick each line. When something doesn't match, note the step number and what you saw.

**Dates.** The seed is relative to the day you run it. The **billing month** is the last full
calendar month (run in November 2026, it is October 2026). "This month" is the month you run it in.

## 0. Before you start

1. `backend/.env` must have `APP_ENV=development`. The seed refuses to run in production.
2. Load the demo data. This deletes the two demo companies and recreates them; Kalven is never touched:
   ```
   cd backend
   .venv\Scripts\python -m scripts.seed --reset
   ```
3. Start the app as usual. Every demo account's password is printed at the end of the seed:
   `Hourwisely-demo-2026`.
4. Sign in as the Northwind owner: `olivia.hart@northwind.example`.

The people at Northwind (Bluepeak has the same stories, with its own names):

| Person | Works for | Their story |
|---|---|---|
| Priya Sharma | Contoso Health (weekly), and Tailspin Air through Summit Talent (C2C) | Overlapping assignments; this week not submitted yet |
| Daniel Kim | Fabrikam Logistics (monthly, 1099) | 162 h in the billing month against a 160 h PO |
| Aisha Bello | Litware Bank (semi-monthly) | Latest days sent back |
| Tom Becker | Tailspin Air | Pay rates still waiting for approval |
| Grace Liu | (deactivated) | Can't sign in |

## 1. Hours: timesheets and approvals

- [ ] 1.1 **Approvals**: under "Waiting for you", Daniel's latest days (this month) are waiting. Nothing
      from the billing month is waiting: every day of it is approved.
- [ ] 1.2 Aisha's latest days show as sent back, with the comment "Thursday's hours don't match…".
- [ ] 1.3 Open Daniel's timesheet for any week of the billing month: no week is over 40 h (no overtime),
      and the month adds up to 162 h.

## 2. Client approvals

- [ ] 2.1 Every week of the billing month is confirmed by the client, on that client's channel:
      Contoso signed timesheet, Fabrikam and Litware email, Tailspin the Beeline portal.
- [ ] 2.2 "Waiting on clients" lists only this month's ranges, and only when this month already has
      approved days. On the 1st or 2nd of a month it can be empty: that's expected.

## 3. POs: Billing › Assignments and POs

- [ ] 3.1 Fabrikam **PO-NW-7710**: hours PO at $50.00/h. Version 1 was 160 h; the amendment
      "The client approved the 2 extra hours" made it 162 h. Its usage ring is full.
- [ ] 3.2 Its terms flag (the PO prints Net 60, the policy is Net 45) shows as resolved, with the note.
- [ ] 3.3 Contoso **PO-NW-4500**: hours PO set 2 h short of the confirmed hours. It shows the PO
      document and a resolved rate flag (PO $60.00/h; the bill rate rose to $70.00/h).

## 4. Invoices: Billing › Invoices

**Fabrikam: the worked example**
- [ ] 4.1 The billing month's invoice bills **160 h = $8,000.00**. Its record shows a separate
      **2 h held** line ("held: above PO cap (awaiting amendment)"), which isn't in the total.
- [ ] 4.2 It was submitted on the 1st of this month, and the client received it on the 3rd (or
      today, if you seed before the 3rd). The due date is 45 days after receipt: seeded on or after
      2026-11-03, it was received 2026-11-03 and is due 2026-12-18.
- [ ] 4.3 A **supplementary invoice of $100.00** (the 2 h) points to it. It has no receipt date yet,
      so it shows no due date.
- [ ] 4.4 The $8,000 invoice shows a payment of $5,000 and **$3,000 remaining** (partially paid).
- [ ] 4.5 Open the submitted PDF of each: the held hours aren't on the $8,000 one.

**Contoso: weekly, a 30-day window that voids**
- [ ] 4.6 One week from the month before last is **Expired**: built but never submitted before its
      window closed. It can't be submitted.
- [ ] 4.7 The first week of the billing month was **rejected** ("The PO number is missing…") and then
      resubmitted. Its record shows two submissions with the **same number**.
- [ ] 4.8 The weeks before the billing month are **Paid**.
- [ ] 4.9 The last week of the billing month has a **2 h held** line (the Contoso PO cap).

**Litware: semi-monthly, Net 30**
- [ ] 4.10 Four half-month invoices, none paid. The oldest are **Overdue**.

**All**
- [ ] 4.11 Every invoice is dated after its period ends, and nothing is dated after today.

## 5. Payments: Billing › Payments

- [ ] 5.1 Contoso: one payment is **split across two invoices**, and a second pays the rest.
- [ ] 5.2 Fabrikam: the $5,000 payment is allocated to the $8,000 invoice.
- [ ] 5.3 The receivables aging puts Litware's unpaid invoices and Fabrikam's balance in their age buckets.

## 6. Deadlines and Home

- [ ] 6.1 **Deadlines**: the overdue receivables tile includes the Litware invoices. Unbilled work
      includes Tailspin (not invoiced in the seed) and Fabrikam's month before last.
- [ ] 6.2 **Home › At a glance**: overdue receivables and unbilled at risk match Deadlines.
      "Invoices lost to missed deadlines this year" counts the expired Contoso week.

## 7. Invoicing beyond a PO is impossible

- [ ] 7.1 Open Contoso's last billing-month invoice: the 2 h above the cap are a held line, outside
      the total and off the PDF. No screen offers a way to bill them: building or rebuilding the
      period bills only what fits under the cap.
- [ ] 7.2 On Contoso **PO-NW-4500**, the usage ring is at its cap. The held hours would only be
      billed on a supplementary invoice after an amendment, as Fabrikam's were. **Don't amend it**,
      unless you want to see that happen, then re-run the seed.

## 8. Each company sees only itself

- [ ] 8.1 Sign out. Sign in as the Bluepeak owner, `ethan.cole@bluepeak.example`. Its invoices are
      numbered **BP-2026-0001** onwards, and none of Northwind's clients, people, invoices or
      payments appear.
- [ ] 8.2 Sign in to Kalven as usual: none of the demo companies' data appears.

## 9. Result

When every line is ticked, tell Cowork, and P3-12 is marked Done with this walkthrough and the test
evidence. If a line fails, give its number and what you saw.
