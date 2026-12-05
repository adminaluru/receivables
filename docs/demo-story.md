# The demo story: who is who, and what happened

For: testers (QA) and anyone else who opens Hourwisely's demo or development copy and needs to know
what the data means before they test it.

Hourwisely moves a staffing firm's work from **hours worked to money received**. Employees log hours
and receipts. The firm approves them, gets the client to confirm the hours, sends invoices and records
payments. Each client's contract rules (PO caps, deadlines, payment terms) are applied along the way.

To show all of that, the app comes with a **made-up story**: two staffing firms, their people, their
clients, and about four months of work. This document tells that story, so you know what each screen
*should* show and why.

> **Everything here is fictional.** Every company, person, email address and amount is made up. Email
> addresses end in `.example`, a domain that can never receive mail. No real client's data (Kalven's
> included) is ever in the demo.

---

## 1. Five rules to know before testing

1. **Dates move with today.** The story is written relative to the day it was loaded, not on fixed
   dates. It has three parts:
   - **the history**: the 3 full months before last month
   - **the billing month**: the last full calendar month ("last month")
   - **this month**, up to today

   Example: if the data was loaded on **10 November 2026**, the history is **July–September 2026**, the
   billing month is **October 2026**, and this month is **1–10 November**. The first week starts on the
   Sunday before 1 July.
2. **Same day, same data.** Loading the story twice on the same day gives the same people, hours and
   amounts. On a different day, dates and some invoice numbers shift; the story itself stays the same.
3. **The demo resets every night** at 3:00 AM Central time. Anything you change (approvals, uploads,
   payments) disappears then. To start clean at once, ask the developer to run the reset (section 8).
4. **Nothing is ever dated in the future.** Every step in the story happened on or before the day it
   was loaded.
5. **The numbers are real calculations.** The story is not typed into the database by hand. It is
   built by running the app's own features (submit, approve, invoice, pay) on the day each step
   happened. So the totals, overtime, held hours, due dates and invoice numbers are exactly what the
   app computes. If a screen disagrees with this document, that's a finding worth reporting.

---

## 2. The cast

### The two staffing firms

| Firm | Sign-in domain | Look | Its own rules (set by the owner) |
|---|---|---|---|
| **Northwind Staffing** | `@northwind.example` | blue, no logo | Clients pay in **30 days from the invoice date**; a receipt is required for expenses **over $25.00** |
| **Bluepeak Consulting** | `@bluepeak.example` | purple, with a sample logo | Clients pay in **45 days**; invoice numbers look like **BP-2026-0001** |

The two firms live side by side in the same app but **must never see each other's data**. That's one of
the most important things to test (section 7).

### The people

Each firm has an owner, an admin and employees. Every employee has a **story**: their place in the
list decides what happens to them. Both firms follow the same stories, so whatever happens to Priya at
Northwind also happens to José at Bluepeak.

| Story | Northwind | Bluepeak | What it means |
|---|---|---|---|
| Owner | **Olivia Hart** | **Ethan Cole** | Runs the firm; sees everything; sets company rules |
| Admin | **Marcus Reed** | **Sofia Marin** | Approves timesheets, builds invoices, records payments |
| 1. Steady | **Priya Sharma** | **José Núñez** | Long-time employee, works for **two clients at once**, everything approved |
| 2. Waiting | **Daniel Kim** | **Hannah Wright** | The Fabrikam consultant; this week's timesheet **waits for approval** |
| 3. Sent back | **Aisha Bello** | **Ravi Patel** | This week's timesheet was **sent back** with a comment |
| 4. Rates pending | **Tom Becker** | **Mei Chen** | Asked for a pay rate that the admin **hasn't approved yet** |
| 5. Deactivated | **Grace Liu** | **Lucas Silva** | Left the firm: **account switched off** |
| 6. New hire | none | **Nora Quinn** | Just added: **must choose a password** at first sign-in; no client yet |

Email addresses follow the pattern `first.last@firm.example`, with accents dropped
(`jose.nunez@bluepeak.example`).

**Who can sign in:**
- **On the public demo**, only the two **owners** and **Priya Sharma** can sign in, all with the one
  demo password you were given. Everyone else is refused with a clear message, by design. The shared
  accounts can't change their password or profile.
- **On a development copy**, every account signs in with the development password that the seed
  prints when it finishes.

### The clients and vendors (the same four clients at both firms)

