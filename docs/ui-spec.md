# Hourwisely UI specification

Status: approved designs as of 2026-10-28. Owner: product (you). Audience: anyone building the frontend.

## 0. How to use this document

- **This spec is the source of truth.** The screen images in [`docs/design/screens/`](design/screens/) are visual references. Where an image and this spec disagree, **this spec wins**.
- The images, by board:

  | Image | Board | Section |
  |---|---|---|
  | `NavGrouped.png` | Navigation, grouped | 2 |
  | `RoleConsultantHome.png` | Consultant · Home | 4.1 |
  | `RoleAdminInbox.png` | Admin & owner · Home = agent inbox | 4.2 |
  | `WorkApprovals.png` | Work · Approvals | 4.3 |
  | `BillingAssignments.png` | Billing · Assignments and POs | 4.5 |
  | `BillingInvoices.png` | Billing · Invoices | 4.6 |
  | `RecordInvoice.png` | Invoice record · agents inside the work | 4.7 |
  | `BillingDeadlines.png` | Billing · Deadlines (redesigned) | 4.8 |
  | `AdminPolicies.png` | Admin · Policies | 4.10 |
  | `RoleOwnerAgents.png` | Owner · Agent control | 4.11 |
  | `RolePlatform.png` | Platform · Companies | 4.12 |
  | `ClientApproval.png` | Client · One-click approval | 4.13 |

- **Build only what the current phase needs.** Each screen below states its phase. Never build a panel for a feature that doesn't exist yet.
- **No example data in the product.** The mockups use fictional companies, people and amounts (Northwind, Aria Systems, Dev Patel, $14,400…). The app shows real data only; panels without real data are hidden, not filled.
- **Superseded boards — do not build:** "Action center · v1", "Deadlines · v1", "Public · Landing page" (v1). They are kept only for history.

---

## 1. Design foundations

### 1.1 Colour tokens

| Token | Value | Use |
|---|---|---|
| ink | `#0B1D26` | Primary text, primary buttons, dark surfaces |
| ink-panel | `#11293A` | Panels on dark surfaces |
| teal | `#0F7B6C` | Links, active tab underline, labels on light |
| teal-deep | `#0A5C51` | Active nav text, success text |
| teal-bright | `#19C3A2` | Logo ring, live dot, progress fills, healthy rings |
| teal-on-dark | `#3FD3B5` | Accent on dark surfaces |
| mist | `#EEF3F2` | App background |
| surface | `#FFFFFF` | Cards |
| surface-soft | `#F7FAF9` / `#F5F8F7` | Inner panels, lanes |
| line | `#DCE5E4` | Card borders, dividers |
| line-soft | `#EEF2F1` | Row dividers inside cards |
| text-muted | `#3B5560` | Secondary text |
| text-quiet | `#5A6E75` | Labels, timestamps, captions |
| nav-active-bg | `#E3F0EC` | Active top-nav pill |

Status pairs (background / text):

| Status | Background | Text | Fill (bars, rings, dots) |
|---|---|---|---|
| Success / healthy / paid | `#E3F5F1` | `#0A5C51` | `#19C3A2` |
| Warning / near / overdue | `#FFF4E5` | `#8A4B00` | `#E0A33A` |
| Critical / blocked / at risk | `#FDECEA` | `#A3261A` | `#C8492E` |
| Info / submitted / ready | `#E5ECFB` | `#163C93` | — |
| Neutral / draft | `#EEF3F2` | `#2B3F48` | — |

Text contrast must stay ≥ 4.5:1. Never use colour alone to carry meaning: every status also has a word.

### 1.2 Type

- **Manrope** for everything (400, 500, 600, 700, 800), self-hosted.
- **JetBrains Mono** (500) for numbers, money, dates in tables, invoice and PO numbers, step numbers.
- Scale: page title 32 px / 800 / −0.02em; section title 16–18 px / 800; body 14–16 px; captions 12–13 px; small caps labels 12 px / 800 / 0.08em letter-spacing.

### 1.3 Shape, spacing, motion

- Radii: cards 20 px; inner panels 12–16 px; inputs 12 px; buttons and chips fully round (999 px).
- Card: white, 1 px `line` border, padding 20–24 px. No heavy shadows; dropdowns only: `0 18px 40px rgba(11,29,38,0.14)`.
- Page padding 28–36 px; gaps 16–24 px.
- Motion (respect `prefers-reduced-motion`):
  - **Live pulse** on the green dot: 2 s repeating soft ring.
  - **Bar grow** on summary bars when a page loads: 1.2 s ease-out from the left.

