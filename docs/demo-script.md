# Hourwisely demo script (15 minutes)

For: a staffing firm's owner or office manager seeing Hourwisely for the first time.
Signed in as **Olivia Hart**, owner of **Northwind Staffing** (`olivia.hart@northwind.example`), and for
step 7 as **Priya Sharma**, one of her employees (`priya.sharma@northwind.example`); both use the
password you were given. Every company, person and number in the demo is made up, and the demo
resets every night at 3:00 AM Central time, so feel free to click anything.

The story: **hours go in, an invoice goes out, the money comes back** — and the rules each client
sets (PO caps, approval windows, payment terms) are enforced on the way.

`e2e/tests/demo.spec.ts` walks the same steps in a real browser, so the script keeps working.

## 1. Home (1 minute)
- **Home** shows what's waiting today: timesheets to approve, advances, pay-rate requests.
- Point at the banner: this is the demo, with made-up data.

## 2. Hours in (3 minutes)
- **Work › Approvals**: timesheets waiting for Olivia. One was sent back with a comment, so the
  employee knows what to fix. Open one: hours per day, per client, with the client-signed sheet attached.
- Overtime is counted by the client's rule (after 40 h, 1.5×), and holidays and time off are
  shown separately: they never change pay, only what is billed.

## 3. The client's rules (2 minutes)
- **Admin › Policies**: each client's rules, set once and versioned. Compare **Contoso Health**
  (invoiced weekly, a 30-day window to submit, a missed window voids the invoice) with **Fabrikam
  Logistics** (monthly, Net 45 from the day the client receives the invoice).
- A future version is already scheduled: rules change on a date, never by surprise.

## 4. Assignments and POs (2 minutes)
- **Billing › Assignments and POs**: who works for which client, at what bill rate, under which PO.
  One employee splits days between two clients; one client is reached through a prime vendor.
- Fabrikam's PO covers **160 hours**. Last month the team worked **162**.

## 5. The invoice (4 minutes)
- **Billing › Invoices**: Fabrikam's invoice is for **160 h = $8,000.00**. The 2 hours over the PO
  were **held**, not billed and not lost.
- The PO was amended by +2 h, and the held hours went out as a **$100.00 supplementary invoice**.
- Contoso: one week was built but never submitted inside the 30-day window, so it **expired**; one was
  rejected by the client and resubmitted under the same number.
- **Billing › Deadlines**: periods ready to bill and client windows about to close, so nothing expires
  by accident.

## 6. The money back (2 minutes)
- **Billing › Payments**: Fabrikam paid **$5,000.00** of the $8,000.00 so far; the rest is still owed.
  Its due date comes from Net 45 counted from the receipt date. The $100.00 invoice has no receipt date
  yet, so no due date either.
- Litware's oldest invoices are **overdue**: the aging view shows who to chase.

## 7. The employee's side, on a phone (2 minutes, optional)
- Sign out, then sign in as **Priya Sharma** on a phone.
- **My expenses**, then **Upload**: tap **Take photo**, photograph any receipt; it uploads at once and the
  AI reads it in the background (up to a minute or two), then Priya checks it before it counts.
- **My timesheets**: the week she fills in is the same one Olivia approved in step 2.

## 8. Wrap-up (1 minute)
- Hours to paid, with each client's rules applied for you: PO caps hold hours instead of losing them,
  windows are watched, and payments are matched to invoices.
- Questions, then: "Would this work with your contracts?"

## Notes for whoever runs the demo
- Only the owner's and Priya's accounts sign in; other demo accounts are refused with a clear message.
- Changing the password or profile is blocked: the account is shared.
- Emails go only to `EMAIL_ALLOWLIST`; everything else is dropped.
- To start clean before a demo: `docker compose --env-file deploy/compose.env exec demo-reset python -m scripts.demo_reset`.