| Client | Who manages the work there | How they want to be billed |
|---|---|---|
| **Contoso Health** (project: Patient portal) | Alex Morgan | Invoiced **weekly**. The firm has **30 days** after each week to submit, or the invoice **is void**. The client approves a **signed timesheet**, which must be attached. |
| **Fabrikam Logistics** (project: Warehouse rollout) | Jordan Morgan | Invoiced **monthly**. Pays in **45 days counted from the day they receive** the invoice. Approves by **email**. **From the 1st of next month: 60 days** (a rule change already scheduled). |
| **Litware Bank** (project: Payments migration) | Sam Morgan | Invoiced **twice a month** (1st–15th, 16th–end). Pays in **30 days**. **Overtime is not billable.** Approves by **email**. |
| **Tailspin Air** (project: Crew scheduling) | Taylor Morgan | Invoiced **every two weeks**, through the client's **Beeline portal**. Reached **through a prime vendor**: Summit Talent Partners. |

Other parties:
- **Summit Talent Partners**: the **prime vendor** between the firm and Tailspin Air (a vendor chain).
- **Ridge Staffing**: a **sub-vendor**. Priya's second assignment (Tailspin) is paid through them
  (C2C).

Each client has three contacts: the **client manager** (can approve hours), **Accounts Payable**
(`ap@…`, receives invoices) and **Riley Chen**, delivery director (for escalations). Litware also has
a shared approvals mailbox and an approver with no email address yet, which makes that contact
inactive. Default recipients are set for each type of email, and the admin is copied in BCC on
client emails. One **draft** invoice email to Contoso is waiting, unsent.

---

## 3. Who works where (assignments and bill rates)

The bill rate is what the client pays per hour. The pay rate is what the firm pays the employee; it
is set separately (section 4).

| Person (Northwind / Bluepeak) | Client | Type | Bill rate | Notes |
|---|---|---|---|---|
| Priya / José | Contoso Health | W2 | $60.00 → **$70.00** | Rate rose mid-history ("Annual rate review") |
| Priya / José | Tailspin Air (2nd client) | C2C, paid via Ridge Staffing | $65.00 | Started a few weeks into the history; **overtime at 2×** on this assignment only |
| Daniel / Hannah | Fabrikam Logistics | 1099 | **$50.00** | First entered as $55.00, corrected the same day ("Typo fix") |
| Aisha / Ravi | Litware Bank | W2 | $75.00 | |
| Tom / Mei | Tailspin Air | **not set yet** | $80.00 | Engagement type deliberately left empty |
| Grace / Lucas | Contoso Health | W2 | $85.00 | Assignment **ended** before the recent weeks |
| Nora (Bluepeak only) | none | | | Not placed with a client yet |

Priya splits each work day between her two clients (for example 4 h + 4 h).

---

## 4. Each person's story

**Priya / José (steady)**
- Approved timesheets for the whole history, including a **0-hour week off** and a **public holiday**.
  Holidays and time off show separately: they don't change pay, only what is billed.
- **This week**: hours logged but **not submitted** (a draft). One day has **no client chosen**, noted
  "Not sure which client". It shows under Billing › Assignments and POs.
- Receipts: four confirmed, plus a **Metro Transit monthly pass** uploaded in **both firms** with the
  identical photo. Each firm must keep its own separate copy of the file.
- Advances: **$800 travel**, paid, **$300 repaid** (partly repaid). **$400 hotel**, approved, not
  paid yet.

**Daniel / Hannah (waiting)**
- The **Fabrikam** consultant. Last month he worked **162 hours**, 8 h a day, never over 40 h a week.
- **Usually submits late:** in the history, every week was submitted on the **Monday after** instead
  of the Friday. That's a pattern for the Deadline guard agent to spot later.
- An **overtime week** (10-hour days mid-week) sits in the older history.
- **This week's timesheet is submitted and waiting** for the admin.
- One receipt **needs review**: the AI read it and flagged "please check the tax amount".
- Advance: **$500 salary advance**, paid and **fully repaid** (settled).

**Aisha / Ravi (sent back)**
- One older week has a **personal day** (time off).
- **This week's timesheet was sent back**: "Thursday's hours don't match the client's timesheet.
  Please correct and resubmit."
- One receipt **failed**: "The total couldn't be read. Enter the receipt by hand."
- Advance: **$250 conference registration**, requested and waiting.

**Tom / Mei (rates pending)**
- Asked for a pay rate; the admin **hasn't approved it**. Hours are logged this week but **can't be
  submitted** until the rate is approved.
- Advance: **$150 home office chair**, **rejected**: "Please submit this as an expense receipt instead."