### 1.4 Components

| Component | Spec |
|---|---|
| Primary button | Ink background, white text, 700, min height 44 px, pill |
| Secondary button | White, 1 px `#B9CACC` border, ink text, 600 |
| Destructive text button | No border, `#A3261A` text (e.g. Reject) |
| Chip / badge | Pill, 12 px / 700, status pair colours |
| Filter chips | Pill buttons with a live count, e.g. "Approvals 2". Selected: ink background, white text |
| Card | See 1.3 |
| Progress bar | 6–10 px tall, track `#E7EEED`, fill per status |
| Ring | SVG donut, 8 px stroke, track `#E7EEED`, value in mono in the centre. Used for PO usage and client deadline countdowns |
| Avatar | Circle with initials, soft tinted background |
| Table | Small-caps header row, 14 px rows, mono for numbers, right-aligned amounts, horizontal scroll inside its card on small screens |
| Live indicator | Pulsing teal dot + "Agents live · checked N min ago" (Phase 6+) or "Live" on Deadlines |
| Proposal card | See 4.2 |
| Activity timeline | See 4.7 |

Accessibility: real `<button>`/`<a>`/`<label>`; visible keyboard focus; `aria-current="page"` on active nav; layouts work at 390 px width.

---

## 2. App shell

### 2.1 Header (every signed-in page)

Left to right:
1. **Company display name** (from company settings) with **"Powered by [logo] Hourwisely"** beneath (product name from `APP_NAME`).
2. **Role badge**: CONSULTANT / ADMIN / OWNER (ink pill, white caps).
3. **Top navigation** (pill links): **Home · Work · Billing · Admin** for admins and owners. Consultants get their own links (2.3).
4. **Ask bar** (Phase 6): search-style field "Ask: which clients owe us over 60 days?" with a "Ctrl K" hint. Hidden until the feature exists.
5. **Live indicator** (Phase 6). Hidden until agents exist.
6. **Avatar** (initials) with the user menu.

### 2.2 Section tabs

Under the header, a second row shows the pages in the active group. Active tab: ink text, 3 px `teal` underline. **Tabs for pages that aren't built are hidden in the real app** (the mockups show them greyed only to explain the plan).

| Group | Tabs (in order) | Top link goes to |
|---|---|---|
| Home | — | Home |
| Work | Approvals · Timesheets · Expenses · Advances | Approvals |
| Billing | Assignments and POs (Phase 2: "Clients and assignments") · Invoices · Deadlines · Payments | first tab |
| Admin | Agents (Phase 6) · Policies · Users · Company · Activity · Inquiries (only if `website_inquiries_enabled`) | first available tab |

Each page shows a breadcrumb kicker above its title, e.g. "Billing › Invoices".

### 2.3 Navigation by role

| Role | Sees |
|---|---|
| Consultant / employee | Home · My timesheets · My expenses · Advances. No Work/Billing/Admin groups |
| Admin | Home · Work · Billing · Admin (Users, Activity, Inquiries; Policies with company level read-only; no Company settings, no Agents control) |
| Owner | Everything an admin sees, plus Company settings, company-level Policies, and Agents (Phase 6) |
| Platform admin | Separate "Hourwisely Platform" console (4.12). Never inside a company's app |

---

## 3. Content and data rules

- Real data only. A panel whose feature isn't built is **not rendered**.
- Money: `$14,400` in summaries, `$8,000.00` in invoice lines; mono font.
- Dates: "Dec 8, 2026" in text, "Dec 8" in compact lists; company time zone.
- Hours: one decimal, "40.0 h".
- Typographic apostrophes and quotes in all text people read.
- Empty states are calm and specific: "Nothing waiting for approval.", "All clear. Nothing needs you."
- Every agent action shows the **rule it followed** ("Rule: Northwind policy v1 · email approval").

---

## 4. Screens

Each screen: board name · phase · roles · purpose · layout · behaviour · states.

### 4.1 Consultant home — board "Consultant · Home"
- **Phase:** layout now with real data; "Hourwisely noticed" nudges in Phase 6; phone capture in Phase 4.
- **Purpose:** log time and expenses with minimum effort.
- **Layout:** greeting with date and one-line status; left: **This week** card (hours logged of target, client and PO, progress bar, five day tiles, "Log today's hours", "Snap a receipt"); **Hourwisely noticed** list (Phase 6). Right: **My expenses** (merchant, amount, status chip), **Last week** (hours, approval status).
- **Behaviour (Phase 6):** each nudge has two answers (e.g. "Yes, bill the client" / "No, reimburse me"); answering replaces the buttons with a confirmation line.