**Grace / Lucas (deactivated)**
- Worked the first weeks of the history, then **left**: the account is switched off and can't sign in.
  Their later weeks count as internal work (no client).

**Nora (new hire, Bluepeak only)**
- Has never signed in: **must choose a password** first. No pay rate, no client, no timesheets.

Every employee also has a profile: an employee ID (`NW-101`, `BP-103`, …), job title, department,
start date, location and client manager.

---

## 5. Each client's story (the money)

Last month is the **billing month**. All of its hours are approved and confirmed by the client, and
invoiced at month end. In the history before it, each client pays in its own way: **Fabrikam on
time, Contoso late, Litware not at all**. This month is still in progress.

### The purchase orders (Billing › Assignments and POs)
Every PO has a made-up **PO PDF** attached, laid out like a real purchase order, with the SAMPLE band.
Amendments have their own PDF.

| PO (Northwind; Bluepeak uses `BP`) | Client | Cap | What the board should show |
|---|---|---|---|
| `PO-NW-4500` | Contoso Health | hours, $60.00/h | **Over cap**: 2 h held |
| `PO-NW-7700` | Fabrikam Logistics | $40,000.00 | The history months; ended the day before last month (about 70% used) |
| `PO-NW-7710` | Fabrikam Logistics | 160 h, then **amended to 162 h** | 100% used; two PDFs (original and amendment) |
| `PO-NW-3300` | Litware Bank | hours, $75.00/h | **Near cap**: about **85%** used, past the 80% warning |
| `SUM-NW-5120` | Tailspin Air (issued by Summit Talent Partners) | $60,000.00 | **Expires** in 10 days |

Tom / Mei's Tailspin assignment has **no PO** ("No current PO").

### Client confirmation of hours (all clients)
Every approved week was sent to the client for confirmation, on that client's channel. Up to the end
of last month, **everything is confirmed**. The latest range this month shows a different state at each
client:

| Client | Latest confirmation |
|---|---|
| Contoso Health | **Requested**, no answer yet |
| Fabrikam Logistics | **Received, but the client's hours are 1 h lower** than ours |
| Litware Bank | **Disputed**: "Thursday looks too high: please check" |
| Tailspin Air | **Requested**, waiting for the portal |

Contoso's first signed week has the **signed timesheet PDF** attached (marked SAMPLE).

**Tailspin's approver is slow:** Taylor Morgan answers **6 days** after each request. Every other
client answers the same day.

### Contoso Health: weekly invoices and a strict window
- **PO `PO-NW-4500`** (Bluepeak: `PO-BP-4500`), an hours cap at $60.00/h, with a sample PO PDF
  attached. The cap is set **2 hours short** of the confirmed hours, so **2 h are held**.
- After Priya's rate rose to $70, the PO still printed $60. That raised a **rate flag**, resolved with
  "The client agreed the new $70.00 rate; the PO is being reissued".
- One invoice per week:
  - The **2nd week** was built but **never submitted**. Its 30-day window closed, so it is
    **Expired** (void).
  - **Two weeks were rejected** by the client and **resubmitted under the same number** 1 day later:
    - the first week of last month: "The PO number is missing"
    - one week in the history: "Hours do not match the approved time: Thursday is invoiced at 10.00 h,
      the signed timesheet shows 8.00 h"
  - The **first two weeks** were paid **on time**, by **one payment split across both invoices**.
  - **Contoso pays late:** the later weeks in the history were paid **2, 4 or 6 weeks after their due
    date**, in turn. One of them was paid **only half**, so it shows as partly paid.
  - Weeks whose late-payment day hasn't come yet, and last month's weeks, are **sent and not paid**.
    They are what fills the 1–30 and 31–60 days buckets.

### Fabrikam Logistics: the good payer
- **In the history**, under the earlier `PO-NW-7700`: **one invoice per month**, sent on the 1st of
  the next month. Each was received 2 days later and **paid on time**, 40 days after receipt (5 days
  before the due date). The newest one isn't due yet, so it's still open.

### Fabrikam Logistics: the month-end invoice (the main demo example)
- **PO `PO-NW-7710`**: **160 hours** at **$50.00/h**. The PO says Net 60, the contract says Net 45
  from receipt, which raised a **terms flag**, resolved: "Net 45 from receipt applies until the
  contract renewal".
- Last month Daniel worked **162 h**. On the 1st of this month the invoice billed **160 h =
  $8,000.00** and **held the 2 extra hours**: not billed, not lost.
- Two days later the client's **receipt date** was recorded, which sets the **due date** (45 days from
  it).
- The next day the PO was **amended +2 h** ("The client approved the 2 extra hours"), and the held
  hours went out as a **$100.00 supplementary invoice**. It has **no receipt date yet**, so **no due
  date**.
- Two days after that, Fabrikam paid **$5,000.00** of the $8,000.00. **$3,000.00 is still owed.**

### Litware Bank: the slow payer
- Every half month of the history and the billing month was invoiced the day after it ended: **8
  invoices**, all under `PO-NW-3300`. **None is paid.** The oldest are **61–90 days overdue**, which
  is what the aging view is for.
- **Two invoices were rejected** by the client and sent again 3 days later:
  - the 2nd: "The approval reference is missing: please quote the client manager's approval"
  - the 4th: "Hours do not match the approved time: the approval shows 8.00 h less for this period"
- The PO is **about 85% used**: the PO watcher's "past 80%" story.
- Litware's rule says **overtime is not billable**.
- Aging (on Billing › Payments) sorts what's owed by how late it is: not yet due, 1–30, 31–60, 61–90
  and over 90 days.

### Tailspin Air: through the prime vendor
- Hours are logged and confirmed, but **no invoices were ever sent**. The client bills through its
  Beeline portal and is reached through Summit Talent Partners.
- So Priya's Tailspin hours are **unbilled work at risk**, and they spread across every unbilled age
  bucket (under 30, 30–59, 60–89 and 90+ days). That's the "approved hours never invoiced" story.
- Its PO `SUM-NW-5120` was issued by the prime vendor, and it **ends in 10 days**.

### What the aging shows (Billing › Payments), roughly the same in both firms
| Client | Not yet due | 1–30 days | 31–60 days | 61–90 days | Over 90 |
|---|---|---|---|---|---|
| Contoso Health | ✓ | ✓ | ✓ | | |
| Fabrikam Logistics | ✓ (plus $100.00 with no due date yet) | | | | |
| Litware Bank | ✓ | ✓ | ✓ | ✓ | |

"Over 90 days" stays empty with 3 months of history. Exact amounts depend on the day the data was
loaded.

Unbilled work also has a little in "90+ days" at Contoso, Fabrikam and Litware. That's the expired
Contoso week (still counted as unbilled), plus the few days of the first week that fall before the
history's first month.

### The rules over time (Admin › Policies)
- Each firm's own rules, each client's rules ("From the … MSA") and one assignment rule (Priya's
  Tailspin overtime at 2×).
- **Fabrikam's change to Net 60 is scheduled** for the 1st of next month: rules change on a date,
  never by surprise.
- **The Deadline guard agent is on** in both firms: under Alerts and agents, "Agent autonomy" reads
  `deadline_guard: propose`, so its flags wait in Agent suggestions for a person to decide. Every
  nightly reset sets it again. A real company starts with it off until its owner turns it on.
- **The nightly reset runs it** (public demo): right after loading the seed, the reset runs the real
  Deadline guard once for each firm, so its flags are waiting in **Work › Agent suggestions** from the
  first visit. In the demo every flag uses the app's **standard wording** (labelled so; reason
  `demo_standard_wording`), never AI writing, until the Ollama run meets its targets. Today's daily
  run counts as done, so the flags are never raised twice. On the laptop (`python -m scripts.seed
  --reset`) no flags are made until the agent runner's daily run.

---

## 6. What you should see, screen by screen (signed in as Olivia, Northwind's owner)

| Screen | You should see |
|---|---|
| **Home** | Things waiting today: a timesheet to approve (Daniel), a pay-rate request (Tom), an advance request (Aisha) |
| **Work › Approvals** | Daniel's week waiting; Aisha's sent back with its comment; the signed timesheet attached |
| **Admin › Policies** | Company, client and assignment rules; Fabrikam's future Net 60 version |
| **Work › Agent suggestions** (public demo) | The Deadline guard's flags grouped by client, each marked "Standard wording": among them Tailspin's PO ending in 10 days with Priya still assigned past it, and the unbilled hours that have aged |
| **Billing › Assignments and POs** | The assignments in section 3; the five POs with **Over cap** (Contoso), **Near cap** (Litware), **Expires** (Tailspin) and **No current PO** (Tom); a PDF on every PO; Priya's day with no client yet |
| **Billing › Invoices** | Fabrikam $8,000.00 (160 h) and $100.00 supplementary, plus its monthly history invoices; Contoso's Expired, rejected-and-resubmitted, late-paid and half-paid weeks; Litware's 8 unpaid invoices |
| **Billing › Payments** | Fabrikam's $5,000.00 partial payment and its on-time payments; Contoso's split payment and late payments; the **aging** table in section 5 |
| **Billing › Deadlines** | Periods ready to bill and client windows about to close |
| **My expenses** (as Priya) | Confirmed receipts, including the Metro Transit pass |