### 4.2 Admin and owner home — board "Admin & owner · Home = agent inbox"
- **Phase:** now: a simple home with real items waiting (timesheets to approve, receipts to review, recent activity). Phase 3: "At a glance" tiles. **Phase 6: the full agent inbox below.**
- **Layout (Phase 6):** title "N decisions need you" + one line; **filter chips** with counts (All · Deadlines · Approvals · Invoices · Collections · POs); **proposal cards**; right column: **At a glance**, **Your agents** (status dot + one-line state each), **Handled without you** (one-line summary).
- **Proposal card:** agent chip · urgency chip · amount (mono, right) → title (18 px / 800) → "why" panel with the **Rule:** line → optional dashed **Draft** panel → actions **Primary (ink) · Edit · Reject**.
- **As built so far (Phase 6 Step 7):** the inbox is its own page, **Work › Agent suggestions**
  (`/admin/agent-suggestions`): open flags by client or newest first, Accept · Edit · Reject (reason
  required), a "Standard wording" label, notes on what today's run couldn't do, and the recent decisions.
  The home-page inbox designed here is still to come.
- **Behaviour:** Approve or Reject replaces the actions with a result line and an **Undo** button; counts and the title update; every decision is audited and feeds agent evaluation.
- **States:** empty → "All clear. Nothing needs you."