The walk-through used in sales demos is in `docs/demo-script.md`, and `e2e/tests/demo.spec.ts`
checks it automatically on every pull request.

---

## 7. Edge cases built in on purpose (good places to test)

- **Two firms, one app:** the identical Metro Transit photo is uploaded in both firms. Signed in as
  one firm you must never see the other's people, clients, invoices or files.
- **A person on two clients at once**, with each day split between them.
- **Hours over a PO cap** are held, not lost (Contoso 2 h, Fabrikam 2 h).
- **A missed window voids an invoice** (Contoso's Expired week).
- **A rejected invoice resubmitted under the same number.**
- **One payment split across two invoices**, and **a partial payment**.
- **"From receipt" payment terms**: no due date until the receipt date is recorded.
- **Rate change mid-history**, and a **same-day correction** of a typo.
- **Overtime week**, **0-hour week**, **public holiday**, **personal day**.
- **A rate request still pending**, which blocks submitting hours.
- **A deactivated employee**, and **a new hire who must set a password**.
- **An accented name** (José Núñez) in emails, IDs and PDFs.
- **A client contact with no email**, which makes it inactive.
- **Receipts in every state**: confirmed, needs review, failed.
- **Advances in every state**: requested, approved, rejected, paid and partly repaid, settled.
- **Client confirmations in every state**: confirmed, requested, received with different hours, disputed.
- **Three paying habits**: on time (Fabrikam), late (Contoso), not at all (Litware).
- **POs in every state**: over cap, near cap, about to expire, ended, no PO at all.
- **A vendor chain on paper**: the Tailspin PO is issued by the prime vendor, with Tailspin as the end client.
- **Habits over time**: a consultant who always submits late, a client approver who always answers late.

---

## 8. How the story is made (for whoever sets up the test copy)

- The story is written in one script: `backend/scripts/seed.py`. It runs the app's own features, step
  by step, on a clock set to the day each step happened.
- **Development copy** (a developer's laptop): `python -m scripts.seed --reset` deletes the two
  firms and creates them again. It prints every account and the development password.
- **Demo copy** (docker compose, `APP_ENV=demo`): the `demo-reset` service loads the story when the
  database is empty, then resets it every night at 3:00 AM Central. Reset by hand:
  `docker compose --env-file deploy/compose.env exec demo-reset python -m scripts.demo_reset`
  (about 1–2 minutes).
- The script only ever touches **Northwind Staffing and Bluepeak Consulting**. Any other company in
  the same database (such as Kalven) is never read or changed.
- It refuses to run in production.
- Sample files (receipt photos, signed timesheets, PO PDFs) carry a red **"SAMPLE - demo data, not
  a real document"** band.

---

## 9. What changed, and what the app doesn't do yet

**2026-11-10 (Phase 6 Step 2, tracker P5-18):** the history grew from about 8 weeks to the 3 full
months before last month. It added:
- the paying habits
- the Litware, Tailspin and earlier Fabrikam POs
- a PDF on every PO
- the older rejections
- the late submitter and the slow approver

Last month and this month are unchanged.

**Not in the app yet** (so not in the story):
- **"-R1" numbering for a resubmitted invoice.** Real contracts often ask for it. The app can keep
  the number or give a new one, and the demo keeps it.
- **"Invoice dated before the week ended" rejections.** These can't happen here: the app dates an
  invoice on the day it's submitted, which is always after the period ends.

---

## 10. Questions testers usually ask

| Question | Answer |
|---|---|
| "The dates are different from yesterday." | Expected: the story moves with today (rule 1). |
| "I changed something and it's gone." | The nightly reset (rule 3). |
| "An account can't sign in on the demo." | Only the owners and Priya sign in on the demo (section 2). |
| "Why is Nora asked for a new password?" | She is the new hire who never signed in (section 4). |
| "Why is Grace / Lucas missing from lists?" | Deactivated on purpose. |
| "Why does Tom's timesheet not submit?" | His pay rate isn't approved yet. |
| "Why is nothing in 'Over 90 days'?" | The history is 3 months: the oldest unpaid invoices are 61–90 days late. |
| "Why are Tailspin's hours never invoiced?" | On purpose: it's the "unbilled work at risk" story (section 5). |
| "Is any of this real?" | No. Everything is made up; `.example` addresses can't receive mail. |