### 4.3 Work › Approvals — board "Work · Approvals"
- **Phase:** left column now (restyle of today's Approvals); right column Phase 3.
- **Left, "Waiting for you":** one row per submission: avatar, name, client and week, hours (mono) with a detail line ("2.0 h overtime · attached", "+ 2.0 h time off"), **Approve / Send back**. After a decision the row shows the outcome.
- **Right, "Waiting on clients" (Phase 3):** one card per client approval: client, **channel chip** (Email / Portal · name / Signed timesheet), what's awaited, a 3-step progress bar (requested → reminded/received → confirmed), and a status line (e.g. "Waiting 9 days · blocks $14,400 of billing" in critical colour).
- Pay rate requests stay on this page (today's feature), above the timesheet rows.

### 4.4 Work › Timesheets, Expenses, Advances
Existing pages, restyled to these foundations only. Phase 2 adds the **day type selector** (Work / Holiday / Time off) to the timesheet editor; approvers see the type in review.

### 4.5 Billing › Clients and assignments → Assignments and POs — board "Billing · Assignments and POs"
- **Phase 2 (now):** "Clients and assignments": list/add/edit clients (parties, with parent party for vendor chains) and their assignments (person, client, start/end date). Simple list layout using the foundations.
- **Phase 3:** the full board design: summary tiles (active assignments, average margin, POs near cap, over cap); filter chips; **one card per assignment**: name, role, chain line ("Meridian Labs ← via Crestview MSP"), **PO usage ring** (green < 80 %, amber ≥ 80 % or expiring within 14 days, red > 100 %), bill/pay rates, margin, "PO used 128 / 160 h", PO number and end date, status chip.

### 4.6 Billing › Invoices — board "Billing · Invoices" (Phase 3)
- **Pipeline strip:** clickable stages All · Draft · Ready · Submitted · Accepted · Overdue · Paid, each with count and total; clicking filters the table.
- **Table:** invoice number (mono, links to the record), client, period, amount, status chip, **agent note** (Phase 6; in Phase 3 show the system's check result).
- Status chips: Draft, Ready, Blocked by check, Submitted, Accepted, Overdue, Paid, Expired.

### 4.7 Invoice record — board "Invoice record · agents inside the work" (Phase 3; agent parts Phase 6)
- Breadcrumb, title "INV-#### · Client", status chip, total (mono).
- Left: header facts (Bill to, Period, Purchase order), **Lines** table (held lines tinted and labelled "Held: above PO cap (awaiting amendment)"), **Rules applied** (plain-language list with policy versions).
- Right: **Activity on this invoice**: a pending proposal box at the top (Phase 6) with Approve / Edit; below, a timeline mixing system, human and agent events, newest first: date (mono) · actor in small caps (agents in teal-deep, people in ink) · what happened.
- Approving updates status, lines, total and timeline together.

### 4.8 Billing › Deadlines — board "Billing · Deadlines (redesigned)" (Phase 3)
- Title states the amount needing attention; **Live** chip.
- **Four summary tiles** with grow-in bars: Unbilled work, Needs attention, Overdue receivables, Expected this week.
- **Unbilled work by age:** four lanes **0–30 · 31–60 · 61–90 · 90+ days** (thresholds from the company's aging policy, default 30/60/90). Each item: client, amount, period and people, chip saying what's missing ("1 client approval missing", "PO amendment for 2 h", "Ready to invoice"). Empty lane: dashed "Nothing here".
- **Client deadlines:** a countdown ring per client **that has a submission window**; clients without one are not listed (default is no deadline).
- **Receivables aging:** one stacked bar + legend (not yet due / 1–30 / 31–60 / 61–90 / 90+).

### 4.9 Billing › Payments (Phase 3, no board)
Follow the Invoices pattern: summary strip + table (date, client, amount, invoices settled, method/reference).

### 4.10 Admin › Policies — board "Admin · Policies" (**Phase 2, now**)
- **Left:** scope picker. Company (top), then clients; selecting a client can expand to its assignments. Each item shows a one-line summary of its key rules. Under the list: company defaults in one line.
- **Right, detail for the selected scope:**
  - Title, **version chip** ("v3 scheduled · Jan 1, 2027" or "v1 · since Mar 2025").
  - Rule groups as soft panels: **Payment · Invoicing · Time and rates · Approvals and POs** (plus Expenses, Tax and currency). Each row: label → value.
  - **Every value shows where it comes from:** default / company / client / assignment (small quiet label). *This is required although the board doesn't show it.*
  - **Edit** opens the values for that scope; **Preview changes** runs the dry run.
  - **Dry run panel** (bordered in ink): "DRY RUN · NOTHING CHANGES UNTIL YOU CONFIRM", the change in one line, and the effect on open items (before → after dates). **Confirm** requires a reason.
  - **Version history:** date (mono) · version · what changed · by whom; replaced versions labelled "replaced".
- **Permissions:** owner edits all levels; admins edit client and assignment levels; company level is read-only for admins; consultants have no access.

### 4.11 Admin › Agents — board "Owner · Agent control" (Phase 6, owner only)
- One row per agent: name, what it watches, monthly cost; **track record** (approved unchanged %, stacked bar approved/edited/rejected, total proposals); **autonomy control** Suggest · Draft · Act. "Act" is locked for actions that leave the company until 50 drafts are approved unchanged; timesheet approval is never automatic.
- Right column: Admin actions this week, Policy changes, "How trust grows" explainer.

### 4.12 Platform console — board "Platform · Companies" (Phase 7; CLI until then)
- Dark header "Hourwisely Platform" + PLATFORM ADMIN badge; tabs Companies · Health · Support access · Leads.
- Tiles: active companies, background jobs, emails queued, agent errors (24 h).
- **Companies table:** company, stage, owner status, users, **data access** ("No access" or "Granted until … · N views logged").
- **Add a company:** name, owner email, time zone → "Create and email the owner" (temporary password emailed; never shown).
- Platform admins **cannot open company data** without the owner's time-limited, logged approval.

### 4.13 Client one-click approval — board "Client · One-click approval" (Phase 3 or 7)
Mobile-first page opened from an email link, no login: company name, "Approve timesheet", person, period, total hours, five day tiles, PO number, **Approve N hours** (primary) and **Request changes** (opens a note field). Confirmation states for both. Footer: who requested it, single use, expiry date.

### 4.14 Public pages (built)
Landing page V2 and sign-in as already built from the V2 brief.

---

## 5. Build order by phase

| Phase | Screens / parts |
|---|---|
| 2 (now) | Navigation regrouping (2.1–2.3) · Policies (4.10) · Clients and assignments (4.5, Phase 2 part) · day type in timesheets (4.4) · company time zone field |
| 3 | Approvals right column (4.3) · Assignments and POs full design (4.5) · Invoices (4.6) · Invoice record without agent parts (4.7) · Deadlines (4.8) · Payments (4.9) · Home "At a glance" (4.2) · client one-click approval if pulled forward (4.13) |
| 4 | Phone capture (PWA) for consultant home (4.1) |
| 6 | Agent inbox (4.2) · Ask bar and Live indicator (2.1) · invoice activity proposals (4.7) · Agents control (4.11) · consultant nudges (4.1) |
| 7 | Platform console (4.12) |
